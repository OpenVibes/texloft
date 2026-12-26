"""Zips made on the server (stored sources plus files read from the press), arXiv-ready zips, imports and new
documents from templates.

Imports are unzipped here with care: no absolute paths, no `..`, no links, size and count limits. The press only
gets plain files to write (`make_project`).
"""

from __future__ import annotations

import base64
import io
import json
import posixpath
import re
import stat
import time
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..blobs import decode, sha256
from ..db import Actor, Conflict, Invalid, LoftError, NotFound, jdump, jload
from ..tex import parse
from .library import Library, is_text
from .paths import inside, join, slug, stem

if TYPE_CHECKING:
    from ..core import Core

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"
MAX_UNZIPPED = 600 << 20
MAX_MEMBERS = 5000
VERBATIM = re.compile(r"\\(begin|end)\{(verbatim\*?|lstlisting|minted|comment|Verbatim\*?|alltt)\}")
GRAPHICS = re.compile(r"(\\(?:includegraphics|includepdf|includesvg)\*?\s*(?:\[[^\]]*\]\s*)?\{)([^}]*)(\})")
GRAPHICSPATH = re.compile(r"\\graphicspath\s*\{(?:\s*\{[^}]*\}\s*)*\}")
FIG_EXTS = (".pdf", ".png", ".jpg", ".jpeg", ".eps", ".svg", ".ps", ".jbig2", ".jb2")


def strip_comments_keep(text: str) -> str:
    """Comments out, for arXiv: whole-comment lines go, a trailing `%` stays where it joined lines. Verbatim-like
    bodies and lines with \\url or \\href are left alone."""
    out, verb = [], 0
    for line in text.split("\n"):
        for m in VERBATIM.finditer(line):
            verb += 1 if m.group(1) == "begin" else -1
        verb = max(verb, 0)
        if verb or "\\url" in line or "\\href" in line or "%" not in line:
            out.append(line)
            continue
        cut = _comment_at(line)
        if cut is None:
            out.append(line)
        elif not line[:cut].strip():
            continue
        else:
            out.append(line[:cut].rstrip() + "%")
    return "\n".join(out)


def _comment_at(line: str) -> int | None:
    i = 0
    while True:
        i = line.find("%", i)
        if i < 0:
            return None
        n = 0
        j = i - 1
        while j >= 0 and line[j] == "\\":
            n += 1
            j -= 1
        if n % 2 == 0:
            return i
        i += 1


def safe_unzip(data: bytes) -> dict[str, bytes]:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise Invalid("That isn't a zip file.") from None
    out: dict[str, bytes] = {}
    total = 0
    members = [i for i in zf.infolist() if not i.is_dir()]
    if len(members) > MAX_MEMBERS:
        raise Invalid(f"The zip has more than {MAX_MEMBERS} files.")
    for info in members:
        name = info.filename.replace("\\", "/")
        parts = name.split("/")
        if name.startswith("/") or re.match(r"^[A-Za-z]:", name) or ".." in parts or "\x00" in name:
            raise Invalid(f"The zip has an unsafe path: {name[:120]}")
        if stat.S_ISLNK(info.external_attr >> 16):
            raise Invalid(f"The zip has a link, which isn't allowed: {name[:120]}")
        if parts[0] == "__MACOSX" or parts[-1] == ".DS_Store" or any(p == "" for p in parts):
            continue
        total += info.file_size
        if total > MAX_UNZIPPED:
            raise Invalid("The zip unpacks to more than 600 MB.")
        with zf.open(info) as f:
            blob = f.read(info.file_size + 1)
        if len(blob) > info.file_size:
            raise Invalid("The zip is damaged.")
        out[name] = blob
    if not out:
        raise Invalid("The zip is empty.")
    tops = {n.split("/", 1)[0] for n in out}
    if len(tops) == 1 and all("/" in n for n in out):
        cut = len(tops.pop()) + 1
        out = {n[cut:]: b for n, b in out.items()}
    return out


def find_root(files: dict[str, bytes]) -> str:
    roots = []
    for name, data in files.items():
        if name.lower().endswith((".tex", ".ltx")) and parse.is_root(decode(data)[0]):
            roots.append(name)
    if not roots:
        raise Invalid("There's no .tex file with \\documentclass in it.")
    return sorted(roots, key=lambda n: (stem(n).lower() not in ("main", "paper", "thesis"), n.count("/"), n))[0]


class Exports:
    def __init__(self, core: "Core"):
        self.core, self.db = core, core.db

    # ------------------------------------------------------------------ export

    async def _bytes(self, v: dict[str, Any], f: dict[str, Any]) -> bytes | None:
        data = self.core.blobs.get(f.get("sha")) if f.get("sha") else None
        if data is not None:
            return data
        try:
            res = await self.core.press(v["computer_id"], "read", {"abs": join(v["dir"], f["path"])}, timeout=60)
        except LoftError:
            return None
        return res.body

    async def export(self, lib: Library, v: dict[str, Any], what: str) -> tuple[bytes, str, str]:
        name = slug(lib.project(v["project_id"])["title"] if v["project_id"] else stem(v["root"]))
        if what == "pdf":
            data = self.core.blobs.get(v["pdf_sha"])
            if data is None:
                raise NotFound("There's no PDF yet. Build it first.")
            return data, f"{name}.pdf", "application/pdf"
        if what not in ("sources", "arxiv"):
            raise Invalid("what must be sources, arxiv or pdf.")
        files = [f for f in lib.visible_files(v) if f.get("state") in ("used", None) or f["path"] == v["root"]]
        got: dict[str, bytes] = {}
        missing: list[str] = []
        for f in files:
            data = await self._bytes(v, f)
            if data is None:
                missing.append(f["path"])
            else:
                got[_inside_name(f["path"])] = data
        if what == "arxiv":
            got = await self._arxiv(v, files, got, missing)
        if missing:
            got["MISSING.txt"] = ("These files couldn't be read (the computer is off and they aren't stored):\n"
                                  + "\n".join(missing) + "\n").encode()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for path in sorted(got):
                zf.writestr(f"{name}/{path}", got[path])
        return buf.getvalue(), f"{name}{'-arxiv' if what == 'arxiv' else ''}.zip", "application/zip"

    async def _arxiv(self, v: dict[str, Any], files: list[dict[str, Any]], got: dict[str, bytes],
                     missing: list[str]) -> dict[str, bytes]:
        figures = [f for f in files if f.get("kind") == "figure" and _inside_name(f["path"]) in got]
        taken = {p for p in got if "/" not in p}
        flat: dict[str, str] = {}
        for f in figures:
            old = _inside_name(f["path"])
            if "/" not in old:
                continue
            new = posixpath.basename(old)
            if new in taken:
                new = old.replace("/", "_")
            taken.add(new)
            flat[old] = new
        texts: dict[str, str] = {}
        for p, data in got.items():
            if p.lower().endswith((".tex", ".ltx", ".sty", ".cls")):
                texts[p] = decode(data)[0]
        for f in figures:
            old = _inside_name(f["path"])
            new = flat.get(old)
            if not new:
                continue
            for src in list(texts):
                texts[src] = _rewrite_all(texts[src], old, new)
            got[new] = got.pop(old)
        for p, t in texts.items():
            if flat:
                t = GRAPHICSPATH.sub("", t)
            got[p] = strip_comments_keep(t).encode("utf-8")
        bbl = f"{stem(v['root'])}.bbl"
        info = jload(v["info"], {}) or {}
        if info.get("bib") not in (None, "none") and bbl not in got:
            try:
                res = await self.core.press(v["computer_id"], "read", {"abs": join(v["dir"], bbl)}, timeout=30)
                if res.body:
                    got[bbl] = res.body
            except LoftError:
                missing.append(bbl + " (build once with the computer on)")
        return got

    # ------------------------------------------------------------------ templates

    def builtin(self) -> list[dict[str, Any]]:
        out = []
        for d in sorted(TEMPLATES.iterdir()) if TEMPLATES.is_dir() else []:
            meta_p = d / "template.json"
            if not meta_p.is_file():
                continue
            try:
                meta = json.loads(meta_p.read_text())
            except (OSError, ValueError):
                continue
            out.append({"id": d.name, "name": meta.get("name") or d.name, "description": meta.get("description") or "",
                        "kind": meta.get("kind") or "other", "engine": meta.get("engine") or "pdflatex", "builtin": True,
                        "version_id": None, "cover_url": None, "_order": meta.get("order", 99)})
        out.sort(key=lambda t: (t.pop("_order"), t["name"]))
        return out

    def templates(self, lib: Library) -> list[dict[str, Any]]:
        own = []
        for p in self.db.q("SELECT * FROM projects WHERE user_id=? AND kind='template' ORDER BY title", (lib.uid,)):
            v = self.db.one("SELECT * FROM versions WHERE id=?", (p["main_version_id"] or 0,))
            info = jload(v["info"], {}) if v else {}
            own.append({"id": f"p{p['id']}", "name": p["title"], "description": p["summary"] or "", "kind": "template",
                        "engine": (info or {}).get("engine") or "pdflatex", "builtin": False,
                        "version_id": v["id"] if v else None, "cover_url": lib.cover_url(v)})
        return self.builtin() + own

    def template_files(self, lib: Library, tid: str, title: str, author: str) -> dict[str, bytes]:
        tid = str(tid or "")
        if tid.startswith("p") and tid[1:].isdigit():
            p = lib.project(int(tid[1:]))
            v = lib.version(p["main_version_id"]) if p["main_version_id"] else None
            if not v:
                raise NotFound("That template has no files.")
            out = {}
            for f in lib.visible_files(v):
                if f.get("path", "").startswith("../") or f.get("state") == "missing":
                    continue
                data = self.core.blobs.get(f.get("sha"))
                if data is not None:
                    out[f["path"]] = data
            return out
        d = TEMPLATES / tid
        if not tid or "/" in tid or tid.startswith(".") or not (d / "template.json").is_file():
            raise NotFound("No such template.")
        out = {}
        for p in sorted(d.rglob("*")):
            if p.is_file() and p.name != "template.json":
                data = p.read_bytes()
                if p.suffix in (".tex", ".bib", ".cls", ".sty", ".txt", ".md"):
                    data = data.decode("utf-8").replace("{{title}}", _tex_safe(title)).replace(
                        "{{author}}", _tex_safe(author)).encode("utf-8")
                out[p.relative_to(d).as_posix()] = data
        return out

    # ------------------------------------------------------------------ new projects

    def default_folder(self, lib: Library, c: dict[str, Any], title: str) -> str:
        if c["user_id"] != lib.uid:
            return f"texloft-guest/{slug(title)}"
        roots = jload(c["roots"], []) or ["~"]
        return f"{roots[0].rstrip('/')}/Texloft/{slug(title)}"

    async def make(self, lib: Library, c: dict[str, Any], title: str, folder: str | None, files: dict[str, bytes],
                   actor: Actor, action: str) -> dict[str, Any]:
        title = (title or "").strip()[:200] or "Untitled"
        guest = c["user_id"] != lib.uid
        if guest and not jload(c["tex"], {}).get("sandbox"):
            raise Conflict("This computer can't keep other people's projects (it has no sandbox).")
        folder = (folder or "").strip().rstrip("/") or self.default_folder(lib, c, title)
        if not guest:
            roots = jload(c["roots"], []) or ["~"]
            if not folder.startswith(("~", "/")) or not any(inside(r.rstrip("/") or "/", folder) for r in roots):
                raise Invalid("Pick a folder inside one of the computer's folders.")
        root = find_root(files)
        payload = []
        for path, data in sorted(files.items()):
            if is_text({"path": path}):
                try:
                    payload.append({"path": path, "text": data.decode("utf-8")})
                    continue
                except UnicodeDecodeError:
                    pass
            payload.append({"path": path, "b64": base64.b64encode(data).decode()})
        if guest:
            self.core.ingest.guests.add((c["id"], lib.uid))
        res = await self.core.press(c["id"], "make_project", {"abs_dir": folder, "user": lib.uid if guest else None,
                                                              "files": payload}, timeout=120)
        abs_dir = str(res.data.get("abs_dir") or folder).rstrip("/")
        with self.db.tx():
            vid = self._version_from(lib.uid, c["id"], abs_dir, root, files)
            pid = self.db.x("INSERT INTO projects(user_id, title, title_by, kind, kind_by, created_at, updated_at, main_version_id) "
                            "VALUES(?,?,?,?,?,?,?,?)", (lib.uid, title, "you", "other", "rule", time.time(), time.time(),
                                                        vid)).lastrowid
            self.db.x("UPDATE versions SET project_id=? WHERE id=?", (pid, vid))
            self.db.x("INSERT INTO rules(user_id, kind, a, value, created_at) VALUES(?,?,?,?,?)",
                      (lib.uid, "title", f"{c['id']}:{abs_dir}/{root}", title, time.time()))
            self.core.activity.log(lib.uid, actor, action, title, pid, {"path": f"{abs_dir}/{root}", "files": len(files)})
        self.core.updater.request(lib.uid, delay=0.2)
        return lib.project(pid)

    def _version_from(self, uid: int, cid: int, abs_dir: str, root: str, files: dict[str, bytes]) -> int:
        """The new version right away, from the files we sent (the next scan refines it)."""
        by_abs = {f"{abs_dir}/{p}": d for p, d in files.items()}
        dirs: dict[str, set[str]] = {}
        for p in by_abs:
            d, n = posixpath.split(p)
            dirs.setdefault(d, set()).add(n)
            while d.startswith(abs_dir + "/"):
                d2, n2 = posixpath.split(d)
                dirs.setdefault(d2, set()).add(n2)
                d = d2
        clo = parse.closure(f"{abs_dir}/{root}", read=lambda a: decode(by_abs[a])[0] if a in by_abs else None,
                            exists=lambda a: a in by_abs or a in dirs, listdir=lambda a: sorted(dirs.get(a, ())))
        now = time.time()
        entries = []
        seen = set()
        for f in clo.get("files") or []:
            data = by_abs.get(f.get("abs") or "")
            entry = {"path": f["path"], "abs": f.get("abs"), "kind": f.get("kind") or "other", "state": f.get("state") or "used",
                     "used_by": f.get("used_by") or [], "mtime": now}
            if data is not None:
                entry.update(size=len(data), sha=sha256(data))
                if is_text(entry):
                    self.core.blobs.put(data, "source")
            entries.append(entry)
            seen.add(f["path"])
        for p, data in files.items():
            if p not in seen:
                e = {"path": p, "abs": f"{abs_dir}/{p}", "kind": "other", "state": "unused", "used_by": [], "mtime": now,
                     "size": len(data), "sha": sha256(data)}
                entries.append(e)
        if root not in seen:
            entries.insert(0, {"path": root, "abs": f"{abs_dir}/{root}", "kind": "root", "state": "used", "used_by": [],
                               "mtime": now, "size": len(files[root]), "sha": sha256(files[root])})
            self.core.blobs.put(files[root], "source")
        vid = self.db.x("INSERT INTO versions(user_id, computer_id, path, dir, root, closure_sha, mtime, files, created_at, "
                        "updated_at) VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(computer_id, path) DO UPDATE SET "
                        "files=excluded.files, removed=0, mtime=excluded.mtime",
                        (uid, cid, f"{abs_dir}/{root}", abs_dir, root, "", now, jdump(entries), now, now)).lastrowid
        vid = self.db.val("SELECT id FROM versions WHERE computer_id=? AND path=?", (cid, f"{abs_dir}/{root}")) or vid
        self.core.ingest.set_refs(vid)
        return vid

    async def import_upload(self, lib: Library, c: dict[str, Any], name: str, data: bytes, title: str | None,
                            folder: str | None, actor: Actor) -> dict[str, Any]:
        low = (name or "").lower()
        if low.endswith(".zip") or data[:4] == b"PK\x03\x04":
            files = safe_unzip(data)
        elif low.endswith((".tex", ".ltx")):
            files = {posixpath.basename(name.replace("\\", "/")) or "main.tex": data}
        else:
            raise Invalid("Send a .zip or a .tex file.")
        root = find_root(files)
        if not title:
            info = parse.info({p: decode(d)[0] for p, d in files.items() if is_text({"path": p})}, root)
            title = parse.detex(info.get("title") or "") or stem(name) or "Imported document"
        return await self.make(lib, c, title, folder, files, actor, "project.import")


def _inside_name(path: str) -> str:
    """A zip member name for a file path: files outside the folder keep their path without the leading `../`."""
    while path.startswith("../"):
        path = path[3:]
    return path


def _rewrite_all(text: str, old: str, new: str) -> str:
    old_noext = old.rsplit(".", 1)[0]

    def swap(m: re.Match) -> str:
        arg = m.group(2).strip()
        bare = arg.rsplit(".", 1)[0] if arg.lower().endswith(FIG_EXTS) else arg
        if old == arg or old.endswith("/" + arg) or old_noext == bare or old_noext.endswith("/" + bare):
            rep = new if arg.lower().endswith(FIG_EXTS) else new.rsplit(".", 1)[0]
            return m.group(1) + rep + m.group(3)
        return m.group(0)

    return GRAPHICS.sub(swap, text)


def _tex_safe(s: str) -> str:
    return re.sub(r"([#$%&_{}])", r"\\\1", (s or "").strip()).replace("~", r"\textasciitilde{}")[:200]

