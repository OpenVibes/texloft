"""The activity log, with undo for every change that can be undone.

Each row belongs to the account whose library it touched (`user_id`) and remembers who did it (`actor_id`).
An undoable row carries `undo = {"op": …, …}`; modules register a handler per op. A handler raises Conflict
(`409`) when the thing changed again since, unless `force` is given.
"""

from __future__ import annotations

import inspect
import time
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from ..db import Actor, Conflict, NotFound, iso, jdump, jload, marks
from .library import Library, watchers

if TYPE_CHECKING:
    from ..core import Core

Handler = Callable[[Library, dict[str, Any], bool, Actor], Any | Awaitable[Any]]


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
}


class Activity:
    def __init__(self, core: "Core"):
        self.core, self.db = core, core.db
        self.handlers: dict[str, Handler] = {}

    def on(self, op: str, fn: Handler) -> None:
        self.handlers[op] = fn

    def log(self, owner_id: int, a: Actor, action: str, target: str, project_id: int | None = None,
            detail: dict[str, Any] | None = None, undo: dict[str, Any] | None = None) -> int:
        aid = self.db.x("INSERT INTO activity(user_id, actor_id, at, who, via, action, target, project_id, detail, undo) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (owner_id, a.user_id, time.time(), a.who[:80], a.via, action, target[:300], project_id,
                         jdump(detail or {}), jdump(undo) if undo else None)).lastrowid
        to = set(watchers(self.core, project_id, owner_id))
        if a.user_id:
            to.add(a.user_id)
        self.core.bus.publish(to, {"type": "activity", "id": aid})
        return aid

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

    def list(self, lib: Library, project_id: int | None, limit: int, before: int | None) -> dict[str, Any]:
        limit = max(1, min(200, limit))
        if project_id is not None:
            p = lib.project(project_id)
            rows = self.db.q("SELECT * FROM activity WHERE project_id=? AND user_id=? AND (? IS NULL OR id<?) "
                             "ORDER BY id DESC LIMIT ?", (p["id"], p["user_id"], before, before, limit + 1))
            if p["role"] != "owner":
                rows = [r for r in rows if r["actor_id"] == lib.uid or r["via"] == "press"]
        else:
            shared = lib.shared_ids()
            rows = self.db.q(f"SELECT * FROM activity WHERE (user_id=? OR (actor_id=? AND project_id IN ({marks(len(shared))}))) "
                             f"AND (? IS NULL OR id<?) ORDER BY id DESC LIMIT ?",
                             [lib.uid, lib.uid] + (shared or [0]) + [before, before, limit + 1])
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
        got = self.handlers[u["op"]](lib, u, force, a)
        if inspect.isawaitable(got):
            got = await got
        self.db.x("UPDATE activity SET undone_at=? WHERE id=?", (time.time(), r["id"]))
        self.log(r["user_id"], a, "undo", r["action"], r["project_id"], {"undid": r["id"], "result": got or {}})
        return {"ok": True, "undid": r["id"]}


def _int(x: Any) -> int:
    try:
        return int(x)
    except (TypeError, ValueError):
        raise NotFound("No such change.") from None
