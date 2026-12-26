"""The activity log, with undo for every change that can be undone.

Each row belongs to the account whose library it touched (`user_id`) and remembers who did it (`actor_id`).
An undoable row carries `undo = {"op": …, …}`; modules register a handler per op. A handler raises Conflict
(`409`) when the thing changed again since, unless `force` is given.
"""

from __future__ import annotations

import inspect
import time
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from .. import changes, timewords
from ..db import Actor, Conflict, NotFound, iso, jdump, jload, marks
from .library import Library, watchers

if TYPE_CHECKING:
    from ..core import Core

Handler = Callable[[Library, dict[str, Any], bool, Actor], Any | Awaitable[Any]]
GO_ON = 1800.0                                      # a change of the same sort within this time joins the line before it
GO_ON_MAX = 4 * 3600.0


# What each action is called in the apps.
WORDS = {
    "file.save": "Edited a file", "file.create": "Added a file", "file.upload": "Uploaded a file",
    "file.move": "Moved a file", "file.delete": "Deleted a file", "file.adopt": "Copied files into the folder",
    "project.update": "Changed details", "project.main": "Chose the main version", "project.merge": "Merged documents",
    "project.accept": "Accepted a suggestion", "project.split": "Split off a version", "project.share": "Shared a document",
    "project.unshare": "Stopped sharing", "project.create": "Created a document", "project.import": "Imported a document",
    "suggestion.dismiss": "Dismissed a suggestion", "version.update": "Renamed a version",
    "shelf.create": "Added a shelf", "shelf.delete": "Deleted a shelf",
    "link.create": "Made a PDF link", "link.delete": "Revoked a PDF link",
    "computer.add": "Added a computer", "computer.key": "Made a new computer key", "computer.delete": "Removed a computer",
    "clean": "Cleaned up", "pdf.replace": "Kept the old PDF", "trash.restore": "Restored from the trash",
    "trash.purge": "Emptied from the trash", "undo": "Undid",
    # Quiet lines, only in `changes`:
    "project.found": "Found a document", "project.gone": "A document is gone", "version.found": "Found a version",
    "version.disk": "Files changed on the computer", "version.gone": "A version is gone", "version.back": "A version is back",
    "build.done": "Built a PDF", "build.failed": "A build failed", "shelf.update": "Changed a shelf",
    "computer.update": "Changed a computer", "trash.expire": "Left the trash",
}


class Activity:
    def __init__(self, core: "Core"):
        self.core, self.db = core, core.db
        self.handlers: dict[str, Handler] = {}

    def on(self, op: str, fn: Handler) -> None:
        self.handlers[op] = fn

    def log(self, owner_id: int, a: Actor, action: str, target: str, project_id: int | None = None,
            detail: dict[str, Any] | None = None, undo: dict[str, Any] | None = None, *, object: str | None = None,
            title: str | None = None, quiet: bool = False, alert: bool | None = None) -> int:
        """Every change passes here, in the transaction that makes it: a line in the log, and an alert when they are
        switched on. What the apps never listed (builds, what a computer finds) is `quiet`: only `changes` shows it.
        What a computer does by itself sends no alert, and a quiet line only when `alert` says so."""
        if title is None and project_id:
            title = self.db.val("SELECT title FROM projects WHERE id=?", (project_id,))
        with self.db.tx():
            aid = self.db.x("INSERT INTO activity(user_id, actor_id, at, who, via, action, target, project_id, detail, undo, "
                            "object, title, quiet) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (owner_id, a.user_id, time.time(), a.who[:80], a.via, action, target[:300], project_id,
                             jdump(detail or {}), jdump(undo) if undo else None, object, title, 1 if quiet else None)).lastrowid
            if self.core.notifier.enabled and (alert if alert is not None else not quiet and a.via != "press"):
                self._alert(aid, a)
        if not quiet:
            to = set(watchers(self.core, project_id, owner_id))
            if a.user_id:
                to.add(a.user_id)
            self.core.bus.publish(to, {"type": "activity", "id": aid})
        return aid

    def go_on(self, owner_id: int, a: Actor, action: str, target: str, project_id: int, detail: dict[str, Any],
              object: str | None = None) -> None:
        """A quiet line for something that comes again and again while somebody writes: one line per sitting."""
        r = self.db.one("SELECT * FROM activity WHERE project_id=? AND action=? AND quiet=1 ORDER BY id DESC LIMIT 1",
                        (project_id, action))
        d, now = jload(r["detail"], {}) if r else {}, time.time()
        if not r or d.get("version_id") != detail.get("version_id") or (r["actor_id"], r["who"], r["via"]) != (
                a.user_id, a.who[:80], a.via) or now - r["at"] > GO_ON or now - d.get("since", r["at"]) > GO_ON_MAX:
            self.log(owner_id, a, action, target, project_id, detail, object=object, quiet=True)
            return
        if "paths" in detail:
            detail = {**detail, "paths": sorted({*d.get("paths", []), *detail["paths"]})[:50]}
        self.db.x("UPDATE activity SET at=?, detail=?, object=? WHERE id=?",
                  (now, jdump({**detail, "since": d.get("since", r["at"])}), object, r["id"]))

    def _alert(self, aid: int, a: Actor) -> None:
        """Only about the library of the server's owner: what the other accounts write is nobody else's business."""
        r = self.db.one("SELECT * FROM activity WHERE id=?", (aid,)) or {}
        if self.db.val("SELECT role FROM users WHERE id=?", (r["user_id"],)) != "owner":
            return
        d = jload(r["detail"], {})
        said = changes.describe(r, self.db.one("SELECT * FROM activity WHERE id=?", (d["undid"],)) if d.get("undid") else None)
        who = changes.actor(a)
        act = who["type"] == "me" and a.user_id == r["user_id"] and (
            said["kind"] == "texloft.project.deadline_set" or bool(r["action"] == "build.failed" and d.get("ran")))
        self.core.notifier.enqueue(self.db.conn(), kind=said["kind"], object=said["object"],
                                   summary=f"{said['title']}: {said['summary']}" if said["summary"] else said["title"],
                                   actor=who, needs="agent" if act else "info", priority="normal" if act else "low",
                                   fetch=changes.fetch(said["kind"], said["object"]),
                                   at=timewords.iso(r["at"], self.core.changes.tz))
        self.db.after(self.core.notifier.wake)

    def sweep(self) -> None:
        """What was deleted for good stays known for 30 days. The lines the apps list stay as they always did."""
        self.db.x("DELETE FROM activity WHERE quiet=1 AND action IN ('project.gone','trash.expire') AND at<?",
                  (time.time() - changes.KEPT_DAYS * 86400,))

    def extend(self, r: dict[str, Any], detail: dict[str, Any], undo: dict[str, Any]) -> None:
        """The change goes on: the same entry, newer."""
        self.db.x("UPDATE activity SET at=?, detail=?, undo=? WHERE id=?", (time.time(), jdump(detail), jdump(undo), r["id"]))
        self.core.bus.publish({*watchers(self.core, r["project_id"], r["user_id"]), r["actor_id"]} - {None},
                              {"type": "activity", "id": r["id"]})

    def visible(self, lib: Library, aid: Any) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM activity WHERE id=?", (_int(aid),))
        if not r:
            raise NotFound("No such change.")
        if r["user_id"] == lib.uid:
            return r
        if r["actor_id"] == lib.uid and r["project_id"] and r["project_id"] in lib.shared_ids():
            return r
        raise NotFound("No such change.")

    def list(self, lib: Library, project_id: int | None, limit: int, before: int | None, start: str | None = None,
             end: str | None = None) -> dict[str, Any]:
        limit = max(1, min(200, limit))
        where, args = timewords.within(start, end, tz=self.core.changes.tz, created="at")
        only = " AND ".join(["quiet IS NULL", *where])
        if project_id is not None:
            p = lib.project(project_id)
            rows = self.db.q(f"SELECT * FROM activity WHERE project_id=? AND user_id=? AND (? IS NULL OR id<?) AND {only} "
                             "ORDER BY id DESC LIMIT ?", (p["id"], p["user_id"], before, before, *args, limit + 1))
            if p["role"] != "owner":
                rows = [r for r in rows if r["actor_id"] == lib.uid or r["via"] == "press"]
        else:
            shared = lib.shared_ids()
            rows = self.db.q(f"SELECT * FROM activity WHERE (user_id=? OR (actor_id=? AND project_id IN ({marks(len(shared))}))) "
                             f"AND (? IS NULL OR id<?) AND {only} ORDER BY id DESC LIMIT ?",
                             [lib.uid, lib.uid] + (shared or [0]) + [before, before, *args, limit + 1])
        more = len(rows) > limit
        rows = rows[:limit]
        return {"activity": [self.out(r) for r in rows], "next_before": rows[-1]["id"] if more and rows else None}

    @staticmethod
    def out(r: dict[str, Any]) -> dict[str, Any]:
        target = r["target"]
        if r["action"] == "undo":                   # its target is the action that was undone
            target = WORDS.get(target, target)
        return {"id": r["id"], "at": iso(r["at"]), "who": r["who"], "via": r["via"], "action": r["action"],
                "label": WORDS.get(r["action"]) or r["action"].replace(".", " ").capitalize(), "target": target, "project_id": r["project_id"], "detail": jload(r["detail"], {}),
                "can_undo": bool(r["undo"]) and not r["undone_at"], "undone": bool(r["undone_at"])}

    async def undo(self, lib: Library, aid: Any, a: Actor, force: bool = False) -> dict[str, Any]:
        r = self.visible(lib, aid)
        u = jload(r["undo"])
        if r["undone_at"]:
            raise Conflict("That was already undone.")
        if not u or u.get("op") not in self.handlers:
            raise Conflict("That change can't be undone.")
        if r["project_id"] and r["user_id"] != lib.uid:
            lib.project(r["project_id"], "edit")
        handler = self.handlers[u["op"]]
        waits = inspect.iscoroutinefunction(handler)            # it asks a computer first, so it saves on its own
        got = await handler(lib, u, force, a) if waits else None
        with self.db.tx():
            if not waits:
                got = handler(lib, u, force, a)
            self.db.x("UPDATE activity SET undone_at=? WHERE id=?", (time.time(), r["id"]))
            self.log(r["user_id"], a, "undo", r["action"], r["project_id"], {"undid": r["id"], "result": got or {}})
        return {"ok": True, "undid": r["id"]}


def _int(x: Any) -> int:
    try:
        return int(x)
    except (TypeError, ValueError):
        raise NotFound("No such change.") from None
