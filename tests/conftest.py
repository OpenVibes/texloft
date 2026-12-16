"""Test fixtures: isolated FastAPI TestClient, account helpers, and an in-memory FakePress."""

from __future__ import annotations

import base64
import hashlib
import io
import posixpath
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from texloft_server.app import create_app
from texloft_server.blobs import sha256
from texloft_server.config import Settings
from texloft_server.core import Core
from texloft_server.tex import parse

SAMPLE_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n"
    b"3 0 obj<</Type/Page/MediaBox[0 0 612 792]/Parent 2 0 R>>endobj\n"
    b"xref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n0000000054 00000 n \n0000000109 00000 n \n"
    b"trailer<</Size 4/Root 1 0 R>>\nstartxref\n178\n%%EOF\n"
)


def make_png(color: tuple[int, int, int] = (40, 120, 180)) -> bytes:
    im = Image.new("RGB", (64, 48), color)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def make_webp(color: tuple[int, int, int] = (246, 243, 236)) -> bytes:
    im = Image.new("RGB", (120, 160), color)
    buf = io.BytesIO()
    im.save(buf, "WEBP")
    return buf.getvalue()


class FakePress:
    """In-memory press that registers with the server, uploads scans, and answers hub commands."""

    def __init__(self, client: TestClient, core: Core, cid: int, token: str,
                 *, sandbox: bool = True, fail_build: bool = False):
        self.client = client
        self.core = core
        self.cid = cid
        self.token = token
        self.headers = {"Authorization": f"Bearer {token}"}
        self.fs: dict[str, bytes] = {}
        self.mtimes: dict[str, float] = {}
        self.trash: dict[str, list[tuple[str, bytes]]] = {}
        self.commits: list[dict[str, Any]] = []
        self.git_files: dict[tuple[str, str], str] = {}
        self.commands: list[dict[str, Any]] = []
        self.fail_build = fail_build
        self.build_delay = 0.0
        self.late_pdf = False        # the PDF arrives after the result
        self.sandbox = sandbox
        self._stop = threading.Event()
        self._trash_seq = 0
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def hello(self) -> dict[str, Any]:
        r = self.client.post("/api/v1/press/hello", headers=self.headers, json={
            "press_version": "0.1.0-test",
            "os": "linux",
            "hostname_label": "test-host",
            "tex": {
                "engines": ["pdflatex", "xelatex", "lualatex"],
                "latexmk": True,
                "biber": True,
                "synctex": True,
                "latexdiff": True,
                "distribution": "TeX Live 2025",
                "sandbox": self.sandbox,
            },
            "home_free": 100 << 30,
        })
        assert r.status_code == 200, r.text
        return r.json()

    def put_file(self, abs_path: str, content: str | bytes, mtime: float | None = None) -> str:
        data = content.encode("utf-8") if isinstance(content, str) else content
        self.fs[abs_path] = data
        self.mtimes[abs_path] = mtime if mtime is not None else time.time()
        return sha256(data)

    def scan(self, roots: list[str], *, leftovers: list[dict[str, Any]] | None = None,
             removed: list[str] | None = None, git: dict[str, dict[str, Any]] | None = None,
             pdfs: dict[str, bytes] | None = None, user: int | None = None) -> dict[str, Any]:
        """Build PressVersion payloads from `self.fs` and push a full scan through the press HTTP endpoints."""
        r = self.client.post("/api/v1/press/scans", headers=self.headers, json={"trigger": "button"})
        assert r.status_code == 200, r.text
        sid = r.json()["scan_id"]

        versions = []
        by_sha: dict[str, bytes] = {}
        pdf_by_sha: dict[str, bytes] = {}
        for abs_root in roots:
            dir_ = posixpath.dirname(abs_root)
            root = posixpath.basename(abs_root)
            prefix = dir_.rstrip("/") + "/"
            files = []
            # Walk closure using parse.closure over self.fs
            dirs: dict[str, set[str]] = {}
            for p in self.fs:
                d, n = posixpath.split(p)
                dirs.setdefault(d, set()).add(n)
                while "/" in d and d not in ("~", "/"):
                    d2, n2 = posixpath.split(d)
                    dirs.setdefault(d2, set()).add(n2)
                    d = d2
            clo = parse.closure(
                abs_root,
                read=lambda a: self.fs[a].decode("utf-8", "replace") if a in self.fs else None,
                exists=lambda a: a in self.fs or a in dirs,
                listdir=lambda a: sorted(dirs.get(a, ())),
            )
            seen = set()
            for f in clo.get("files") or []:
                ab = f.get("abs")
                data = self.fs.get(ab) if ab else None
                entry: dict[str, Any] = {
                    "path": f["path"],
                    "abs": ab,
                    "kind": f.get("kind") or "other",
                    "state": f.get("state") or "used",
                    "used_by": f.get("used_by") or [],
                }
                if data is not None:
                    h = sha256(data)
                    by_sha[h] = data
                    entry.update(size=len(data), mtime=self.mtimes.get(ab, time.time()), sha=h)
                files.append(entry)
                seen.add(f["path"])
            if root not in seen and abs_root in self.fs:
                data = self.fs[abs_root]
                h = sha256(data)
                by_sha[h] = data
                files.insert(0, {"path": root, "abs": abs_root, "kind": "root", "state": "used",
                                 "size": len(data), "mtime": self.mtimes.get(abs_root, time.time()), "sha": h, "used_by": []})
            # Also include unused PNG/JPG/PDF figures inside dir_
            for ab, data in sorted(self.fs.items()):
                if ab.startswith(prefix):
                    rel = ab[len(prefix):]
                    if rel not in seen and rel != root and rel.lower().endswith((".png", ".jpg", ".jpeg", ".svg")):
                        h = sha256(data)
                        by_sha[h] = data
                        files.append({"path": rel, "abs": ab, "kind": "figure", "state": "unused",
                                      "size": len(data), "mtime": self.mtimes.get(ab, time.time()), "sha": h, "used_by": []})
            h_all = hashlib.sha256()
            for f in sorted(files, key=lambda x: x["path"]):
                h_all.update(f"{f['path']}:{f.get('sha') or ''}\n".encode())
            pdf_meta = None
            if pdfs and abs_root in pdfs:
                pdata = pdfs[abs_root]
                psha = sha256(pdata)
                pdf_by_sha[psha] = pdata
                pdf_meta = {"path": f"{dir_}/{root.rsplit('.', 1)[0]}.pdf", "size": len(pdata),
                            "mtime": self.mtimes.get(abs_root, time.time()) + 1, "sha": psha, "pages": 2}
            pv: dict[str, Any] = {
                "path": abs_root,
                "dir": dir_,
                "root": root,
                "mtime": max((f.get("mtime") or 0) for f in files) if files else time.time(),
                "closure_sha": h_all.hexdigest(),
                "files": files,
                "pdf": pdf_meta,
                "git": (git or {}).get(abs_root),
                "texroot_by": "class",
            }
            if user is not None:
                pv["user"] = user
            versions.append(pv)

        batch_body = {
            "versions": versions,
            "removed": removed or [],
            "leftovers": leftovers or [],
            "leftovers_replace": True,
            "counts": {"folders": len(versions), "tex_files": len(versions), "versions": len(versions),
                       "files": sum(len(v["files"]) for v in versions)},
        }
        rb = self.client.post(f"/api/v1/press/scans/{sid}/batch", headers=self.headers, json=batch_body)
        assert rb.status_code == 200, rb.text
        need = rb.json()
        for sha in need.get("need_blobs") or []:
            if sha in by_sha:
                ru = self.client.put(f"/api/v1/press/blobs/{sha}", headers=self.headers, content=by_sha[sha])
                assert ru.status_code == 200, ru.text
        for sha in need.get("need_pdfs") or []:
            if sha in pdf_by_sha:
                ru = self.client.put(f"/api/v1/press/pdfs/{sha}", headers=self.headers, content=pdf_by_sha[sha])
                assert ru.status_code == 200, ru.text
                rc = self.client.put(f"/api/v1/press/thumbs/{sha}?kind=cover", headers={**self.headers, "Content-Type": "image/webp"},
                                     content=make_webp())
                assert rc.status_code == 200, rc.text
        for sha in need.get("need_thumbs") or []:
            if sha in by_sha:
                rt = self.client.put(f"/api/v1/press/thumbs/{sha}?kind=figure", headers={**self.headers, "Content-Type": "image/webp"},
                                     content=make_webp())
                assert rt.status_code == 200, rt.text
        rf = self.client.post(f"/api/v1/press/scans/{sid}/finish", headers=self.headers, json={"status": "done"})
        assert rf.status_code == 200, rf.text
        assert self.core.updater.wait(15)
        return need

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2)

    def _loop(self) -> None:
        while not self._stop.is_set():
            cmds = self.core.hub.take(self.cid)
            for cmd in cmds:
                self.commands.append(cmd)
                self._handle(cmd)
            self._stop.wait(0.005)

    def _handle(self, cmd: dict[str, Any]) -> None:
        cid = self.cid
        cmd_id = cmd["id"]
        typ = cmd["type"]
        a = cmd.get("args") or {}
        try:
            if typ == "read":
                ab = a["abs"]
                if ab not in self.fs:
                    self.core.hub.resolve(cid, cmd_id, False, error="File not found.", code="not_found")
                    return
                data = self.fs[ab]
                self.core.hub.resolve(cid, cmd_id, True,
                                      data={"sha": sha256(data), "size": len(data), "mtime": self.mtimes.get(ab, time.time())},
                                      body=data)
            elif typ == "write":
                ab = a["abs"]
                data = base64.b64decode(a["b64"]) if a.get("b64") is not None else str(a.get("text") or "").encode()
                exists = ab in self.fs
                if exists:
                    cur = self.fs[ab]
                    cur_sha = sha256(cur)
                    base = a.get("base_sha")
                    if (base is None and a.get("create")) or (base is not None and base != cur_sha):
                        self.core.hub.resolve(cid, cmd_id, False,
                                              data={"sha": cur_sha, "text": cur.decode("utf-8", "replace")},
                                              error="Changed on disk.", code="changed")
                        return
                elif not a.get("create"):
                    self.core.hub.resolve(cid, cmd_id, False, error="Not found.", code="not_found")
                    return
                self.fs[ab] = data
                mt = time.time()
                self.mtimes[ab] = mt
                self.core.hub.resolve(cid, cmd_id, True, data={"sha": sha256(data), "size": len(data), "mtime": mt})
            elif typ == "move":
                ab, to = a["abs"], a["to"]
                if ab not in self.fs:
                    self.core.hub.resolve(cid, cmd_id, False, error="Not found.", code="not_found")
                    return
                self.fs[to] = self.fs.pop(ab)
                self.mtimes[to] = self.mtimes.pop(ab, time.time())
                self.core.hub.resolve(cid, cmd_id, True, data={"ok": True})
            elif typ == "trash_file":
                ab = a["abs"]
                if ab not in self.fs:
                    self.core.hub.resolve(cid, cmd_id, False, error="Not found.", code="not_found")
                    return
                self._trash_seq += 1
                tid = f"t{self._trash_seq}"
                self.trash[tid] = [(ab, self.fs.pop(ab))]
                self.core.hub.resolve(cid, cmd_id, True, data={"trash_id": tid})
            elif typ == "folders":
                ab = a.get("abs") or "~"
                self.core.hub.resolve(cid, cmd_id, True, data={
                    "path": ab, "parent": None if ab == "~" else posixpath.dirname(ab),
                    "folders": [{"name": "Papers", "path": f"{ab.rstrip('/')}/Papers"}],
                })
            elif typ == "make_project":
                abs_dir = a["abs_dir"]
                if a.get("user") and not abs_dir.startswith(("~", "/")):
                    abs_dir = f"~/.local/share/texloft-press/guests/{a['user']}/{abs_dir}"
                for f in a.get("files") or []:
                    data = base64.b64decode(f["b64"]) if "b64" in f else str(f.get("text") or "").encode()
                    self.put_file(f"{abs_dir.rstrip('/')}/{f['path']}", data)
                self.core.hub.resolve(cid, cmd_id, True, data={"abs_dir": abs_dir})
            elif typ in ("build", "latexdiff"):
                bid = a["build_id"]
                self.core.hub.resolve(cid, cmd_id, True, data={"queued": True, "sandboxed": self.sandbox})
                threading.Thread(target=self._run_build, args=(bid, typ, a), daemon=True).start()
            elif typ == "cancel":
                self.core.hub.resolve(cid, cmd_id, True, data={"ok": True})
            elif typ == "synctex_edit":
                self.core.hub.resolve(cid, cmd_id, True, data={"path": a["abs_root"], "line": 12, "column": 1})
            elif typ == "synctex_view":
                self.core.hub.resolve(cid, cmd_id, True, data={"page": 1, "x": 72.0, "y": 144.0, "w": 200.0, "h": 14.0})
            elif typ == "clean":
                paths = list(a.get("paths") or [])
                self._trash_seq += 1
                tid = f"t{self._trash_seq}"
                moved = []
                total_b = 0
                for p in paths:
                    data = self.fs.pop(p, b"auxdata")
                    moved.append((p, data))
                    total_b += len(data)
                self.trash[tid] = moved
                self.core.hub.resolve(cid, cmd_id, True, data={
                    "entries": [{"id": tid, "at": time.time(), "files": len(moved), "bytes": total_b,
                                 "paths": [p for p, _ in moved]}],
                    "skipped": [],
                })
            elif typ == "trash_restore":
                tid = str(a["id"])
                items = self.trash.pop(tid, [])
                for p, data in items:
                    self.fs[p] = data
                self.core.hub.resolve(cid, cmd_id, True, data={"restored": len(items), "skipped": []})
            elif typ == "trash_purge":
                self.trash.pop(str(a["id"]), None)
                self.core.hub.resolve(cid, cmd_id, True, data={"ok": True})
            elif typ == "thumb":
                self.core.hub.resolve(cid, cmd_id, True, data={"mime": "image/webp"}, body=make_webp())
            elif typ == "pdf_check":
                self.core.hub.resolve(cid, cmd_id, True, data={
                    "fonts": [{"name": "CMR10", "type": "Type 1", "embedded": True}],
                    "page_size": "612 x 792 pts (letter)",
                    "pages": 2,
                    "info": {"Title": "Test Paper", "Author": "A. Researcher"},
                })
            elif typ == "git_log":
                self.core.hub.resolve(cid, cmd_id, True, data={"commits": self.commits})
            elif typ == "git_show":
                txt = self.git_files.get((a["sha"], a["path"]), "\\documentclass{article}\\begin{document}Old\\end{document}")
                self.core.hub.resolve(cid, cmd_id, True, data={"text": txt})
            elif typ == "scan":
                self.core.hub.resolve(cid, cmd_id, True, data={"started": True})
            else:
                self.core.hub.resolve(cid, cmd_id, False, error=f"Unknown {typ}", code="unknown")
        except Exception as e:  # noqa: BLE001
            self.core.hub.resolve(cid, cmd_id, False, error=str(e), code="error")

    def _run_build(self, bid: int, typ: str, a: dict[str, Any]) -> None:
        if self.build_delay:
            time.sleep(self.build_delay)
        self.core.builds.log(self.cid, bid, f"This is pdfTeX ({a.get('engine', 'pdflatex')})\n")
        if self.fail_build:
            log = (
                "This is pdfTeX, Version 3.141592653\n"
                "(./main.tex\n"
                "! Undefined control sequence.\n"
                "l.5 \\tetxbf\n"
                "           {oops}\n"
                "!  ==> Fatal error occurred, no output PDF file produced!\n"
            )
            self.core.builds.finish(self.cid, bid, {
                "status": "failed", "seconds": 0.4, "engine": a.get("engine") or "pdflatex",
                "sandboxed": self.sandbox, "pdf": None, "log": log, "inputs": [], "leftovers_removed": 0,
            })
            return
        pdf_bytes = SAMPLE_PDF + f"% build {bid} {typ}\n".encode()
        psha = sha256(pdf_bytes)
        log = "Output written on main.pdf (2 pages, 12345 bytes).\n"
        if not self.late_pdf:
            self.core.builds.pdf_coming(self.cid, bid, psha)
            self.core.ingest.put_pdf(self.cid, psha, pdf_bytes)
            self.core.ingest.put_thumb(self.cid, psha, "cover", make_webp(), "image/webp")
        need = self.core.builds.finish(self.cid, bid, {
            "status": "ok", "seconds": 0.8, "engine": a.get("engine") or "pdflatex",
            "sandboxed": self.sandbox, "pdf": {"sha": psha, "size": len(pdf_bytes), "pages": 2},
            "log": log, "inputs": [], "leftovers_removed": 0,
        })
        if psha in (need.get("need_pdfs") or []):
            self.core.ingest.put_pdf(self.cid, psha, pdf_bytes)
            self.core.ingest.put_thumb(self.cid, psha, "cover", make_webp(), "image/webp")


@pytest.fixture
def env(tmp_path: Path):
    settings = Settings(data=tmp_path / "data", ai=True, demo_ai="fake", run_background=False)
    app = create_app(settings)
    presses: list[FakePress] = []
    with TestClient(app) as client:
        def make_user(email: str, password: str = "valid-password-1", name: str = "",
                      invite: str | None = None) -> tuple[str, dict[str, Any]]:
            r = client.post("/api/v1/auth/register", json={
                "email": email, "password": password, "name": name, "invite": invite,
            })
            assert r.status_code == 200, r.text
            d = r.json()
            client.cookies.clear()
            return d["token"], d["user"]

        def invite_user(admin_token: str, email: str, role: str = "member",
                        password: str = "valid-password-1", name: str = "") -> tuple[str, dict[str, Any]]:
            r = client.post("/api/v1/admin/invites", headers={"Authorization": f"Bearer {admin_token}"},
                            json={"email": email, "role": role})
            assert r.status_code == 200, r.text
            return make_user(email, password, name, invite=r.json()["token"])

        def add_press(user_token: str, name: str = "Studio desk", roots: list[str] | None = None,
                      sandbox: bool = True) -> FakePress:
            r = client.post("/api/v1/computers", headers={"Authorization": f"Bearer {user_token}"},
                            json={"name": name, "os": "linux", "roots": roots or ["~"]})
            assert r.status_code == 200, r.text
            d = r.json()
            fp = FakePress(client, app.state.core, d["computer"]["id"], d["token"], sandbox=sandbox)
            fp.hello()
            presses.append(fp)
            return fp

        yield {
            "app": app,
            "core": app.state.core,
            "client": client,
            "make_user": make_user,
            "invite_user": invite_user,
            "add_press": add_press,
        }
        for fp in presses:
            fp.stop()
