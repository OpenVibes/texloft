"""A project's timeline (versions on disk, saved states, git commits), any two points compared as text or as a
marked-up PDF, and restoring an earlier text as a normal save."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .. import diffing
from ..db import Actor, Invalid, NotFound, iso, jload
from ..hub import Offline, PressError, Timeout
from ..tex import parse
from ..timewords import span, within
from .library import Library, is_text

if TYPE_CHECKING:
    from ..core import Core

COMMITS_TTL = 300


@dataclass
class Point:
    moment: dict[str, Any]
    version: dict[str, Any]
    root: str
    files: dict[str, str | None] = field(default_factory=dict)      # path -> sha (None for git, read on demand)
    sizes: dict[str, int] = field(default_factory=dict)
    commit: str | None = None


class History:
    def __init__(self, core: "Core"):
        self.core, self.db = core, core.db
        self.commits: dict[int, tuple[float, list[dict[str, Any]]]] = {}

    # ------------------------------------------------------------------ timeline

    def _versions(self, p: dict[str, Any]) -> list[dict[str, Any]]:
        return self.db.q("SELECT * FROM versions WHERE project_id=? AND copy_of IS NULL ORDER BY ordinal, id", (p["id"],))

    async def timeline(self, lib: Library, pid: Any, limit: int = 100, start: str | None = None,
                       end: str | None = None) -> list[dict[str, Any]]:
        p = lib.project(pid)
        tz = self.core.changes.tz
        where, args = within(start, end, tz=tz, created="at")
        versions = self._versions(p)
        out = [self._version_moment(p, v) for v in reversed(versions)]    # newest first, also when dates are equal
        for s in self.db.q(f"SELECT * FROM states WHERE {' AND '.join(['project_id=?', *where])} ORDER BY id DESC LIMIT ?",
                           (p["id"], *args, max(1, limit))):
            out.append(self._state_moment(p, s))
        main = next((v for v in versions if v["id"] == p["main_version_id"]), None)
        if main and jload(main["git"]):
            for c in await self._commits(main):
                out.append(self._commit_moment(main, c))
        if where:                                   # versions and commits aren't in one table: by the time they show
            a, b = (iso(t) for t in span(start, end, tz))
            out = [m for m in out if m["at"] and (a is None or m["at"] >= a) and (b is None or m["at"] < b)]
        out.sort(key=lambda m: m["at"] or "", reverse=True)
        return out[:max(1, min(500, limit))]

    def _version_moment(self, p: dict[str, Any], v: dict[str, Any]) -> dict[str, Any]:
        info = jload(v["info"], {}) or {}
        return {"key": f"v{v['id']}", "type": "version", "at": iso(v["edited"] or v["mtime"]), "title": v["label"] or v["root"],
                "detail": v["change_note"], "version_id": v["id"], "by": None, "sha": v["closure_sha"] or None,
                "main": v["id"] == p["main_version_id"], "restorable": v["id"] != p["main_version_id"],
                "words": info.get("words"), "added": None, "removed": None}

    def _state_moment(self, p: dict[str, Any], s: dict[str, Any]) -> dict[str, Any]:
        title = {"save": "Edited", "build": "Built", "restore": "Restored", "disk": "Before editing here"}.get(s["kind"], "Saved")
        return {"key": f"s{s['id']}", "type": "state", "at": iso(s["at"]), "title": title,
                "detail": s["message"] or ("As it was on the computer" if s["kind"] == "disk" else None),
                "version_id": s["version_id"], "by": s["by"], "sha": None,
                "main": s["version_id"] == p["main_version_id"], "restorable": True, "words": s["words"],
                "added": s["added"], "removed": s["removed"]}

    def _commit_moment(self, v: dict[str, Any], c: dict[str, Any]) -> dict[str, Any]:
        return {"key": f"g{v['id']}:{str(c.get('sha'))[:12]}", "type": "commit", "at": iso(_num(c.get("at"))),
                "title": str(c.get("subject") or "Commit")[:200], "detail": None, "version_id": v["id"],
                "by": c.get("author"), "sha": c.get("sha"), "main": False, "restorable": True, "words": None,
                "added": c.get("added"), "removed": c.get("removed")}

    async def _commits(self, v: dict[str, Any]) -> list[dict[str, Any]]:
        got = self.commits.get(v["id"])
        if got and time.time() - got[0] < COMMITS_TTL:
            return got[1]
        paths = [f["abs"] for f in jload(v["files"], []) if f.get("abs") and is_text(f)]
        try:
            res = await self.core.hub.call(v["computer_id"], "git_log", {"abs_dir": v["dir"], "paths": paths, "limit": 50},
                                           timeout=15)
            commits = [c for c in res.data.get("commits") or [] if isinstance(c, dict) and c.get("sha")]
        except (Offline, Timeout, PressError):
            return got[1] if got else []
        self.commits[v["id"]] = (time.time(), commits)
        return commits

    # ------------------------------------------------------------------ points

    async def point(self, lib: Library, p: dict[str, Any], key: str) -> Point:
        key = (key or "").strip()
        try:
            if key.startswith("v"):
                v = lib.version(int(key[1:]))
                if v["project_id"] != p["id"]:
                    raise NotFound("That point isn't in this project.")
                files = {f["path"]: f["sha"] for f in lib.visible_files(v) if is_text(f) and f.get("sha")}
                sizes = {f["path"]: f.get("size") or 0 for f in lib.visible_files(v)}
                return Point(self._version_moment(p, v), v, v["root"], files, sizes)
            if key.startswith("s"):
                s = self.db.one("SELECT * FROM states WHERE id=? AND project_id=?", (int(key[1:]), p["id"]))
                if not s:
                    raise NotFound("No such saved state.")
                v = lib.version(s["version_id"])
                fl = [f for f in jload(s["files"], []) if lib.role(p) == "owner" or not f["path"].startswith("../")]
                return Point(self._state_moment(p, s), v, v["root"], {f["path"]: f["sha"] for f in fl},
                             {f["path"]: f.get("size") or 0 for f in fl})
            if key.startswith("g"):
                vid, sha = key[1:].split(":", 1)
                v = lib.version(int(vid))
                if v["project_id"] != p["id"]:
                    raise NotFound("That point isn't in this project.")
                c = next((c for c in await self._commits(v) if str(c["sha"]).startswith(sha)), None)
                if not c:
                    raise NotFound("That commit isn't known (is the computer on?).")
                fl = [f for f in lib.visible_files(v) if is_text(f)]
                return Point(self._commit_moment(v, c), v, v["root"], {f["path"]: None for f in fl},
                             {f["path"]: f.get("size") or 0 for f in fl}, commit=c["sha"])
        except ValueError:
            pass
        raise Invalid("Points look like v12, s98 or g12:ab12cd3.")

    async def text(self, pt: Point, path: str) -> str | None:
        if path not in pt.files:
            return None
        if pt.commit is None:
            return self.core.blobs.text(pt.files[path])
        try:
            res = await self.core.hub.call(pt.version["computer_id"], "git_show",
                                           {"abs_dir": pt.version["dir"], "sha": pt.commit, "path": path}, timeout=15)
        except (Offline, Timeout):
            return None
        except PressError:
            return None
        if res.body is not None:
            return res.body.decode("utf-8", "replace")
        return res.data.get("text")

    async def texts(self, pt: Point) -> dict[str, str]:
        out = {}
        for path in pt.files:
            t = await self.text(pt, path)
            if t is not None:
                out[path] = t
        return out

    # ------------------------------------------------------------------ moment, compare, restore

    async def moment(self, lib: Library, pid: Any, key: str, path: str | None) -> dict[str, Any]:
        p = lib.project(pid)
        pt = await self.point(lib, p, key)
        path = path or pt.root
        text = await self.text(pt, path)
        if text is None:
            raise NotFound("That file isn't stored for this point.")
        return {"key": pt.moment["key"], "files": [{"path": k, "size": pt.sizes.get(k, 0)} for k in sorted(pt.files)],
                "path": path, "text": text}

    async def compare(self, lib: Library, pid: Any, a: str, b: str, path: str | None) -> dict[str, Any]:
        p = lib.project(pid)
        pa, pb = await self.point(lib, p, a), await self.point(lib, p, b)
        path_a = path or pa.root
        path_b = pb.root if path_a == pa.root else path_a
        rename = {pa.root: pb.root}
        files = []
        totals = [0, 0]
        for fa in sorted(set(pa.files) | {k for k in pb.files if k not in rename.values() or k == pa.root}):
            fb = rename.get(fa, fa)
            in_a, in_b = fa in pa.files, fb in pb.files
            if in_a and in_b and pa.files[fa] and pa.files[fa] == pb.files[fb]:
                files.append({"path": fa, "status": "same", "added": 0, "removed": 0})
                continue
            ta = await self.text(pa, fa) if in_a else ""
            tb = await self.text(pb, fb) if in_b else ""
            d = diffing.compare(ta or "", tb or "")
            status = "changed" if in_a and in_b else ("added" if in_b else "removed")
            if status == "changed" and (ta or "") == (tb or ""):
                status = "same"
            files.append({"path": fa, "status": status, "added": d["words_added"], "removed": d["words_removed"]})
            totals[0] += d["words_added"]
            totals[1] += d["words_removed"]
        ta, tb = await self.text(pa, path_a), await self.text(pb, path_b)
        if ta is None and tb is None:
            raise NotFound("That file isn't in either point.")
        d = diffing.compare(ta or "", tb or "")
        texts_a, texts_b = await self.texts(pa), await self.texts(pb)
        flat_a = parse.flatten(texts_a, pa.root) if pa.root in texts_a else (ta or "")
        flat_b = parse.flatten(texts_b, pb.root) if pb.root in texts_b else (tb or "")
        note = None
        if pb.moment["type"] == "version" and pb.version["change_note"] and pa.moment["type"] == "version":
            note = pb.version["change_note"]
        if note is None and flat_a != flat_b:
            note = diffing.short_change(parse.body_text(texts_a, pa.root) if pa.root in texts_a else flat_a,
                                        parse.body_text(texts_b, pb.root) if pb.root in texts_b else flat_b)
        return {"a": pa.moment, "b": pb.moment, "files": files, "path": path_a, "hunks": d["hunks"],
                "stats": {"words_added": totals[0], "words_removed": totals[1],
                          "sections_changed": diffing.sections_changed(flat_a, flat_b)}, "note": note}

    async def restore(self, lib: Library, pid: Any, key: str, path: str | None, actor: Actor) -> dict[str, Any]:
        p = lib.project(pid, "edit")
        pt = await self.point(lib, p, key)
        main = lib.version(p["main_version_id"], "edit") if p["main_version_id"] else None
        if not main:
            raise NotFound("This project has no main version to restore into.")
        src = path or pt.root
        text = await self.text(pt, src)
        if text is None:
            raise NotFound("That file isn't stored for this point.")
        dest = main["root"] if src == pt.root else src
        cur = next((f for f in jload(main["files"], []) if f.get("path") == dest), None)
        out = await self.core.edits.write(main, dest, text, cur.get("sha") if cur else None, actor,
                                          create=cur is None, message=f"Restored from {pt.moment['title']}", kind="restore")
        return {"path": out["path"], "sha": out["sha"], "state_key": out["state_key"]}

    async def compare_pdf(self, lib: Library, pid: Any, a: str, b: str, actor: Actor) -> dict[str, Any]:
        p = lib.project(pid)
        pa, pb = await self.point(lib, p, a), await self.point(lib, p, b)
        main = lib.version(p["main_version_id"]) if p["main_version_id"] else pb.version
        target = main if self.core.hub.online(main["computer_id"]) else pb.version
        ta, tb = await self.texts(pa), await self.texts(pb)
        if pa.root not in ta or pb.root not in tb:
            raise NotFound("The sources of one of the two points aren't stored.")
        if pa.root != pb.root:
            ta[pb.root] = ta.pop(pa.root)
        compare = {"abs_dir": target["dir"], "root": pb.root,
                   "a": [{"path": k, "text": v} for k, v in ta.items()],
                   "b": [{"path": k, "text": v} for k, v in tb.items()], "keys": [a, b]}
        return self.core.builds.request(target, actor, trigger="compare", compare=compare)


def _num(x: Any) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None
