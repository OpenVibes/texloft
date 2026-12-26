"""`changes`: what happened in a library, read from the activity log in the words of docs/CHANGES.md.

The log keeps Texloft's own words (`file.save` with a file's name); here they become the ones all our apps share. A
line about a document or a file in it has the document as its object, so whoever reads it can go on with `get_project`.
"""

from __future__ import annotations

import posixpath
import re
import time
from typing import TYPE_CHECKING, Any, Iterable

from . import timewords
from .db import Actor, Invalid, jload, marks

if TYPE_CHECKING:
    from .store.library import Library

APP = "texloft"
KEPT_DAYS = 30                                      # how long something that was deleted for good stays known
FOR_GOOD = ("trash.purge", "trash.expire", "link.delete", "computer.delete", "project.gone")
CHUNK = 300
CURSOR = re.compile(r"(\d+(?:\.\d+)?)-(\d+)")
# action: (kind, summary). Where the summary depends on the line, `_summary` makes it.
EVENTS = {
    "file.save": ("file.updated", ""), "file.create": ("file.created", ""), "file.upload": ("file.created", ""),
    "file.adopt": ("file.created", ""), "file.move": ("file.updated", ""), "file.delete": ("file.deleted", ""),
    "project.create": ("project.created", "New document"), "project.import": ("project.created", "Imported"),
    "project.found": ("project.created", ""), "project.gone": ("project.deleted", ""),
    "project.update": ("project.updated", ""), "project.main": ("project.updated", ""),
    "project.merge": ("project.merged", ""), "project.accept": ("project.merged", ""), "project.split": ("project.split", ""),
    "project.share": ("project.shared", ""), "project.unshare": ("project.unshared", "Stopped sharing with someone"),
    "suggestion.dismiss": ("suggestion.dismissed", ""),
    "version.update": ("version.updated", ""), "version.found": ("version.created", ""),
    "version.disk": ("version.updated", ""), "version.gone": ("version.deleted", ""),
    "version.back": ("version.restored", ""),
    "build.done": ("build.done", ""), "build.failed": ("build.failed", ""),
    "shelf.create": ("shelf.created", "New shelf"), "shelf.update": ("shelf.updated", ""),
    "shelf.delete": ("shelf.deleted", "Deleted the shelf, not its documents"),
    "link.create": ("link.created", ""), "link.delete": ("link.deleted", "Turned off a public link to the PDF"),
    "computer.add": ("computer.created", "Added a computer"), "computer.key": ("computer.updated", "Made a new key"),
    "computer.update": ("computer.updated", ""), "computer.delete": ("computer.deleted", ""),
    "clean": ("leftovers.deleted", ""), "pdf.replace": ("pdf.replaced", "Kept the PDF from before the build"),
    "trash.restore": ("trash.restored", ""), "trash.purge": ("trash.purged", ""), "trash.expire": ("trash.purged", ""),
}
REVERSED = {"file.created": "file.deleted", "file.deleted": "file.restored", "project.merged": "project.split",
            "project.split": "project.merged", "suggestion.dismissed": "suggestion.restored",
            "shelf.deleted": "shelf.restored", "leftovers.deleted": "leftovers.restored",
            "pdf.replaced": "pdf.restored"}                  # what undoing it does; anything else is an update
VIA = {"app": "phone", "cli": "system", "press": "system"}


def describe(r: dict[str, Any], undone: dict[str, Any] | None = None, title: str | None = None) -> dict[str, str]:
    """Kind, object, title and summary of a log line. `undone` is the line an `undo` took back, `title` what the
    document is called now (lines from before 0.2.3 often have only the name of the file)."""
    action, target, detail = r["action"], r["target"], jload(r["detail"], {}) or {}
    if action == "undo":
        if not undone:
            return {"kind": f"{APP}.undo", "object": _object(r, "", detail), "title": r["title"] or title or target, "summary": "Undid a change"}
        was = describe(undone, None, title)
        kind = was["kind"].removeprefix(APP + ".")
        back = REVERSED.get(kind, kind.partition(".")[0] + ".updated")
        return {**was, "kind": f"{APP}.{back}", "summary": f"Undid: {was['summary']}"[:200]}
    undo = jload(r["undo"], {}) or {}
    kind, summary = EVENTS.get(action, (action, ""))
    if action == "project.update" and _deadline(undo):
        kind = "project.deadline_set"
    if action == "project.main":
        named = target.rpartition(": ")[0]
    elif action in ("project.merge", "project.accept"):
        named = target.partition(" projects into ")[2]
    elif action == "project.split":
        named = target.partition(" from ")[0]
    elif action == "project.share":
        named = target.rpartition(" with ")[0]
    elif action in ("project.update", "project.create", "project.import", "project.unshare"):
        named = target
    else:
        named = title if r["project_id"] else ""
    return {"kind": f"{APP}.{kind}", "object": _object(r, kind, detail, undo), "title": r["title"] or named or target,
            "summary": " ".join((summary or _summary(action, target, detail, undo)).split())[:200]}


def _object(r: dict[str, Any], kind: str, detail: dict[str, Any], undo: dict[str, Any] | None = None) -> str:
    if r["object"]:
        return r["object"]
    if kind == "project.split":
        return f"project:{detail.get('new_project_id')}"
    if kind == "shelf.deleted" and (undo or {}).get("shelf"):
        return f"shelf:{undo['shelf']['id']}"               # type: ignore[index]
    if kind == "link.deleted":
        return "link:" + r["target"].rpartition(" ")[2]
    if kind.startswith("trash.") and detail.get("trash_id"):
        return f"trash:{detail['trash_id']}"
    return f"project:{r['project_id']}" if r["project_id"] and not kind.startswith(("trash.", "link.", "computer.")) else ""


def _deadline(undo: dict[str, Any]) -> str | None:
    """The deadline this change set, if it set one."""
    day = (undo.get("after") or {}).get("deadline")
    return day if day and day != (undo.get("before") or {}).get("deadline") else None


def _count(n: int, what: str) -> str:
    return f"{n} {what}{'' if n == 1 else 's'}"


def _names(names: list[str]) -> str:
    return ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")


def _files(paths: list[str]) -> str:
    """Files as `changes` may name them to everybody the document is shared with: not those outside its folder."""
    inside = [p for p in paths if not p.startswith(("../", "/"))]
    return _names(inside) if len(inside) == len(paths) <= 3 else _count(len(paths), "file")


def _summary(action: str, target: str, d: dict[str, Any], undo: dict[str, Any]) -> str:
    path = str(d.get("path") or target)
    words = " ".join(f"{sign}{d[k]}" for sign, k in (("+", "added"), ("\u2212", "removed")) if d.get(k))
    words = f" ({words} words)" if words else ""
    where = f" on {d['computer']}" if d.get("computer") else ""
    if action == "file.save":
        return f"Edited {path}{words}"
    if action == "file.create":
        return f"Added {path}{words}"
    if action == "file.upload":
        return f"Uploaded {path}"
    if action == "file.adopt":
        return f"Copied {_names([str(p) for p in d.get('paths') or [target]])} into the folder"
    if action == "file.move":
        return f"Moved {path} to {d.get('to') or ''}"
    if action == "file.delete":
        return f"Moved {path} to the trash"
    if action == "project.update":
        return _fields(undo.get("before") or {}, undo.get("after") or {}, d.get("fields") or [])
    if action == "project.main":
        chosen = target.rpartition(": ")[2]
        return "Texloft chooses the main version again" if chosen == "automatic" else f"Main version: {chosen}"
    if action in ("project.merge", "project.accept"):
        gone = [str(o.get("title") or "") for o in undo.get("gone") or []]
        return f"Took in {_names([t for t in gone if t])}" if any(gone) else "Merged"
    if action == "project.split":
        return f"Split off from {target.partition(' from ')[2]}"
    if action == "project.share":
        return f"Shared with {target.rpartition(' with ')[2]} as {d.get('role') or 'viewer'}"
    if action == "project.found":
        return f"Found{where}" if d.get("new") else "Put on its own"
    if action == "project.gone":
        return f"Its versions are now in {d['into']}" if d.get("into") else f"Went with {d.get('computer') or 'its computer'}"
    if action == "suggestion.dismiss":
        return target
    if action == "version.update":
        name = d.get("label") or target
        return f"{'Named a version' if 'label' in d else 'Changed the version'} {name}" + (
            f", now a {d['relation']}" if d.get("relation") else "")
    if action in ("version.found", "version.gone", "version.back"):
        said = {"version.found": "New", "version.gone": "Gone", "version.back": "Back"}[action]
        return f"{said}{where}: {_names([str(x) for x in d.get('roots') or [target]])}"
    if action == "version.disk":
        return f"{_files([str(p) for p in d.get('paths') or []])} changed{where}"
    if action == "build.done":
        what = "Compared as a PDF" if d.get("trigger") == "compare" else "Built"
        return what + (f", {_count(d['pages'], 'page')}" if d.get("pages") else "") + (
            f", {_count(d['warnings'], 'warning')}" if d.get("warnings") else "")
    if action == "build.failed":
        return str(d.get("problem") or "The build failed")
    if action in ("clean", "trash.restore", "trash.purge", "trash.expire"):
        said = {"clean": "Moved {} to the trash", "trash.restore": "Restored {} from the trash", "trash.purge": "Deleted {} for good",
                "trash.expire": "The time of {} in the trash was over"}[action]
        return said.format(target)
    if action == "shelf.update":
        put = [f"{_count(d[k], 'document')} {word}" for k, word in (("add", "put on it"), ("remove", "taken off")) if d.get(k)]
        return f"Renamed, was {d['was']}" if d.get("was") else ", ".join(put) or "Changed its color"
    if action == "link.create":
        return f"Public link to the PDF, {_count(d.get('days') or 30, 'day')}"
    if action == "computer.update":
        return "Changed " + ", ".join(str(f).replace("_", " ") for f in d.get("fields") or ["settings"])
    if action == "computer.delete":
        return f"Removed the computer and its {_count(d.get('versions') or 0, 'version')}"
    return ""


def _fields(before: dict[str, Any], after: dict[str, Any], fields: list[str]) -> str:
    said, rest = [], []
    for f in fields:
        now = after.get(f)
        if f == "title" and before.get(f):
            said.append(f"renamed, was {before[f]}")
        elif f == "deadline" and f in after:
            said.append(f"deadline {now}" if now else "no deadline any more")
        elif f == "status" and now:
            said.append(f"marked as {now}" if now != "none" else "no status any more")
        elif f in ("starred", "hidden") and f in after:
            said.append(f if now else f"not {f} any more")
        else:
            rest.append({"shelf_ids": "shelves"}.get(f, f.replace("_", " ")))
    text = ", ".join(said + (["changed " + ", ".join(rest)] if rest else []))
    return text[:1].upper() + text[1:]


def fetch(kind: str, obj: str) -> dict[str, Any] | None:
    """Texloft's own MCP tool that shows more about an object; none for what is gone."""
    what, _, i = obj.partition(":")
    if not i.isdigit() or kind.endswith((".project.deleted", ".shelf.deleted", ".computer.deleted")):
        return None
    return {"project": {"tool": "get_project", "arguments": {"project": i}}, "build": {"tool": "get_build", "arguments": {"build_id": int(i)}},
            "shelf": {"tool": "list_projects", "arguments": {"shelf": i}}, "computer": {"tool": "list_computers", "arguments": {}}}.get(what)


def actor(a: Actor) -> dict[str, str]:
    """A person signed in is `me`, an API key an agent; the computers' own work and Texloft's are `app`."""
    kind = a.kind or {"api": "agent", "mcp": "agent", "press": "app"}.get(a.via, "me")
    return {"type": kind, "name": a.who, "via": VIA.get(a.via, a.via)}


def wanted(kinds: str | Iterable[str] | None) -> list[str]:
    names = kinds.split(",") if isinstance(kinds, str) else kinds or []
    clean = [k.strip().lower().removeprefix(APP + ".") for k in names if k and k.strip()]
    return [f"{APP}.{k}" for k in clean if k != APP]


class Changes:
    def __init__(self, db: Any, tz: str = "UTC") -> None:
        self.db, self.tz = db, timewords.zone(tz)

    def list(self, lib: "Library", start: str | None = None, end: str | None = None, kinds: str | Iterable[str] | None = None,
             who: str | None = None, limit: int = 50, cursor: str | None = None) -> dict[str, Any]:
        """Lines of the caller's own library; of a document shared with them what they did and what its computer did.

        A sitting in the editor is one line whose time moves on, so the order is by time and the cursor holds both."""
        shared = lib.shared_ids()
        where, args = timewords.within(start, end, tz=self.tz, created="at")
        where += [f"(user_id=? OR ((actor_id=? OR via='press') AND project_id IN ({marks(len(shared))})))",
                  f"NOT (action IN ({marks(len(FOR_GOOD))}) AND at<?)"]
        args = [*args, lib.uid, lib.uid, *(shared or [0]), *FOR_GOOD, time.time() - KEPT_DAYS * 86400]
        at, below = 1e12, 0
        if cursor:
            m = CURSOR.fullmatch(str(cursor))
            if not m:
                raise Invalid("That cursor isn't one of ours. Start from the first page.")
            at, below = float(m[1]), int(m[2])
        limit, names, who = max(1, min(200, limit)), wanted(kinds), (who or "").strip().lower()
        found: list[tuple[str, dict[str, Any]]] = []
        while len(found) <= limit:
            rows = self.db.q(f"SELECT * FROM activity WHERE {' AND '.join(where)} AND (at<? OR (at=? AND id<?)) "
                             f"ORDER BY at DESC, id DESC LIMIT ?", (*args, at, at, below, CHUNK))
            for r, c in zip(rows, self._out(rows)):
                if names and not any(c["kind"] == k or c["kind"].startswith(k + ".") for k in names):
                    continue
                if who and who not in (c["actor"]["type"], c["actor"]["name"].lower()):
                    continue
                found.append((f"{r['at']!r}-{r['id']}", c))
            if len(rows) < CHUNK:
                break
            at, below = rows[-1]["at"], rows[-1]["id"]
        page = found[:limit]
        return {"changes": [c for _, c in page], "next_cursor": page[-1][0] if len(found) > limit else None}

    def _out(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        back = [d["undid"] for d in (jload(r["detail"], {}) for r in rows) if d.get("undid")]
        undone = {r["id"]: r for r in self.db.q(f"SELECT * FROM activity WHERE id IN ({marks(len(back))})", back or [None])}
        pids = list({r["project_id"] for r in rows if r["project_id"]})
        titles = {p["id"]: p["title"] for p in self.db.q(f"SELECT id, title FROM projects WHERE id IN ({marks(len(pids))})", pids or [None])}
        return [{"id": r["id"], "at": timewords.iso(r["at"], self.tz),
                 **describe(r, undone.get(jload(r["detail"], {}).get("undid")), titles.get(r["project_id"])),
                 "actor": actor(Actor(r["who"], r["via"])), "can_undo": bool(r["undo"]) and not r["undone_at"],
                 "undone": bool(r["undone_at"])} for r in rows]


def file_title(paths: list[str], files: int) -> str:
    """What a trash entry is called: the file's name when it is one."""
    return posixpath.basename(paths[0]) if len(paths) == 1 and files == 1 else _count(files, "file")
