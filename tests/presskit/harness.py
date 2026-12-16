"""Fake server transports, a tiny stdlib HTTP server, fake TeX/git binaries, and sample LaTeX trees."""

import base64
import gzip
import hashlib
import http.server
import json
import os
import stat
import struct
import threading
import time
import urllib.parse
import zlib


def write_png(path, width=32, height=24, rgb=(154, 220, 240)):
    """Write a valid small RGB PNG without external image libraries."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))

    def chunk(tag, data):
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(data)
    return path


def write_tiny_pdf(path, pages=1):
    """Write a minimal syntactically valid PDF with `pages` blank pages."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    objs = []
    kids = " ".join("%d 0 R" % (3 + i) for i in range(pages))
    objs.append("1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objs.append("2 0 obj\n<< /Type /Pages /Kids [%s] /Count %d >>\nendobj\n" % (kids, pages))
    for i in range(pages):
        objs.append("%d 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>\nendobj\n" % (3 + i))
    out = bytearray(b"%PDF-1.4\n")
    offs = [0]
    for obj in objs:
        offs.append(len(out))
        out.extend(obj.encode("ascii"))
    xref = len(out)
    out.extend(("xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)).encode("ascii"))
    for off in offs[1:]:
        out.extend(("%010d 00000 n \n" % off).encode("ascii"))
    out.extend(("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)).encode("ascii"))
    with open(path, "wb") as f:
        f.write(out)
    return path


class FakeServer:
    """In-memory stand-in for the Texloft server's /api/v1/press/* endpoints."""

    def __init__(self, *, token="txk_test", roots=None, config_extra=None):
        self.token = token
        self.lock = threading.Lock()
        self.config = {
            "roots": list(roots) if roots is not None else ["~"],
            "ignore": [],
            "enabled": True,
            "auto_scan_hours": 0,
            "watch": True,
            "auto_clean": "off",
            "pdf_beside": True,
            "lent": False,
            "trash_days": 30,
            "version": 1,
        }
        if config_extra:
            self.config.update(config_extra)
        self.calls = []
        self.hellos = []
        self.scans = {}
        self.scan_seq = 0
        self.versions = {}       # path -> PressVersion
        self.leftovers = []
        self.blobs = {}          # sha -> bytes
        self.pdfs = {}           # sha -> bytes
        self.thumbs = {}         # (sha, kind) -> (bytes, ctype)
        self.changed_events = []
        self.cleaned = []
        self.build_logs = {}     # bid -> [str]
        self.build_finishes = {} # bid -> dict
        self.build_events = {}   # bid -> threading.Event
        self.pending_cmds = []
        self.cmd_results = {}    # cmd_id -> dict
        self.cmd_events = {}     # cmd_id -> threading.Event

    def enqueue(self, cmd_id, typ, args):
        ev = threading.Event()
        with self.lock:
            self.cmd_events[cmd_id] = ev
            self.pending_cmds.append({"id": cmd_id, "type": typ, "args": args})
        return ev

    def wait_build(self, build_id, timeout=30):
        with self.lock:
            ev = self.build_events.setdefault(str(build_id), threading.Event())
        return ev.wait(timeout)

    def transport(self, method, url, body, headers, timeout):
        parsed = urllib.parse.urlsplit(url)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        auth = headers.get("Authorization") or headers.get("authorization") or ""
        if self.token and auth != "Bearer " + self.token:
            return 401, {}, json.dumps({"detail": "Bad token"}).encode()
        raw = body or b""
        if (headers.get("Content-Encoding") or headers.get("content-encoding") or "").lower() == "gzip":
            raw = gzip.decompress(raw)
        if not path.startswith("/api/v1"):
            return 404, {}, b'{"detail":"Not found"}'
        rel = path[len("/api/v1"):]
        with self.lock:
            self.calls.append((method, rel, qs))

        if method == "POST" and rel == "/press/hello":
            data = json.loads(raw.decode("utf-8")) if raw else {}
            with self.lock:
                self.hellos.append(data)
                cfg = dict(self.config)
            return 200, {}, json.dumps({"computer_id": 1, "name": "test-box", "config": cfg, "me": 1}).encode()

        if method == "GET" and rel == "/press/poll":
            v = int((qs.get("v") or ["0"])[0])
            with self.lock:
                cmds = list(self.pending_cmds)
                self.pending_cmds.clear()
                cfg = dict(self.config) if self.config["version"] > v else None
            if not cmds and not cfg:
                time.sleep(0.02)
            return 200, {}, json.dumps({"commands": cmds, "config": cfg}).encode()

        if method == "POST" and rel.startswith("/press/commands/") and rel.endswith("/result"):
            cid = rel.split("/")[3]
            ctype = (headers.get("Content-Type") or headers.get("content-type") or "").split(";")[0].strip().lower()
            if ctype == "application/octet-stream":
                hdr = headers.get("X-Texloft-Data") or headers.get("x-texloft-data") or ""
                meta = json.loads(base64.b64decode(hdr).decode("utf-8")) if hdr else {}
                res = {"ok": True, "data": meta, "body": raw}
            else:
                res = json.loads(raw.decode("utf-8")) if raw else {}
            with self.lock:
                self.cmd_results[cid] = res
                ev = self.cmd_events.get(cid)
            if ev:
                ev.set()
            return 200, {}, b'{"ok":true}'

        if method == "POST" and rel == "/press/scans":
            data = json.loads(raw.decode("utf-8")) if raw else {}
            with self.lock:
                self.scan_seq += 1
                sid = self.scan_seq
                self.scans[sid] = {"trigger": data.get("trigger"), "batches": [], "status": "running"}
                known = [{"path": p, "sha": v.get("closure_sha")} for p, v in self.versions.items()]
            return 200, {}, json.dumps({"scan_id": sid, "known": known}).encode()

        if method == "POST" and rel.startswith("/press/scans/") and rel.endswith("/batch"):
            sid = int(rel.split("/")[3])
            data = json.loads(raw.decode("utf-8"))
            need = self._ingest_versions(data.get("versions") or [])
            with self.lock:
                self.scans[sid]["batches"].append(data)
                if data.get("leftovers_replace"):
                    self.leftovers = list(data.get("leftovers") or [])
                else:
                    self.leftovers.extend(data.get("leftovers") or [])
                for p in data.get("removed") or []:
                    self.versions.pop(p, None)
            return 200, {}, json.dumps(need).encode()

        if method == "POST" and rel.startswith("/press/scans/") and rel.endswith("/finish"):
            sid = int(rel.split("/")[3])
            data = json.loads(raw.decode("utf-8"))
            with self.lock:
                self.scans[sid]["status"] = data.get("status")
                self.scans[sid]["finish"] = data
            return 200, {}, b'{"ok":true}'

        if method == "POST" and rel == "/press/changed":
            data = json.loads(raw.decode("utf-8"))
            need = self._ingest_versions(data.get("versions") or [])
            with self.lock:
                self.changed_events.append(data)
            return 200, {}, json.dumps(need).encode()

        if method == "POST" and rel == "/press/cleaned":
            with self.lock:
                self.cleaned += json.loads(raw.decode("utf-8")).get("entries") or []
            return 200, {}, b'{"ok": true}'

        if method == "PUT" and rel.startswith("/press/blobs/"):
            sha = rel.rsplit("/", 1)[1]
            if hashlib.sha256(raw).hexdigest() != sha:
                return 422, {}, b'{"detail":"Hash mismatch"}'
            with self.lock:
                self.blobs[sha] = raw
            return 200, {}, b'{"ok":true}'

        if method == "PUT" and rel.startswith("/press/pdfs/"):
            sha = rel.rsplit("/", 1)[1]
            if hashlib.sha256(raw).hexdigest() != sha:
                return 422, {}, b'{"detail":"Hash mismatch"}'
            with self.lock:
                self.pdfs[sha] = raw
            return 200, {}, b'{"ok":true}'

        if method == "PUT" and rel.startswith("/press/thumbs/"):
            sha = rel.rsplit("/", 1)[1]
            kind = (qs.get("kind") or ["figure"])[0]
            ctype = headers.get("Content-Type") or headers.get("content-type") or "image/png"
            with self.lock:
                self.thumbs[(sha, kind)] = (raw, ctype)
            return 200, {}, b'{"ok":true}'

        if method == "POST" and rel.startswith("/press/builds/") and rel.endswith("/log"):
            bid = rel.split("/")[3]
            data = json.loads(raw.decode("utf-8"))
            with self.lock:
                self.build_logs.setdefault(bid, []).append(data.get("text") or "")
            return 200, {}, b'{"ok":true}'

        if method == "POST" and rel.startswith("/press/builds/") and rel.endswith("/finish"):
            bid = rel.split("/")[3]
            data = json.loads(raw.decode("utf-8"))
            need_pdfs = []
            pdf = data.get("pdf")
            with self.lock:
                if pdf and pdf.get("sha") and pdf["sha"] not in self.pdfs:
                    need_pdfs.append(pdf["sha"])
                self.build_finishes[bid] = data
                ev = self.build_events.setdefault(bid, threading.Event())
            ev.set()
            return 200, {}, json.dumps({"ok": True, "need_pdfs": need_pdfs}).encode()

        return 404, {}, json.dumps({"detail": "Unknown route: " + rel}).encode()

    def _ingest_versions(self, versions):
        need_blobs, need_pdfs, need_thumbs = set(), set(), set()
        with self.lock:
            for v in versions:
                self.versions[v["path"]] = v
                for f in v.get("files") or []:
                    sha = f.get("sha")
                    if not sha or f.get("state") == "missing":
                        continue
                    if f.get("kind") in ("root", "tex", "bib", "class", "style", "bst", "listing", "data"):
                        if sha not in self.blobs:
                            need_blobs.add(sha)
                    elif f.get("kind") == "figure":
                        if (sha, "figure") not in self.thumbs:
                            need_thumbs.add(sha)
                pdf = v.get("pdf")
                if pdf and pdf.get("sha"):
                    psha = pdf["sha"]
                    if psha not in self.pdfs:
                        need_pdfs.add(psha)
                    elif (psha, "cover") not in self.thumbs:
                        need_thumbs.add(psha)
        return {"need_blobs": sorted(need_blobs), "need_pdfs": sorted(need_pdfs), "need_thumbs": sorted(need_thumbs)}


class MiniHttpServer:
    """Real localhost HTTP server backed by a FakeServer, to exercise Press's urllib http_transport."""

    def __init__(self, fake):
        self.fake = fake

        class Handler(http.server.BaseHTTPRequestHandler):
            def _handle(self_h):
                length = int(self_h.headers.get("Content-Length") or 0)
                body = self_h.rfile.read(length) if length > 0 else b""
                url = "http://127.0.0.1:%d%s" % (self_h.server.server_port, self_h.path)
                status, _hdrs, out = fake.transport(self_h.command, url, body, dict(self_h.headers), 30)
                self_h.send_response(status)
                self_h.send_header("Content-Type", "application/json")
                self_h.send_header("Content-Length", str(len(out)))
                self_h.end_headers()
                self_h.wfile.write(out)

            do_GET = _handle
            do_POST = _handle
            do_PUT = _handle

            def log_message(self_h, fmt, *args):
                pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.httpd.server_port
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_exc):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(5)


def make_fake_bin(bindir, scripts):
    """Write executable shell/python scripts in `bindir` and return its path."""
    os.makedirs(bindir, exist_ok=True)
    for name, body in scripts.items():
        p = os.path.join(bindir, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write(body)
        os.chmod(p, stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP)
    return bindir


def make_sample_tree(root_dir):
    """Create a realistic made-up tree of 10 distinct LaTeX projects (plus drafts, copies, figures, leftovers)."""
    old_t = time.time() - 7200

    def w(rel, text, mtime=None):
        p = os.path.join(root_dir, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        if mtime is not None:
            os.utime(p, (mtime, mtime))
        return p

    # 1. Multi-file paper with bibliography, figures, unused figure, and leftovers
    w("Papers/harbor/main.tex",
      "\\documentclass[conference]{IEEEtran}\n\\usepackage{graphicx,amsmath}\n"
      "\\graphicspath{{figures/}}\n\\title{Harbor Tide Prediction}\n"
      "\\author{\\IEEEauthorblockN{Alice Lin}\\and\\IEEEauthorblockN{Bob Patel}}\n"
      "\\begin{document}\n\\maketitle\n\\begin{abstract}Short wave forecast.\\end{abstract}\n"
      "\\input{sections/intro}\n\\includegraphics{tide_plot}\n"
      "\\bibliographystyle{plain}\n\\bibliography{refs}\n\\end{document}\n")
    w("Papers/harbor/sections/intro.tex", "\\section{Introduction}\nWe model tides \\cite{lin2025}.\n")
    w("Papers/harbor/refs.bib", "@article{lin2025, title={Tides}, author={Lin}, year={2025}, journal={Ocean}}\n")
    write_png(os.path.join(root_dir, "Papers/harbor/figures/tide_plot.png"))
    write_png(os.path.join(root_dir, "Papers/harbor/figures/unused_chart.png"))
    w("Papers/harbor/main.aux", "\\relax\n", old_t)
    w("Papers/harbor/main.log", "This is pdfTeX\n", old_t)
    w("Papers/harbor/main.bbl", "\\begin{thebibliography}{1}\\end{thebibliography}\n", old_t)

    # 2. Exact copy of paper 1 in Archive
    for rel in ("main.tex", "sections/intro.tex", "refs.bib"):
        with open(os.path.join(root_dir, "Papers/harbor", rel), encoding="utf-8") as f:
            w("Archive/harbor-copy/" + rel, f.read())
    write_png(os.path.join(root_dir, "Archive/harbor-copy/figures/tide_plot.png"))

    # 3. Beamer slides with local theme
    w("Talks/seminar/slides.tex",
      "\\documentclass{beamer}\n\\usetheme{coast}\n\\title{Seminar Talk}\n\\author{Alice Lin}\n"
      "\\begin{document}\n\\section{Overview}\n\\begin{frame}{Key Idea}\nSimple slide.\n\\end{frame}\n\\end{document}\n")
    w("Talks/seminar/beamerthemecoast.sty", "\\ProvidesPackage{beamerthemecoast}\n")
    write_tiny_pdf(os.path.join(root_dir, "Talks/seminar/slides.pdf"), pages=2)

    # 4. Thesis (book with chapters via \include)
    w("Thesis/dissertation/thesis.tex",
      "\\documentclass{book}\n\\usepackage{biblatex}\n\\addbibresource{thesis.bib}\n"
      "\\title{Acoustic Sensing Thesis}\n\\begin{document}\n\\include{chapters/ch1}\n\\include{chapters/ch2}\n\\end{document}\n")
    w("Thesis/dissertation/chapters/ch1.tex", "\\chapter{Background}\nFoundations.\n")
    w("Thesis/dissertation/chapters/ch2.tex", "\\chapter{Results}\nFindings.\n")
    w("Thesis/dissertation/thesis.bib", "@book{smith2024, title={Sound}, author={Smith}, year={2024}}\n")

    # 5. Resume / CV with fontawesome5 icons
    w("Personal/cv/cv.tex",
      "% !TEX program = xelatex\n\\documentclass{moderncv}\n\\usepackage{fontawesome5}\n"
      "\\title{Curriculum Vitae}\n\\begin{document}\n\\faGithub\\ \\faIcon[regular]{envelope}\n\\end{document}\n")

    # 6. Research proposal with a missing figure that exists elsewhere in the tree
    w("Grants/proposal2026/proposal.tex",
      "\\documentclass{article}\n\\usepackage{graphicx}\n\\title{NSF Research Proposal}\n"
      "\\begin{document}\n\\section{Goals}\n\\includegraphics{shared_diagram.png}\n\\end{document}\n")
    write_png(os.path.join(root_dir, "Assets/shared_diagram.png"))

    # 7. Standalone figure
    w("Figures/schematic/schematic.tex",
      "\\documentclass{standalone}\n\\usepackage{tikz}\n\\begin{document}\n"
      "\\begin{tikzpicture}\\draw (0,0) -- (1,1);\\end{tikzpicture}\n\\end{document}\n")

    # 8. Cheatsheet (multicol + tiny margins)
    w("Notes/linux-sheet/sheet.tex",
      "\\documentclass{article}\n\\usepackage[margin=0.4cm]{geometry}\n\\usepackage{multicol}\n"
      "\\title{Shell Cheatsheet}\n\\begin{document}\n\\begin{multicols}{3}\nCommands.\n\\end{multicols}\n\\end{document}\n")

    # 9. Formal letter
    w("Personal/letter/cover.tex",
      "\\documentclass{letter}\n\\begin{document}\n\\begin{letter}{Committee}\n"
      "\\opening{Dear Committee,}Please consider this application.\\closing{Sincerely,}\n\\end{letter}\n\\end{document}\n")

    # 10. Lecture notes with subfiles and magic root fragment
    w("Teaching/calc101/notes.tex",
      "\\documentclass{article}\n\\usepackage{subfiles}\n\\title{Calculus Lecture Notes}\n"
      "\\begin{document}\n\\subfile{lec1}\n\\end{document}\n")
    w("Teaching/calc101/lec1.tex",
      "% !TEX root = notes.tex\n\\documentclass[notes.tex]{subfiles}\n\\begin{document}\n"
      "\\section{Limits}\nDefinition of a limit.\n\\end{document}\n")

    # 11 (10th distinct project). Conference poster
    w("Posters/ocean2026/poster.tex",
      "\\documentclass{tikzposter}\n\\title{Coastal Sensor Array}\n\\author{Alice Lin}\n"
      "\\begin{document}\n\\maketitle\n\\block{Summary}{Low-power coastal buoy.}\n\\end{document}\n")

    # Noise directories that must be skipped by Walk
    w("Papers/harbor/node_modules/pkg/fake.tex", "\\documentclass{article}\\begin{document}Skip\\end{document}\n")
    w("Papers/harbor/.venv/lib/fake.tex", "\\documentclass{article}\\begin{document}Skip\\end{document}\n")
    return root_dir
