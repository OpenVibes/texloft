"""Reading and changing the files of a version: through the press when the computer is on, from the stored copy
when it is off (reads only). Every save keeps a saved state, is in the activity log and can be undone."""

from __future__ import annotations

import base64
import posixpath
import time
from typing import TYPE_CHECKING, Any

from .. import diffing
from ..blobs import decode, encode, sha256
from ..db import Actor, Conflict, Invalid, Locked, NotFound, iso, jdump, jload
from ..hub import Offline, Timeout
from .library import Library, is_text, mime_of, visible_files, watchers
from .paths import clean_rel, join

if TYPE_CHECKING:
    from ..core import Core

KIND_BY_EXT = {"tex": "tex", "ltx": "tex", "bib": "bib", "cls": "class", "sty": "style", "bst": "bst",
               "png": "figure", "jpg": "figure", "jpeg": "figure", "pdf": "figure", "eps": "figure", "svg": "figure",
               "gif": "figure", "webp": "figure", "tif": "figure", "tiff": "figure", "ttf": "font", "otf": "font",
               "csv": "data", "dat": "data", "tsv": "data", "txt": "data"}
SITTING_GAP, SITTING_MAX = 300, 1800        # saves this close together are one entry in the history, up to half an hour


def kind_of(path: str) -> str:
    return KIND_BY_EXT.get(path.rsplit(".", 1)[-1].lower() if "." in path else "", "other")


class Edits:
    def __init__(self, core: "Core"):
        self.core, self.db = core, core.db
        core.activity.on("file.save", self._undo_save)
        core.activity.on("file.move", self._undo_move)
        core.activity.on("file.trash", self._undo_trash)
        core.activity.on("file.unupload", self._undo_upload)
        core.activity.on("file.adopt", self._undo_adopt)

    # ------------------------------------------------------------------ paths

    def entry(self, v: dict[str, Any], path: str, create: bool = False) -> tuple[str, dict[str, Any] | None]:
        """(path, file entry) for a path in this version; refuses anything outside its folder that isn't already one of its files."""
        raw = (path or "").strip()
        known = {f["path"]: f for f in visible_files(v)}
        if raw in known:
            return raw, known[raw]
        p = clean_rel(raw)
        if p in known:
            return p, known[p]
        if p.startswith("../") or not create:
            raise NotFound("That file isn't part of this document.")
        return p, None

    # ------------------------------------------------------------------ reading

    async def read(self, v: dict[str, Any], path: str) -> dict[str, Any]:
        p, f = self.entry(v, path)
        abs_ = join(v["dir"], p)
        read_only = v.get("role") == "viewer" or not (f and is_text(f)) or bool(v["removed"])
        try:
            res = await self.core.press(v["computer_id"], "read", {"abs": abs_}, timeout=20, fallback=True)
        except (Offline, Timeout):
            res = None
        if res is not None and res.body is not None:
            text, enc = decode(res.body)
            sha = res.data.get("sha") or sha256(res.body)
            if f and is_text(f) and len(res.body) <= 4 << 20:
                self.core.blobs.put(res.body, "source")
                if f.get("sha") != sha:
                    self._update_entry(v, p, sha, len(res.body), res.data.get("mtime"))
            return {"path": p, "text": text, "sha": sha, "size": len(res.body), "modified_at": iso(res.data.get("mtime")),
                    "live": True, "encoding": enc, "read_only": read_only}
        data = self.core.blobs.get(f.get("sha") if f else None)
        if data is None:
            raise Locked("The computer is off and this file isn't stored on the server.", code="offline")
        text, enc = decode(data)
        return {"path": p, "text": text, "sha": f["sha"], "size": len(data), "modified_at": iso(f.get("mtime")),
                "live": False, "encoding": enc, "read_only": True}

    async def raw(self, v: dict[str, Any], path: str) -> tuple[bytes, str, str]:
        p, f = self.entry(v, path)
        try:
            res = await self.core.press(v["computer_id"], "read", {"abs": join(v["dir"], p)}, timeout=60, fallback=True)
        except (Offline, Timeout):
            res = None
        if res is not None and res.body is not None:
            return res.body, mime_of(p), p
        data = self.core.blobs.get(f.get("sha") if f else None)
        if data is None:
            raise Locked("The computer is off and this file isn't stored on the server.", code="offline")
        return data, mime_of(p), p

    # ------------------------------------------------------------------ writing

    async def write(self, v: dict[str, Any], path: str, text: str, base_sha: str | None, actor: Actor, *,
                    create: bool = False, message: str | None = None, kind: str = "save",
                    undoable: bool = True, force: bool = False) -> dict[str, Any]:
        if v["removed"]:
            raise Conflict("This version is gone from disk. Restore it into the main version instead.")
        self.core.check_lent(v)
        p, f = self.entry(v, path, create=create)
        if f is None and not create:
            raise NotFound("That file isn't part of this document.")
        if f is not None and not is_text(f):
            raise Invalid("Only text files can be edited here.")
        if f is None and base_sha:
            raise Invalid("A new file has no base_sha.")
        if f is not None and base_sha is None and not force:
            base_sha = f.get("sha")             # no base given: still refuse if the file moved on since we last saw it
        abs_ = join(v["dir"], p)
        before_text = None
        if f and f.get("sha"):
            before_text = self.core.blobs.text(f["sha"])
        enc = "utf-8"
        if f and f.get("sha") and self.core.blobs.get(f["sha"]) is not None:
            enc = decode(self.core.blobs.get(f["sha"]) or b"")[1]
        data = encode(text, enc)
        args = {"abs": abs_, "base_sha": base_sha if f else None, "b64": base64.b64encode(data).decode(),
                "create": f is None}
        try:
            res = await self.core.press(v["computer_id"], "write", args, timeout=30)
        except Conflict as e:
            if e.code != "changed":
                raise
            cur = await self.read(v, p)
            raise Conflict("The file changed on disk since you opened it.", code="changed", sha=cur["sha"],
                           text=cur["text"]) from None
        sha = res.data.get("sha") or sha256(data)
        if f and sha == f.get("sha"):               # nothing changed: no entry in the history for it
            last = self.db.val("SELECT MAX(id) FROM states WHERE version_id=?", (v["id"],))
            return {"path": p, "sha": sha, "size": len(data), "modified_at": iso(f.get("mtime")),
                    "state_key": f"s{last}" if last else f"v{v['id']}"}
        if before_text is None and base_sha:
            before_text = self.core.blobs.text(base_sha)
        stats = diffing.compare(before_text or "", text) if before_text is not None else {"words_added": len(text.split()), "words_removed": 0}
        self.core.blobs.put(data, "source")
        mtime = res.data.get("mtime") or time.time()
        sitting = self._sitting(v, p, f, actor, message) if undoable and kind == "save" else None
        with self.db.tx():
            if f and not sitting:
                self._keep_start(v, p, f)
            if f is None:
                files = jload(v["files"], [])
                files.append({"path": p, "abs": abs_, "kind": kind_of(p), "size": len(data), "mtime": mtime, "sha": sha,
                              "state": "unused", "used_by": []})
                self._set_files(v, files)
            else:
                self._update_entry(v, p, sha, len(data), mtime)
            if sitting:
                state = self._go_on(v, sitting, sha, text, stats)
            else:
                state = self.save_state(v, kind, actor, message, stats)
            if undoable and not sitting:
                self.core.activity.log(v["user_id"], actor, "file.save" if f else "file.create", f"{posixpath.basename(p)}",
                                       v["project_id"], {"version_id": v["id"], "path": p, "state": f"s{state}",
                                                         "added": stats["words_added"], "removed": stats["words_removed"]},
                                       {"op": "file.save", "version_id": v["id"], "path": p,
                                        "before": f.get("sha") if f else None, "after": sha})
        self.changed(v, [p])
        self.core.builds.auto_on_save(v["id"], actor)
        return {"path": p, "sha": sha, "size": len(data), "modified_at": iso(mtime), "state_key": f"s{state}"}

    def _sitting(self, v: dict[str, Any], path: str, f: dict[str, Any] | None, actor: Actor,
                 message: str | None) -> dict[str, Any] | None:
        """The change this save carries on from: the same person in the same file minutes ago. Autosave would otherwise
        fill the history with one entry per pause; one sitting is one entry, and undoing it goes back to its start."""
        if message or not f or v["project_id"] is None:
            return None
        a = self.db.one("SELECT * FROM activity WHERE project_id=? AND quiet IS NULL ORDER BY id DESC LIMIT 1", (v["project_id"],))
        if not a or a["action"] != "file.save" or a["undone_at"] or (a["actor_id"], a["who"], a["via"]) != (
                actor.user_id, actor.who[:80], actor.via):
            return None
        d, u, now = jload(a["detail"], {}), jload(a["undo"], {}) or {}, time.time()
        if d.get("version_id") != v["id"] or d.get("path") != path or u.get("after") != f.get("sha") \
                or now - a["at"] > SITTING_GAP or now - d.get("since", a["at"]) > SITTING_MAX:
            return None
        s = self.db.one("SELECT * FROM states WHERE version_id=? ORDER BY id DESC LIMIT 1", (v["id"],))
        if not s or s["kind"] != "save" or s["message"] or f"s{s['id']}" != d.get("state"):
            return None
        return {"activity": a, "detail": d, "undo": u, "state": s}

    def _go_on(self, v: dict[str, Any], sitting: dict[str, Any], sha: str, text: str, step: dict[str, Any]) -> int:
        a, d, u, s = sitting["activity"], sitting["detail"], sitting["undo"], sitting["state"]
        start = self.core.blobs.text(u.get("before"))
        total = diffing.compare(start, text) if start is not None else \
            {"words_added": (s["added"] or 0) + step["words_added"], "words_removed": (s["removed"] or 0) + step["words_removed"]}
        words = None if s["words"] is None else max(0, s["words"] + step["words_added"] - step["words_removed"])
        files = self._state_files(v)
        self.db.x("UPDATE states SET at=?, files=?, words=?, added=?, removed=? WHERE id=?",
                  (time.time(), jdump(files), words, total["words_added"], total["words_removed"], s["id"]))
        self.core.blobs.set_refs(f"s:{s['id']}", [f["sha"] for f in files])
        self.core.activity.extend(a, {**d, "since": d.get("since", a["at"]), "added": total["words_added"],
                                      "removed": total["words_removed"]}, {**u, "after": sha})
        return s["id"]

    def _keep_start(self, v: dict[str, Any], path: str, f: dict[str, Any]) -> None:
        """Before the first edit here, or after one made elsewhere: keep the text the edit starts from in the history."""
        last = self.db.one("SELECT files FROM states WHERE version_id=? ORDER BY id DESC LIMIT 1", (v["id"],))
        kept = {x["path"]: x["sha"] for x in jload(last["files"], [])} if last else {}
        if f.get("sha") and kept.get(path) != f["sha"] and self.core.blobs.get(f["sha"]) is not None:
            self.save_state(v, "disk", None, None)

    def changed(self, v: dict[str, Any], paths: list[str]) -> None:
        self.core.bus.publish(watchers(self.core, v["project_id"], v["user_id"]),
                              {"type": "version.changed", "version_id": v["id"], "project_id": v["project_id"], "paths": paths})
        if v["project_id"]:
            self.core.updater.project_changed(v["project_id"])
        self.core.updater.request(v["user_id"], delay=0.5)

    def _update_entry(self, v: dict[str, Any], path: str, sha: str, size: int, mtime: Any) -> None:
        files = jload(self.db.val("SELECT files FROM versions WHERE id=?", (v["id"],)), [])
        for f in files:
            if f.get("path") == path:
                f.update(sha=sha, size=size, mtime=mtime or time.time())
        self._set_files(v, files)

    def _set_files(self, v: dict[str, Any], files: list[dict[str, Any]]) -> None:
        now = time.time()
        self.db.x("UPDATE versions SET files=?, mtime=MAX(mtime, ?), updated_at=? WHERE id=?", (jdump(files), now, now, v["id"]))
        v["files"] = jdump(files)
        v["mtime"] = max(v.get("mtime") or 0, now)
        self.core.ingest.set_refs(v["id"])

    def _state_files(self, v: dict[str, Any]) -> list[dict[str, Any]]:
        return [{"path": f["path"], "sha": f["sha"], "size": f.get("size") or 0}
                for f in jload(self.db.val("SELECT files FROM versions WHERE id=?", (v["id"],)), [])
                if is_text(f) and f.get("sha") and f.get("state") != "missing"]

    def save_state(self, v: dict[str, Any], kind: str, actor: Actor | None, message: str | None,
                   stats: dict[str, Any] | None = None) -> int:
        files = self._state_files(v)
        last = self.db.one("SELECT files FROM states WHERE version_id=? ORDER BY id DESC LIMIT 1", (v["id"],))
        if kind == "build" and last and jload(last["files"], []) == files:
            return self.db.val("SELECT MAX(id) FROM states WHERE version_id=?", (v["id"],))
        info = jload(self.db.val("SELECT info FROM versions WHERE id=?", (v["id"],)), {}) or {}
        words = info.get("words")
        if stats and words is not None:
            words = max(0, words + stats.get("words_added", 0) - stats.get("words_removed", 0))
        sid = self.db.x("INSERT INTO states(user_id, project_id, version_id, at, kind, by, message, files, words, added, removed) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (v["user_id"], v["project_id"], v["id"], time.time(), kind, actor.who if actor else "press",
                         (message or "")[:300] or None, jdump(files), words,
                         (stats or {}).get("words_added"), (stats or {}).get("words_removed"))).lastrowid
        self.core.blobs.set_refs(f"s:{sid}", [f["sha"] for f in files])
        return sid

    async def upload(self, v: dict[str, Any], path: str, data: bytes, actor: Actor) -> dict[str, Any]:
        self.core.check_lent(v)
        p = clean_rel(path)
        if p.startswith("../"):
            raise Invalid("Uploads go inside the document's folder.")
        if any(f.get("path") == p for f in jload(v["files"], [])):
            raise Conflict("A file with that name is already there. Pick another name.")
        abs_ = join(v["dir"], p)
        res = await self.core.press(v["computer_id"], "write",
                                    {"abs": abs_, "base_sha": None, "b64": base64.b64encode(data).decode(), "create": True},
                                    timeout=120)
        sha = res.data.get("sha") or sha256(data)
        entry = {"path": p, "abs": abs_, "kind": kind_of(p), "size": len(data), "mtime": res.data.get("mtime") or time.time(),
                 "sha": sha, "state": "unused", "used_by": []}
        if is_text(entry) and len(data) <= 4 << 20:
            self.core.blobs.put(data, "source")
        files = jload(v["files"], []) + [entry]
        with self.db.tx():
            self._set_files(v, files)
            self.core.activity.log(v["user_id"], actor, "file.upload", posixpath.basename(p), v["project_id"],
                                   {"version_id": v["id"], "path": p, "size": len(data)},
                                   {"op": "file.unupload", "version_id": v["id"], "path": p, "sha": sha})
        if entry["kind"] == "figure":
            self.core.covers.want_figure(v["computer_id"], abs_, sha)
        self.changed(v, [p])
        lib = Library(self.core, v["user_id"])
        v2 = lib.version(v["id"])
        return next(x for x in lib.files_out(v2)["files"] if x["path"] == p)

    async def move(self, v: dict[str, Any], path: str, to: str, actor: Actor, log: bool = True) -> dict[str, Any]:
        self.core.check_lent(v)
        p, f = self.entry(v, path)
        if p == v["root"]:
            raise Invalid("The root file can't be moved here.")
        dest = clean_rel(to)
        if dest.startswith("../"):
            raise Invalid("Files can only move inside the document's folder.")
        if any(x.get("path") == dest for x in jload(v["files"], [])):
            raise Conflict("There is already a file with that name.")
        await self.core.press(v["computer_id"], "move", {"abs": join(v["dir"], p), "to": join(v["dir"], dest)})
        files = jload(v["files"], [])
        for x in files:
            if x.get("path") == p:
                x.update(path=dest, abs=join(v["dir"], dest))
        with self.db.tx():
            self._set_files(v, files)
            if log:
                self.core.activity.log(v["user_id"], actor, "file.move", f"{p} → {dest}", v["project_id"],
                                       {"version_id": v["id"], "path": p, "to": dest},
                                       {"op": "file.move", "version_id": v["id"], "path": dest, "to": p})
        self.changed(v, [p, dest])
        return {"ok": True, "path": dest}

    async def delete(self, v: dict[str, Any], path: str, actor: Actor) -> dict[str, Any]:
        p, f = self.entry(v, path)
        if p == v["root"]:
            raise Invalid("The root file can't be deleted here.")
        self.core.check_lent(v)
        res = await self.core.press(v["computer_id"], "trash_file", {"abs": join(v["dir"], p)})
        with self.db.tx():
            trash_id = self.core.cleaning.record_file_trash(v, p, f, res.data)
            files = [x for x in jload(v["files"], []) if x.get("path") != p]
            self._set_files(v, files)
            self.core.activity.log(v["user_id"], actor, "file.delete", posixpath.basename(p), v["project_id"],
                                   {"version_id": v["id"], "path": p},
                                   {"op": "file.trash", "trash_id": trash_id, "version_id": v["id"], "entry": f})
        self.changed(v, [p])
        return {"ok": True, "trash_id": trash_id}

    async def adopt(self, v: dict[str, Any], items: list[dict[str, Any]], actor: Actor) -> dict[str, Any]:
        if v["removed"]:
            raise Conflict("This version is gone from disk.")
        if not isinstance(items, list) or not items:
            raise Invalid("Give at least one file to adopt.")
        self.core.check_lent(v)
        files = jload(v["files"], [])
        by_path = {f.get("path"): f for f in files}
        adopted_paths: list[str] = []
        undo_entries: list[dict[str, Any]] = []
        skipped: list[dict[str, str]] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            raw_path = str(it.get("path") or "").strip()
            src = str(it.get("from") or "").strip()
            f = by_path.get(raw_path)
            if not f or f.get("state") != "missing":
                skipped.append({"path": raw_path, "why": "not a missing file"})
                continue
            if src not in (f.get("found") or []):
                skipped.append({"path": raw_path, "why": "source not in found list"})
                continue
            try:
                dest = clean_rel(raw_path)
            except Invalid as e:
                skipped.append({"path": raw_path, "why": e.detail})
                continue
            if dest.startswith("../"):
                skipped.append({"path": raw_path, "why": "outside the document folder"})
                continue
            try:
                r = await self.core.press(v["computer_id"], "read", {"abs": src}, timeout=60)
                if r.body is None:
                    skipped.append({"path": raw_path, "why": "couldn't read source"})
                    continue
                abs_dest = join(v["dir"], dest)
                w = await self.core.press(
                    v["computer_id"], "write",
                    {"abs": abs_dest, "base_sha": None, "b64": base64.b64encode(r.body).decode(), "create": True},
                    timeout=60,
                )
            except Exception as e:  # noqa: BLE001
                skipped.append({"path": raw_path, "why": getattr(e, "detail", str(e))})
                continue
            before_f = dict(f)
            sha = w.data.get("sha") or sha256(r.body)
            f.update(path=dest, abs=abs_dest, size=len(r.body), mtime=w.data.get("mtime") or time.time(),
                     sha=sha, state="used", found=[])
            if is_text(f) and len(r.body) <= 4 << 20:
                self.core.blobs.put(r.body, "source")
            if f.get("kind") == "figure":
                self.core.covers.want_figure(v["computer_id"], abs_dest, sha)
            adopted_paths.append(dest)
            undo_entries.append({"path": dest, "sha": sha, "before": before_f})
        if adopted_paths:
            with self.db.tx():
                self._set_files(v, files)
                self.core.activity.log(
                    v["user_id"], actor, "file.adopt",
                    f"{len(adopted_paths)} file{'s' if len(adopted_paths) != 1 else ''}",
                    v["project_id"], {"version_id": v["id"], "paths": adopted_paths},
                    {"op": "file.adopt", "version_id": v["id"], "items": undo_entries},
                )
            self.changed(v, adopted_paths)
        lib = Library(self.core, v["user_id"])
        v2 = lib.version(v["id"])
        out_files = [x for x in lib.files_out(v2)["files"] if x["path"] in set(adopted_paths)]
        return {"files": out_files, "skipped": skipped}

    async def _undo_adopt(self, lib: Library, u: dict[str, Any], force: bool, a: Actor) -> dict[str, Any]:
        v = lib.version(u["version_id"], "own")
        files = jload(v["files"], [])
        removed = []
        for it in u.get("items") or []:
            p = it["path"]
            try:
                await self.core.press(v["computer_id"], "trash_file", {"abs": join(v["dir"], p)})
            except Exception:  # noqa: BLE001
                if not force:
                    raise
            for idx, x in enumerate(files):
                if x.get("path") == p:
                    files[idx] = it["before"]
                    break
            removed.append(p)
        if removed:
            self._set_files(v, files)
            self.changed(v, removed)
        return {"paths": removed}

    # ------------------------------------------------------------------ undo

    async def _undo_save(self, lib: Library, u: dict[str, Any], force: bool, a: Actor) -> dict[str, Any]:
        v = lib.version(u["version_id"], "edit")
        p, f = self.entry(v, u["path"])
        if f and f.get("sha") != u["after"] and not force:
            raise Conflict("The file changed again since. Undo anyway with force.", code="changed")
        if u["before"] is None:
            return await self.delete(v, p, a)
        text = self.core.blobs.text(u["before"])
        if text is None:
            raise Conflict("The earlier text isn't stored any more.")
        return await self.write(v, p, text, None if force else u["after"], a, message="Undo", undoable=False,
                                force=force)

    async def _undo_upload(self, lib: Library, u: dict[str, Any], force: bool, a: Actor) -> dict[str, Any]:
        v = lib.version(u["version_id"], "edit")
        p, f = self.entry(v, u["path"])
        if f and f.get("sha") != u["sha"] and not force:
            raise Conflict("The file changed since it was uploaded. Undo anyway with force.", code="changed")
        return await self.delete(v, p, a)

    async def _undo_move(self, lib: Library, u: dict[str, Any], force: bool, a: Actor) -> dict[str, Any]:
        v = lib.version(u["version_id"], "edit")
        return await self.move(v, u["path"], u["to"], a, log=False)

    async def _undo_trash(self, lib: Library, u: dict[str, Any], force: bool, a: Actor) -> dict[str, Any]:
        got = await self.core.cleaning.restore(lib, u["trash_id"], a, log=False)
        v = lib.version(u["version_id"], "edit")
        if u.get("entry") and not any(x.get("path") == u["entry"]["path"] for x in jload(v["files"], [])):
            self._set_files(v, jload(v["files"], []) + [u["entry"]])
            self.changed(v, [u["entry"]["path"]])
        return got

