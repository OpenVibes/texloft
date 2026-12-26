"""Leftovers (files a build made that nobody needs kept) and the presses' trash.

Cleaning moves files to the press's trash on the same computer; the press re-checks every rule before it moves
anything. Every clean is in the activity log and can be undone (the files come back from the trash).
"""

from __future__ import annotations

import posixpath
import time
from collections import defaultdict
from typing import TYPE_CHECKING, Any

from ..changes import file_title
from ..db import SYSTEM, Actor, Invalid, LoftError, NotFound, iso, jdump, jload, marks
from ..timewords import within
from .library import Library
from .paths import stem

if TYPE_CHECKING:
    from ..core import Core

MAX_ITEMS = 2000


def why(t: dict[str, Any]) -> str:
    """Why a trash entry is there, in words."""
    if t["kind"] == "file":
        return "Deleted file"
    if t["kind"] == "pdf" or t["reason"] == "replaced":
        return "Earlier PDF, replaced by a build"
    return {"after_build": "Leftovers, cleaned after a build", "daily": "Leftovers, daily clean-up",
            "agent": "Leftovers, cleaned by an agent"}.get(t["reason"], "Leftovers, cleaned by hand")


class Cleaning:
    def __init__(self, core: "Core"):
        self.core, self.db = core, core.db
        core.activity.on("trash.restore", self._undo_clean)

    # ------------------------------------------------------------------ leftovers

    def _project_map(self, uid: int) -> dict[tuple[int, str], int]:
        out = {}
        for v in self.db.q("SELECT computer_id, dir, root, project_id FROM versions WHERE user_id=? AND project_id IS NOT NULL",
                           (uid,)):
            out[(v["computer_id"], f"{v['dir']}/{stem(v['root'])}")] = v["project_id"]
        return out

    def rows(self, lib: Library, project_id: Any = None, computer_id: Any = None, start: str | None = None,
             end: str | None = None) -> list[dict[str, Any]]:
        where, args = within(start, end, tz=self.core.changes.tz, created="mtime")
        comps = {c["id"]: c for c in self.db.q("SELECT id, name FROM computers WHERE user_id=?", (lib.uid,))}
        if computer_id not in (None, ""):
            lib.computer(computer_id)
            comps = {k: c for k, c in comps.items() if k == int(computer_id)}
        if project_id not in (None, ""):
            lib.project(project_id, "own")
        pmap = self._project_map(lib.uid)
        out = []
        ids = list(comps)
        only = " AND ".join([f"computer_id IN ({marks(len(ids))})", *where])
        for r in self.db.q(f"SELECT * FROM leftovers WHERE {only} ORDER BY computer_id, path", [*(ids or [0]), *args]):
            d = posixpath.dirname(r["path"])
            pid = pmap.get((r["computer_id"], f"{d}/{r['stem']}"))
            if project_id not in (None, "") and pid != int(project_id):
                continue
            out.append(dict(r, project_id=pid, computer=comps[r["computer_id"]]["name"]))
        return out

    def list(self, lib: Library, project_id: Any = None, computer_id: Any = None, start: str | None = None,
             end: str | None = None) -> dict[str, Any]:
        rows = self.rows(lib, project_id, computer_id, start, end)
        by_ext: dict[str, dict[str, int]] = defaultdict(lambda: {"files": 0, "bytes": 0})
        by_comp: dict[int, dict[str, Any]] = {}
        for r in rows:
            e = by_ext[r["ext"] or ""]
            e["files"] += 1
            e["bytes"] += r["size"]
            c = by_comp.setdefault(r["computer_id"], {"id": r["computer_id"], "name": r["computer"], "files": 0, "bytes": 0,
                                                      "online": self.core.hub.online(r["computer_id"])})
            c["files"] += 1
            c["bytes"] += r["size"]
        return {"items": [{"path": r["path"], "size": r["size"], "modified_at": iso(r["mtime"]), "ext": r["ext"],
                           "stem": r["stem"], "computer_id": r["computer_id"], "project_id": r["project_id"]}
                          for r in rows[:MAX_ITEMS]],
                "totals": {"files": len(rows), "bytes": sum(r["size"] for r in rows), "by_ext": dict(by_ext),
                           "by_computer": list(by_comp.values())}}

    async def clean(self, lib: Library, body: dict[str, Any], actor: Actor, reason: str = "button") -> dict[str, Any]:
        if body.get("confirm") is not True:
            raise Invalid("Send confirm: true after showing the files.")
        if body.get("paths"):
            known = {(r["computer_id"], r["path"]): r for r in self.rows(lib)}
            picked = []
            for p in body["paths"]:
                if not isinstance(p, dict):
                    raise Invalid("paths are {computer_id, path}.")
                r = known.get((_int(p.get("computer_id")), str(p.get("path"))))
                if r is None:
                    raise NotFound(f"{p.get('path')} isn't a known leftover.")
                picked.append(r)
        elif body.get("project_id") is not None:
            picked = self.rows(lib, project_id=body["project_id"])
        elif body.get("computer_id") is not None:
            picked = self.rows(lib, computer_id=body["computer_id"])
        else:
            raise Invalid("Say what to clean: project_id, computer_id or paths.")
        by_c: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for r in picked:
            by_c[r["computer_id"]].append(r)
        entries, skipped = [], []
        for cid, rows in by_c.items():
            try:
                res = await self.core.press(cid, "clean", {"paths": [r["path"] for r in rows], "reason": reason}, timeout=120)
            except LoftError as e:
                skipped += [{"path": r["path"], "why": e.detail} for r in rows]
                continue
            got = res.data
            skipped += [{"path": s.get("path"), "why": s.get("why") or "skipped"} for s in got.get("skipped") or []]
            entries += self.keep(lib.uid, cid, got.get("entries") or [], reason)
        self.log(lib.uid, actor, entries, body.get("project_id") if isinstance(body.get("project_id"), int) else None)
        return {"entries": entries, "skipped": skipped}

    def record(self, uid: int, cid: int, entries: list[dict[str, Any]], actor: Actor, project_id: int | None) -> None:
        """Cleaning the press did by itself (after a build, or daily)."""
        done = []
        for e in entries:
            if isinstance(e, dict) and e.get("id") and not self.db.val(
                    "SELECT 1 FROM trash WHERE computer_id=? AND press_id=?", (cid, str(e["id"]))):
                done += self.keep(uid, cid, [e], str(e.get("reason") or "daily"))
        for e in done:
            if e["kind"] == "pdf":
                self.core.activity.log(uid, actor, "pdf.replace", posixpath.basename(e["paths"][0]) if e["paths"] else "PDF",
                                       e["project_id"], {"bytes": e["bytes"]}, {"op": "trash.restore", "ids": [e["id"]]})
                self.core.bus.publish([uid], {"type": "trash.changed"})
        self.log(uid, actor, [e for e in done if e["kind"] != "pdf"], project_id)

    def _pdf_project(self, uid: int, cid: int, paths: list[str]) -> int | None:
        return self.db.val("SELECT project_id FROM versions WHERE user_id=? AND computer_id=? AND path=?",
                           (uid, cid, paths[0][:-4] + ".tex")) if len(paths) == 1 else None

    def keep(self, uid: int, cid: int, entries: list[dict[str, Any]], reason: str) -> list[dict[str, Any]]:
        pmap = self._project_map(uid)
        out = []
        for e in entries:
            paths = [str(x) for x in e.get("paths") or []]
            items = []
            for i in range(0, len(paths), 400):
                part = paths[i:i + 400]
                items += self.db.q(f"SELECT * FROM leftovers WHERE computer_id=? AND path IN ({marks(len(part))})", [cid] + part)
                self.db.x(f"DELETE FROM leftovers WHERE computer_id=? AND path IN ({marks(len(part))})", [cid] + part)
            pids = {pmap.get((cid, f"{posixpath.dirname(r['path'])}/{r['stem']}")) for r in items} - {None}
            tid = self.db.x("INSERT INTO trash(user_id, computer_id, press_id, at, files, bytes, reason, paths, items, "
                            "expires_at, project_id, kind) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                            (uid, cid, str(e.get("id")), _num(e.get("at")) or time.time(),
                             int(e.get("files") or len(paths)), int(e.get("bytes") or sum(r["size"] for r in items)),
                             reason, jdump(paths), jdump([{k: r[k] for k in ("path", "size", "mtime", "ext", "stem")}
                                                          for r in items]),
                             _num(e.get("expires_at")) or time.time() + 86400 * int(self.core.setting("trash_days")),
                             pids.pop() if len(pids) == 1 else self._pdf_project(uid, cid, paths) if e.get("kind") == "pdf" else None,
                             "pdf" if e.get("kind") == "pdf" else "leftovers")).lastrowid
            out.append(self.entry_out(self.db.one("SELECT * FROM trash WHERE id=?", (tid,)) or {}))
        return out

    def log(self, uid: int, actor: Actor, entries: list[dict[str, Any]], project_id: int | None) -> None:
        if not entries:
            return
        files = sum(e["files"] for e in entries)
        self.core.activity.log(uid, actor, "clean", f"{files} leftover{'s' if files != 1 else ''}", project_id,
                               {"files": files, "bytes": sum(e["bytes"] for e in entries)},
                               {"op": "trash.restore", "ids": [e["id"] for e in entries]})
        self.core.bus.publish([uid], {"type": "trash.changed"})

    # ------------------------------------------------------------------ trash

    def entry_out(self, t: dict[str, Any]) -> dict[str, Any]:
        name = self.db.val("SELECT name FROM computers WHERE id=?", (t["computer_id"],))
        return {"id": t["id"], "computer_id": t["computer_id"], "computer": name, "at": iso(t["at"]), "files": t["files"],
                "bytes": t["bytes"], "reason": t["reason"], "why": why(t), "paths": jload(t["paths"], [])[:50],
                "expires_at": iso(t["expires_at"]), "project_id": t["project_id"], "kind": t["kind"], "created_at": iso(t["at"])}

    def trash(self, lib: Library, start: str | None = None, end: str | None = None, by: str = "") -> dict[str, Any]:
        where, args = within(start, end, by, self.core.changes.tz, "at", "at")
        rows = self.db.q(f"SELECT * FROM trash WHERE {' AND '.join(['user_id=? AND gone=0 AND expires_at>?', *where])} ORDER BY id DESC",
                         (lib.uid, time.time(), *args))
        return {"entries": [self.entry_out(t) for t in rows], "bytes": sum(t["bytes"] for t in rows)}

    def record_file_trash(self, v: dict[str, Any], path: str, f: dict[str, Any] | None, data: dict[str, Any]) -> int:
        abs_ = f"{v['dir']}/{path}"
        return self.db.x("INSERT INTO trash(user_id, computer_id, press_id, at, files, bytes, reason, paths, expires_at, "
                         "project_id, kind) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                         (v["user_id"], v["computer_id"], str(data.get("trash_id") or data.get("id")), time.time(), 1,
                          int((f or {}).get("size") or 0), "button", jdump([abs_]),
                          time.time() + 86400 * int(self.core.setting("trash_days")), v["project_id"], "file")).lastrowid

    async def restore(self, lib: Library, tid: Any, actor: Actor, log: bool = True) -> dict[str, Any]:
        t = lib.own("trash", tid, "trash entry")
        if t["gone"]:
            raise NotFound("That trash entry is gone.")
        res = await self.core.press(t["computer_id"], "trash_restore", {"id": t["press_id"]}, timeout=60)
        skipped = res.data.get("skipped") or []
        skipped_paths = {s.get("path") for s in skipped if isinstance(s, dict)}
        restored = int(res.data.get("restored") if res.data.get("restored") is not None else t["files"] - len(skipped))
        with self.db.tx():
            if skipped_paths:       # what couldn't go back stays in the trash
                self.db.x("UPDATE trash SET files=?, paths=?, items=? WHERE id=?",
                          (len(skipped_paths), jdump(sorted(str(x) for x in skipped_paths)),
                           jdump([i for i in jload(t["items"], []) if i["path"] in skipped_paths]), t["id"]))
            else:
                self.db.x("UPDATE trash SET gone=1 WHERE id=?", (t["id"],))
            for it in jload(t["items"], []):
                if it["path"] not in skipped_paths:
                    self.core.ingest.leftovers(t["computer_id"], [it])
            if log:
                self.core.activity.log(lib.uid, actor, "trash.restore", f"{restored} file{'s' if restored != 1 else ''}",
                                       t["project_id"], {"trash_id": t["id"]}, title=file_title(jload(t["paths"], []), t["files"]))
        self.core.bus.publish([lib.uid], {"type": "trash.changed"})
        return {"restored": restored, "skipped": skipped, "names": res.data.get("names") or []}

    async def purge(self, lib: Library, tid: Any, actor: Actor) -> None:
        t = lib.own("trash", tid, "trash entry")
        if not t["gone"]:
            await self.core.press(t["computer_id"], "trash_purge", {"id": t["press_id"]}, timeout=60)
        with self.db.tx():
            self.db.x("UPDATE trash SET gone=1 WHERE id=?", (t["id"],))
            self.core.activity.log(lib.uid, actor, "trash.purge", f"{t['files']} file{'s' if t['files'] != 1 else ''}",
                                   t["project_id"], {"bytes": t["bytes"]}, object=f"trash:{t['id']}",
                                   title=file_title(jload(t["paths"], []), t["files"]))
        self.core.bus.publish([lib.uid], {"type": "trash.changed"})

    async def _undo_clean(self, lib: Library, u: dict[str, Any], force: bool, a: Actor) -> dict[str, Any]:
        restored, skipped = 0, []
        for tid in u.get("ids") or []:
            try:
                got = await self.restore(lib, tid, a, log=False)
            except NotFound:
                continue
            restored += got["restored"]
            skipped += got["skipped"]
        return {"restored": restored, "skipped": skipped}

    def sweep(self) -> None:
        now = time.time()
        with self.db.tx():
            for t in self.db.q("SELECT * FROM trash WHERE gone=0 AND expires_at<? AND kind='file'", (now,)):      # leftovers go quietly
                self.core.activity.log(t["user_id"], SYSTEM, "trash.expire", f"{t['files']} file{'s' if t['files'] != 1 else ''}",
                                       t["project_id"], object=f"trash:{t['id']}", quiet=True,
                                       title=file_title(jload(t["paths"], []), t["files"]))
            self.db.x("UPDATE trash SET gone=1 WHERE gone=0 AND expires_at<?", (now,))


def _int(x: Any) -> int:
    try:
        return int(x)
    except (TypeError, ValueError):
        raise Invalid("computer_id must be a number.") from None


def _num(x: Any) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None

