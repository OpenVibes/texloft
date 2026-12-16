#!/usr/bin/env python3
"""texloft-press: the part of Texloft that runs on your computer. One file, standard library only, Python 3.9+.

    texloft-press login <server> --key txk_...   save the server address and this computer's key
    texloft-press run                            the daemon: wait for the server's commands, scan, watch, build
    texloft-press scan                           scan now and exit
    texloft-press status                         what is saved, whether the server answers, what TeX is here
    texloft-press install-service                run the daemon at login (systemd user unit or launchd agent, no sudo)
    texloft-press uninstall-service

The press calls out to the server; nothing connects in. It only reads and writes inside the folders you gave
Texloft (and its own private folder), builds in its own cache folder so no .aux or .log lands beside your
sources, and moves cleaned files to its own trash for 30 days instead of deleting them.
"""

import argparse
import base64
import fnmatch
import gzip
import hashlib
import json
import os
import platform
import plistlib
import queue
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

# bundle: imports
try:
    from . import leftovers, logparse, parse
except ImportError:
    import leftovers
    import logparse
    import parse
# bundle: end

VERSION = "0.0.0-dev"

SKIP_DIRS = {"node_modules", ".git", ".venv", "venv", "env", "__pycache__", "site-packages", ".gradle", ".cache", ".cargo",
             ".rustup", ".npm", ".local", ".config", ".ssh", ".gnupg", ".Trash", "Library", "snap", "texmf", "texmf-dist",
             "build", "target", ".next", "DerivedData", "Pods"}
SKIP_PATTERNS = (".texlive*", "_minted*")
FIGURE_DIRS = ("figures", "figs", "img", "images", "assets", "plots")
IMAGE_EXTS = {".pdf", ".png", ".jpg", ".jpeg", ".eps", ".ps", ".svg", ".gif", ".tif", ".tiff", ".bmp", ".webp"}
INDEX_EXTS = IMAGE_EXTS | {".tex", ".ltx", ".bib", ".sty", ".cls", ".bst", ".csv", ".dat", ".txt", ".otf", ".ttf",
                           ".py", ".m", ".r", ".tikz", ".pgf"}
TEXT_KINDS = ("root", "tex", "bib", "class", "style", "bst")
MAX_TEXT = 4 << 20
MAX_READ = 150 << 20
BATCH_BYTES = 8 << 20
BATCH_VERSIONS = 150
WATCH_EVERY = 15
LOOK_EVERY = 600
FRESH_SECONDS = 600
BUILD_TIMEOUT = 300
LOG_EVERY = 0.25
LOG_KEEP = 4 << 20
UNIT = "texloft-press.service"
LAUNCHD_LABEL = "com.openvibes.texloft.press"


def log(msg):
    print("[%s] %s" % (time.strftime("%H:%M:%S"), msg), flush=True)


# ---------------------------------------------------------------------------- places

def press_home():
    return os.path.realpath(os.environ.get("TEXLOFT_PRESS_HOME") or os.path.expanduser("~"))


def config_file(home=None):
    return os.environ.get("TEXLOFT_PRESS_CONFIG") or os.path.join(home or press_home(), ".config", "texloft", "press.json")


def default_state_dir(home=None):
    return os.environ.get("TEXLOFT_PRESS_STATE") or os.path.join(home or press_home(), ".local", "share", "texloft-press")


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, data, mode=None):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=os.path.dirname(path) or ".")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"))
    if mode:
        os.chmod(tmp, mode)
    os.replace(tmp, path)


def sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def normalized_sha(data):
    """Hash of a text source with line endings unified and trailing spaces dropped (copies compare equal)."""
    text = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return sha_bytes(b"\n".join(ln.rstrip(b" \t") for ln in text.split(b"\n")))


def decode(data):
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def atomic_write(path, data, mode=None):
    d = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(prefix="." + os.path.basename(path) + ".", suffix=".texloft-tmp", dir=d)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode if mode is not None else 0o644)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


class PressError(Exception):
    def __init__(self, code, message, data=None):
        Exception.__init__(self, message)
        self.code, self.message, self.data = code, message, data


# ---------------------------------------------------------------------------- HTTP

class ApiError(Exception):
    def __init__(self, status, detail, code=None):
        Exception.__init__(self, "%s: %s" % (status, detail))
        self.status, self.detail, self.code = status, detail, code


def http_transport(method, url, body, headers, timeout):
    """(status, headers, body bytes). Any `transport` with this shape can stand in (tests, the demo)."""
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read()


class Api(object):
    def __init__(self, server, token, transport=None):
        self.server = server.rstrip("/")
        self.token = token
        self.transport = transport or http_transport

    def call(self, method, path, body=None, raw=None, ctype=None, timeout=60, gz=False):
        headers = {"Authorization": "Bearer " + self.token, "User-Agent": "texloft-press/" + VERSION}
        data = None
        if raw is not None:
            data = raw
            headers["Content-Type"] = ctype or "application/octet-stream"
        elif body is not None:
            data = json.dumps(body, separators=(",", ":")).encode("utf-8")
            headers["Content-Type"] = "application/json"
            if gz and len(data) > 256 << 10:
                data = gzip.compress(data, 5)
                headers["Content-Encoding"] = "gzip"
        status, _h, out = self.transport(method, self.server + "/api/v1" + path, data, headers, timeout)
        try:
            parsed = json.loads(out.decode("utf-8")) if out else {}
        except ValueError:
            parsed = {"detail": out[:200].decode("utf-8", "replace")}
        if status >= 400:
            d = parsed if isinstance(parsed, dict) else {}
            raise ApiError(status, d.get("detail", "error"), d.get("code"))
        return parsed

    def get(self, path, timeout=60):
        return self.call("GET", path, timeout=timeout)

    def post(self, path, body, timeout=120, gz=False, tries=4):
        last = None
        for attempt in range(tries):
            try:
                return self.call("POST", path, body, timeout=timeout, gz=gz)
            except ApiError as e:
                if e.status < 500:
                    raise
                last = e
            except (urllib.error.URLError, OSError) as e:
                last = e
            if attempt + 1 < tries:
                time.sleep(min(8, 1.5 * (attempt + 1)))
        raise last

    def put(self, path, data, ctype="application/octet-stream", timeout=300):
        return self.call("PUT", path, raw=data, ctype=ctype, timeout=timeout)

    def answer(self, cmd_id, ok, data=None, error=None, code=None, body=None):
        path = "/press/commands/%s/result" % cmd_id
        if body is not None:
            meta = base64.b64encode(json.dumps(data or {}).encode("utf-8")).decode("ascii")
            headers = {"Authorization": "Bearer " + self.token, "User-Agent": "texloft-press/" + VERSION,
                       "Content-Type": "application/octet-stream", "X-Texloft-Data": meta}
            status, _h, out = self.transport("POST", self.server + "/api/v1" + path, body, headers, 300)
            if status >= 400:
                raise ApiError(status, out[:200].decode("utf-8", "replace"))
            return
        msg = {"ok": ok}
        if data is not None:
            msg["data"] = data
        if error:
            msg["error"] = error
        if code:
            msg["code"] = code
        self.post(path, msg, timeout=60)


# ---------------------------------------------------------------------------- tools on this computer

class Tools(object):
    EXTRA = ("/Library/TeX/texbin", "/usr/local/bin", "/opt/homebrew/bin", "/usr/texbin")

    def __init__(self, path=None):
        self.path = path if path is not None else os.environ.get("PATH", "")
        self._found = {}
        self._sandbox = None
        self._tex = None
        self._kpse = {}
        self._kpse_lock = threading.Lock()

    def which(self, name):
        if name not in self._found:
            p = shutil.which(name, path=self.path)
            if not p:
                for d in self.EXTRA:
                    c = os.path.join(d, name)
                    if os.path.isfile(c) and os.access(c, os.X_OK):
                        p = c
                        break
            self._found[name] = p
        return self._found[name]

    def env(self):
        extra = [d for d in self.EXTRA if os.path.isdir(d)]
        return {"PATH": os.pathsep.join([self.path] + extra)}

    def run(self, cmd, timeout=60, cwd=None, env=None, data=None):
        e = dict(os.environ)
        e.update(self.env())
        if env:
            e.update(env)
        try:
            r = subprocess.run(cmd, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, cwd=cwd,
                               env=e)
            return r.returncode, r.stdout, r.stderr
        except (OSError, subprocess.SubprocessError) as ex:
            return 127, b"", str(ex).encode()

    def sandbox(self):
        """bwrap works here (Linux with unprivileged user namespaces)."""
        if self._sandbox is None:
            b = self.which("bwrap") if sys.platform.startswith("linux") else None
            self._sandbox = bool(b) and self.run([b, "--ro-bind", "/", "/", "true"], timeout=10)[0] == 0
        return self._sandbox

    def tex(self):
        if self._tex is None:
            engines = [e for e in ("pdflatex", "xelatex", "lualatex") if self.which(e)]
            dist = None
            if engines:
                _rc, out, _err = self.run([self.which(engines[0]), "--version"], timeout=20)
                m = re.search(r"\((TeX Live \d{4}|MiKTeX[^)]*)", decode(out))
                dist = m.group(1) if m else None
            self._tex = {"engines": engines, "latexmk": bool(self.which("latexmk")), "biber": bool(self.which("biber")),
                         "synctex": bool(self.which("synctex")), "latexdiff": bool(self.which("latexdiff")),
                         "distribution": dist}
        out = dict(self._tex)
        out["sandbox"] = self.sandbox()
        return out

    def kpse_exists(self, names):
        """Return {name: bool} for TeX Live shipped files using one cached kpsewhich call per batch."""
        safe = []
        seen = set()
        for n in names:
            if not n or n in seen or n.startswith("-") or ".." in n or "\n" in n or "\r" in n or "\x00" in n:
                continue
            seen.add(n)
            safe.append(n)
        if not safe:
            return {}
        with self._kpse_lock:
            todo = [n for n in safe if n not in self._kpse]
        exe = self.which("kpsewhich") if todo else None
        if todo and exe:
            cwd = tempfile.gettempdir()
            for i in range(0, len(todo), 200):
                chunk = todo[i:i + 200]
                _rc, out, _err = self.run([exe, "--"] + chunk, timeout=30, cwd=cwd)
                lines = [ln.strip() for ln in decode(out).splitlines() if ln.strip()]
                bases = {os.path.basename(ln) for ln in lines}
                with self._kpse_lock:
                    for n in chunk:
                        found = (n in bases) or any(ln.endswith("/" + n) for ln in lines)
                        self._kpse[n] = found
        elif todo:
            with self._kpse_lock:
                for n in todo:
                    self._kpse[n] = False
        with self._kpse_lock:
            return {n: self._kpse.get(n, False) for n in safe}


# ---------------------------------------------------------------------------- paths the press may touch

class Guard(object):
    """Every path is resolved and must be inside a root, or inside the guest folder of the command's user."""

    def __init__(self, home, state_dir):
        self.home = home
        self.state_dir = os.path.realpath(state_dir)
        self.guests = os.path.join(self.state_dir, "guests")
        self.roots = []
        self.me = None

    def set_roots(self, roots):
        out = []
        for r in roots or ["~"]:
            p = os.path.realpath(self.expand(r))
            if p not in out:
                out.append(p)
        self.roots = out

    def expand(self, p):
        p = str(p or "")
        if p == "~" or p.startswith("~/"):
            return self.home + p[1:]
        return p

    def tilde(self, p):
        if p is None:
            return None
        if p == self.home:
            return "~"
        if p.startswith(self.home + "/"):
            return "~" + p[len(self.home):]
        return p

    def guest_dir(self, user):
        return os.path.join(self.guests, str(int(user)))

    def is_guest(self, user):
        return user is not None and str(user) != str(self.me)

    def guest_of(self, real):
        """The account whose guest folder holds `real`, or None."""
        if real.startswith(self.guests + "/"):
            head = real[len(self.guests) + 1:].split("/", 1)[0]
            if head.isdigit():
                return int(head)
        return None

    def areas(self, user=None):
        return [self.guest_dir(user)] if self.is_guest(user) else list(self.roots)

    def check(self, path, user=None, areas=None):
        p = self.expand(path)
        if p and not os.path.isabs(p) and self.is_guest(user):
            p = os.path.join(self.guest_dir(user), p)
        if not p or not os.path.isabs(p):
            raise PressError("bad_path", "Paths must be absolute.")
        real = os.path.realpath(p)
        if areas is None:
            areas = self.areas(user)
            # The server names guest files by their place: they stay inside that one guest folder.
            if user is None and self.guest_of(real) is not None:
                areas = [self.guest_dir(self.guest_of(real))]
        state = self.state_dir.rstrip("/") + "/"
        for area in areas:
            if real == area or real.startswith(area.rstrip("/") + "/"):
                if real.startswith(state) and not (area + "/").startswith(self.guests + "/"):
                    break
                rel = os.path.relpath(real, area)
                if rel != "." and any(part.startswith(".") for part in rel.split(os.sep)):
                    raise PressError("hidden", "Texloft doesn't touch hidden files or .git folders.")
                return real
        raise PressError("outside", "That path is outside the folders this computer shares.")

    def inside_any(self, real, user=None):
        try:
            self.check(real, user)
            return True
        except PressError:
            return False

    def fs(self, user=None, only=None):
        """read, exists and listdir for parse.closure that see only this user's folders. `only` = (folder, files)
        narrows it to that folder and those files: someone else can edit the document."""
        areas = [only[0]] if only else self.areas(user)
        extra = set(only[1]) if only else ()

        def ok(p):
            try:
                if extra and os.path.realpath(p) in extra:
                    self.check(p, user)
                else:
                    self.check(p, user, areas)
                return True
            except PressError:
                return False
        return {"read": lambda p: _read_text(p) if ok(p) else None,
                "exists": lambda p: ok(p) and os.path.exists(p),
                "listdir": lambda d: _listdir(d) if ok(d) else []}


# ---------------------------------------------------------------------------- small file facts

def image_size(path, ext):
    try:
        with open(path, "rb") as f:
            head = f.read(65536)
    except OSError:
        return {}
    try:
        if ext == ".png" and head[:8] == b"\x89PNG\r\n\x1a\n":
            return {"width": int.from_bytes(head[16:20], "big"), "height": int.from_bytes(head[20:24], "big")}
        if ext == ".gif" and head[:4] == b"GIF8":
            return {"width": int.from_bytes(head[6:8], "little"), "height": int.from_bytes(head[8:10], "little")}
        if ext in (".jpg", ".jpeg") and head[:2] == b"\xff\xd8":
            i = 2
            while i + 9 < len(head):
                if head[i] != 0xFF:
                    i += 1
                    continue
                marker = head[i + 1]
                seglen = int.from_bytes(head[i + 2:i + 4], "big")
                if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                    return {"height": int.from_bytes(head[i + 5:i + 7], "big"),
                            "width": int.from_bytes(head[i + 7:i + 9], "big")}
                i += 2 + seglen
        if ext == ".svg":
            t = head.decode("utf-8", "replace")
            m = re.search(r"<svg[^>]*>", t, re.S)
            if m:
                w = re.search(r'\bwidth="([\d.]+)', m.group(0))
                h = re.search(r'\bheight="([\d.]+)', m.group(0))
                vb = re.search(r'viewBox="[\d.\s-]+?([\d.]+)\s+([\d.]+)"', m.group(0))
                if w and h:
                    return {"width": int(float(w.group(1))), "height": int(float(h.group(1)))}
                if vb:
                    return {"width": int(float(vb.group(1))), "height": int(float(vb.group(2)))}
    except (ValueError, IndexError):
        pass
    return {}


def find_git(start, stop_at):
    """(repo dir, git dir) for the nearest repository above `start`, not above `stop_at`."""
    d = start
    while True:
        g = os.path.join(d, ".git")
        if os.path.isdir(g):
            return d, g
        if os.path.isfile(g):
            try:
                with open(g) as f:
                    m = re.match(r"gitdir:\s*(.+)", f.read().strip())
                if m:
                    gd = m.group(1)
                    return d, gd if os.path.isabs(gd) else os.path.normpath(os.path.join(d, gd))
            except OSError:
                pass
        if d in stop_at or os.path.dirname(d) == d:
            return None, None
        d = os.path.dirname(d)


def git_head(git_dir):
    try:
        with open(os.path.join(git_dir, "HEAD")) as f:
            head = f.read().strip()
    except OSError:
        return None, None
    if not head.startswith("ref:"):
        return None, head[:40]
    ref = head[4:].strip()
    branch = ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else ref
    common = git_dir
    cd = os.path.join(git_dir, "commondir")
    if os.path.isfile(cd):
        with open(cd) as f:
            common = os.path.normpath(os.path.join(git_dir, f.read().strip()))
    for base in (git_dir, common):
        try:
            with open(os.path.join(base, ref)) as f:
                return branch, f.read().strip()[:40]
        except OSError:
            pass
    try:
        with open(os.path.join(common, "packed-refs")) as f:
            for line in f:
                parts = line.split()
                if len(parts) == 2 and parts[1] == ref:
                    return branch, parts[0][:40]
    except OSError:
        pass
    return branch, None


# ---------------------------------------------------------------------------- walking the roots

class Walk(object):
    """One pass over the roots: .tex files with their stats, a name index, and folder listings where .tex files live."""

    def __init__(self):
        self.tex = []          # (abs, size, mtime)
        self.index = {}        # name -> [abs] (capped)
        self.listings = {}     # dir -> [names] for folders that hold .tex files
        self.folders = 0

    def run(self, roots, ignore=(), skip_inside=(), home=None):
        pats = [os.path.join(home or press_home(), p[2:]) if p.startswith("~/") else p
                for p in (x.strip().rstrip("/") for x in ignore) if p]
        for root in roots:
            if not os.path.isdir(root):
                continue
            stack = [root]
            while stack:
                d = stack.pop()
                self.folders += 1
                try:
                    it = os.scandir(d)
                except OSError:
                    continue
                names = []
                has_tex = False
                with it:
                    for e in it:
                        name = e.name
                        if name[0] == ".":
                            continue
                        names.append(name)
                        try:
                            if e.is_symlink():
                                continue
                            if e.is_dir():
                                if name in SKIP_DIRS or name.startswith("_minted") or name.startswith(".texlive"):
                                    continue
                                if pats and _ignored(name, e.path, root, pats):
                                    continue
                                if e.path in skip_inside:
                                    continue
                                stack.append(e.path)
                                continue
                        except OSError:
                            continue
                        dot = name.rfind(".")
                        if dot <= 0:
                            continue
                        ext = name[dot:].lower()
                        if ext not in INDEX_EXTS:
                            continue
                        if pats and _ignored(name, e.path, root, pats):
                            continue
                        lst = self.index.get(name)
                        if lst is None:
                            self.index[name] = [e.path]
                        elif len(lst) < 8:
                            lst.append(e.path)
                        if ext in (".tex", ".ltx"):
                            try:
                                st = e.stat(follow_symlinks=False)
                            except OSError:
                                continue
                            if stat.S_ISREG(st.st_mode):
                                self.tex.append((e.path, st.st_size, st.st_mtime))
                                has_tex = True
                if has_tex:
                    self.listings[d] = names
        return self


def _ignored(name, path, root, pats):
    """A pattern is a name (`old-*`), a path below the scanned folder (`Work/old`), or a whole path (`~/Work/old`)."""
    rel = os.path.relpath(path, root)
    return any(fnmatch.fnmatch(path, p) if p[0] == "/" else fnmatch.fnmatch(name, p) or fnmatch.fnmatch(rel, p)
               for p in pats)


# ---------------------------------------------------------------------------- thumbnails

class Thumbs(object):
    def __init__(self, tools):
        self.tools = tools

    def _image_tool(self, src, out, px):
        t = self.tools
        if t.which("magick"):
            cmd = [t.which("magick"), src + "[0]", "-thumbnail", "%dx%d>" % (px, px), out]
        elif t.which("convert"):
            cmd = [t.which("convert"), src + "[0]", "-thumbnail", "%dx%d>" % (px, px), out]
        elif t.which("ffmpeg"):
            cmd = [t.which("ffmpeg"), "-v", "error", "-y", "-i", src, "-vf",
                   "scale='min(%d,iw)':'min(%d,ih)':force_original_aspect_ratio=decrease" % (px, px), "-frames:v", "1", out]
        elif t.which("sips"):
            cmd = [t.which("sips"), "-Z", str(px), src, "--out", out]
        else:
            return False
        rc, _o, _e = t.run(cmd, timeout=60)
        return rc == 0 and os.path.isfile(out) and os.path.getsize(out) > 0

    def _pdf_page(self, src, out_base, width, fmt="png", quality=None):
        t = self.tools
        exe = t.which("pdftoppm") or t.which("pdftocairo")
        if not exe:
            return None
        cmd = [exe, "-" + fmt, "-f", "1", "-l", "1", "-singlefile", "-scale-to-x", str(width), "-scale-to-y", "-1"]
        if fmt == "jpeg" and quality and exe.endswith("pdftoppm"):
            cmd += ["-jpegopt", "quality=%d" % quality]
        rc, _o, _e = t.run(cmd + [src, out_base], timeout=120)
        out = out_base + (".png" if fmt == "png" else ".jpg")
        return out if rc == 0 and os.path.isfile(out) else None

    def figure(self, src):
        """(bytes, mime) of a figure no larger than 480 px, or None."""
        ext = os.path.splitext(src)[1].lower()
        size = os.path.getsize(src)
        mimes = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".svg": "image/svg+xml",
                 ".gif": "image/gif", ".webp": "image/webp"}
        if ext in mimes and size <= 200 << 10:
            with open(src, "rb") as f:
                return f.read(), mimes[ext]
        tmp = tempfile.mkdtemp(prefix="texloft-thumb-")
        try:
            src_pdf = src
            if ext in (".eps", ".ps"):
                src_pdf = os.path.join(tmp, "eps.pdf")
                t = self.tools
                if t.which("gs"):
                    t.run([t.which("gs"), "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-sDEVICE=pdfwrite", "-dEPSCrop",
                           "-sOutputFile=" + src_pdf, src], timeout=120)
                elif t.which("epstopdf"):
                    t.run([t.which("epstopdf"), "--outfile=" + src_pdf, src], timeout=120)
                if not os.path.isfile(src_pdf):
                    return None
            if ext in (".pdf", ".eps", ".ps"):
                out = self._pdf_page(src_pdf, os.path.join(tmp, "page"), 480)
                if out:
                    with open(out, "rb") as f:
                        return f.read(), "image/png"
                return None
            out = os.path.join(tmp, "thumb.png")
            if self._image_tool(src, out, 480):
                with open(out, "rb") as f:
                    return f.read(), "image/png"
            return None
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def cover(self, pdf):
        """Page 1 about 900 px wide, PNG or JPEG under 300 KB."""
        tmp = tempfile.mkdtemp(prefix="texloft-cover-")
        try:
            out = self._pdf_page(pdf, os.path.join(tmp, "c"), 900)
            if out and os.path.getsize(out) <= 300 << 10:
                with open(out, "rb") as f:
                    return f.read(), "image/png"
            for width, q in ((900, 82), (900, 65), (700, 60)):
                out = self._pdf_page(pdf, os.path.join(tmp, "c%d%d" % (width, q)), width, "jpeg", q)
                if out and os.path.getsize(out) <= 300 << 10:
                    with open(out, "rb") as f:
                        return f.read(), "image/jpeg"
            return None
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------- the press

class Press(object):
    """The daemon. `Press(server, token, home=…, state_dir=…).start()` runs it in threads; `stop()` ends it."""

    def __init__(self, server, token, *, home=None, state_dir=None, transport=None, tools=None):
        self.home = os.path.realpath(home or press_home())
        self.state_dir = os.path.realpath(state_dir or default_state_dir(self.home))
        os.makedirs(self.state_dir, exist_ok=True)
        self.api = Api(server, token, transport)
        self.tools = tools or Tools()
        self.thumbs = Thumbs(self.tools)
        self.guard = Guard(self.home, self.state_dir)
        self.guard.set_roots(["~"])
        self.config = {"roots": ["~"], "ignore": [], "enabled": True, "auto_scan_hours": 6, "watch": True,
                       "auto_clean": "off", "pdf_beside": True, "lent": False, "trash_days": 30, "version": 0}
        self.computer = None
        self.stop_event = threading.Event()
        self.seen, self.seen_lock = {}, threading.Lock()      # command id -> the answer that couldn't be sent
        self.state_lock = threading.RLock()
        self.scan_lock = threading.Lock()
        self.own = {}
        self.last_look = time.time()
        self.build_timeout = BUILD_TIMEOUT
        self.watch_every = WATCH_EVERY
        self.poll_wait = 25
        self.quick = ThreadPoolExecutor(4, thread_name_prefix="texloft-cmd")
        self.lane = BuildLane(self)
        self.threads = []
        self.state = load_json(self.state_path, {})
        for k in ("files", "tex", "versions", "pdfs"):
            self.state.setdefault(k, {})

    # ------------------------------------------------------------------ state

    @property
    def state_path(self):
        return os.path.join(self.state_dir, "state.json")

    def save_state(self):
        with self.state_lock:
            save_json(self.state_path, self.state)

    # ------------------------------------------------------------------ lifecycle

    def start(self):
        self.stop_event.clear()
        if getattr(self.quick, "_shutdown", False):
            self.quick = ThreadPoolExecutor(4, thread_name_prefix="texloft-cmd")
        for target, name in ((self._loop, "texloft-poll"), (self._ticker, "texloft-tick")):
            t = threading.Thread(target=target, name=name, daemon=True)
            t.start()
            self.threads.append(t)
        self.lane.start()
        return self

    def stop(self, timeout=5):
        self.stop_event.set()
        self.lane.stop()
        self.quick.shutdown(wait=False)
        for t in self.threads:
            t.join(timeout)
        self.threads = []

    def run_forever(self):
        self.start()
        try:
            while not self.stop_event.wait(1):
                pass
        finally:
            self.stop()

    def hello(self):
        try:
            free = shutil.disk_usage(self.home).free
        except OSError:
            free = None
        os_name = "mac" if sys.platform == "darwin" else ("linux" if sys.platform.startswith("linux") else "other")
        got = self.api.post("/press/hello", {"press_version": VERSION, "os": os_name, "hostname_label": platform.node(),
                                             "tex": self.tools.tex(), "home_free": free}, timeout=30)
        self.computer = {"id": got.get("computer_id"), "name": got.get("name")}
        self.guard.me = got.get("me")
        if got.get("config"):
            self.apply_config(got["config"])
        return got

    def apply_config(self, cfg):
        self.config.update({k: v for k, v in cfg.items() if v is not None})
        self.guard.set_roots(self.config.get("roots") or ["~"])

    def _loop(self):
        backoff = 1
        hello_done = False
        while not self.stop_event.is_set():
            try:
                if not hello_done:
                    self.hello()
                    hello_done = True
                    log("texloft-press %s connected to %s as '%s'" % (VERSION, self.api.server, self.computer.get("name")))
                got = self.api.get("/press/poll?wait=%d&v=%s" % (self.poll_wait, self.config.get("version", 0)),
                                   timeout=self.poll_wait + 20)
                backoff = 1
                if got.get("config"):
                    self.apply_config(got["config"])
                for cmd in got.get("commands") or []:
                    self.dispatch(cmd)
            except ApiError as e:
                wait = 30 if e.status in (401, 403) else backoff
                log("server said %s; retrying in %ds" % (e, wait))
                if e.status in (401, 403):
                    hello_done = False
                self.stop_event.wait(wait)
                backoff = min(30, backoff * 2)
            except Exception as e:  # noqa: BLE001 - the daemon never ends on a network or server error
                log("can't reach the server (%s); retrying in %ds" % (e, backoff))
                hello_done = False
                self.stop_event.wait(backoff)
                backoff = min(30, backoff * 2)

    def _ticker(self):
        last_purge = 0
        while not self.stop_event.wait(self.watch_every):
            if not self.computer:
                continue
            try:
                now = time.time()
                if self.config.get("enabled", True):
                    hours = float(self.config.get("auto_scan_hours") or 0)
                    last = self.state.get("last_scan")
                    if last is None or (hours > 0 and now - last >= hours * 3600):
                        self.scan_in_background("first" if last is None else "schedule")
                    elif self.config.get("watch", True):
                        self.watch_once()
                        if now - self.last_look >= LOOK_EVERY:
                            self.last_look = now
                            self.look_for_new()
                    if self.config.get("auto_clean") == "daily" and now - self.state.get("last_daily_clean", 0) >= 86400:
                        self.state["last_daily_clean"] = now
                        self.tell_cleaned(self.clean({"scope": "all", "reason": "daily"}))
                if now - last_purge > 3600:
                    last_purge = now
                    self.trash_purge_expired()
            except Exception as e:  # noqa: BLE001
                log("background work failed: %s" % e)

    # ------------------------------------------------------------------ commands

    QUICK = ("read", "write", "move", "copy", "trash_file", "folders", "make_project", "unzip", "cancel",
             "synctex_edit", "synctex_view", "clean", "trash_list", "trash_restore", "trash_purge", "thumb", "icons",
             "git_log", "git_show", "pdf_check", "scan")

    def dispatch(self, cmd):
        # After a reconnect the server sends again what it got no answer to: run nothing twice, only repeat the answer.
        with self.seen_lock:
            again = cmd["id"] in self.seen
            answer = self.seen.get(cmd["id"])
            if not again:
                self.seen[cmd["id"]] = None
                while len(self.seen) > 300:
                    self.seen.pop(next(iter(self.seen)))
        if again:
            if answer:
                self.quick.submit(self._reply, *answer)
            return
        typ = cmd.get("type")
        if typ in ("build", "latexdiff"):
            self.quick.submit(self._answer_build, cmd)
        elif typ in self.QUICK:
            self.quick.submit(self._run_command, cmd)
        else:
            self.quick.submit(self._reply, cmd["id"], False, None, "Unknown command: %s" % typ, "unknown")

    def _reply(self, cmd_id, ok, data=None, error=None, code=None, body=None):
        try:
            self.api.answer(cmd_id, ok, data, error, code, body)
        except Exception as e:  # noqa: BLE001
            log("couldn't answer %s: %s" % (cmd_id, e))
            with self.seen_lock:
                self.seen[cmd_id] = (cmd_id, ok, data, error, code, body)

    def _run_command(self, cmd):
        try:
            out = self.handle(cmd.get("type"), cmd.get("args") or {})
            if isinstance(out, tuple):
                self._reply(cmd["id"], True, out[1], body=out[0])
            else:
                self._reply(cmd["id"], True, out)
        except PressError as e:
            self._reply(cmd["id"], False, e.data, e.message, e.code)
        except Exception as e:  # noqa: BLE001 - a crash in one command answers and never ends the daemon
            log("command %s failed: %s" % (cmd.get("type"), e))
            self._reply(cmd["id"], False, None, "The computer couldn't do that: %s" % e, "error")

    def _answer_build(self, cmd):
        try:
            job = self.lane.make_job(cmd["type"], cmd.get("args") or {})
            self.lane.submit(job)
            self._reply(cmd["id"], True, {"queued": True, "sandboxed": job.sandboxed})
        except PressError as e:
            self._reply(cmd["id"], False, e.data, e.message, e.code)
        except Exception as e:  # noqa: BLE001
            self._reply(cmd["id"], False, None, "The build couldn't start: %s" % e, "error")

    def handle(self, typ, a):
        return getattr(self, "cmd_" + typ)(a)

    def note_own_write(self, path):
        try:
            st = os.stat(path)
            self.own[path] = (st.st_size, st.st_mtime)
        except OSError:
            pass

    def cmd_scan(self, a):
        started = self.scan_in_background(a.get("trigger") or "button")
        return {"started": started}

    def cmd_read(self, a):
        p = self.guard.check(a.get("abs"), a.get("user"))
        if not os.path.isfile(p):
            raise PressError("not_found", "That file isn't there.")
        st = os.stat(p)
        if st.st_size > MAX_READ:
            raise PressError("too_big", "That file is larger than 150 MB.")
        with open(p, "rb") as f:
            data = f.read()
        return data, {"sha": sha_bytes(data), "size": len(data), "mtime": st.st_mtime}

    def cmd_write(self, a):
        p = self.guard.check(a.get("abs"), a.get("user"))
        if "b64" in a and a["b64"] is not None:
            data = base64.b64decode(a["b64"])
        else:
            data = str(a.get("text") or "").encode("utf-8")
        exists = os.path.exists(p)
        if exists and not os.path.isfile(p):
            raise PressError("not_a_file", "That path is a folder.")
        if not exists and not a.get("create"):
            raise PressError("not_found", "That file isn't there any more.")
        mode = None
        if exists:
            with open(p, "rb") as f:
                cur = f.read()
            cur_sha = sha_bytes(cur)
            base = a.get("base_sha")
            if (base is None and a.get("create")) or (base is not None and base != cur_sha):
                extra = {"sha": cur_sha}
                if len(cur) <= MAX_TEXT:
                    extra["text"] = decode(cur)
                raise PressError("changed", "The file changed on disk since you opened it.", extra)
            mode = stat.S_IMODE(os.stat(p).st_mode)
        else:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            self.guard.check(os.path.dirname(p), a.get("user"))
        atomic_write(p, data, mode)
        self.note_own_write(p)
        st = os.stat(p)
        return {"sha": sha_bytes(data), "size": st.st_size, "mtime": st.st_mtime}

    def cmd_move(self, a):
        src = self.guard.check(a.get("abs"), a.get("user"))
        dst = self.guard.check(a.get("to"), a.get("user"))
        if self.guard.guest_of(src) != self.guard.guest_of(dst):
            raise PressError("outside", "Files can't move between different accounts.")
        if not os.path.exists(src):
            raise PressError("not_found", "That file isn't there.")
        if os.path.lexists(dst):
            raise PressError("exists", "Something is already at the new place.")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        self.guard.check(os.path.dirname(dst), a.get("user"))
        shutil.move(src, dst)
        self.note_own_write(dst)
        st = os.stat(dst)
        return {"abs": self.guard.tilde(dst), "size": st.st_size, "mtime": st.st_mtime}

    def cmd_copy(self, a):
        src = self.guard.check(a.get("abs"), a.get("user"))
        dst = self.guard.check(a.get("to"), a.get("user"))
        if self.guard.guest_of(src) != self.guard.guest_of(dst):
            raise PressError("outside", "Files can't be copied between different accounts.")
        if not os.path.isfile(src):
            raise PressError("not_found", "That file isn't there.")
        if os.path.lexists(dst):
            raise PressError("exists", "Something is already at the destination.")
        parent = os.path.dirname(dst)
        os.makedirs(parent, exist_ok=True)
        self.guard.check(parent, a.get("user"))
        mode = stat.S_IMODE(os.stat(src).st_mode)
        fd, tmp = tempfile.mkstemp(prefix="." + os.path.basename(dst) + ".", suffix=".texloft-tmp", dir=parent)
        h = hashlib.sha256()
        try:
            with open(src, "rb") as rf, os.fdopen(fd, "wb") as wf:
                for chunk in iter(lambda: rf.read(1 << 20), b""):
                    h.update(chunk)
                    wf.write(chunk)
                wf.flush()
                os.fsync(wf.fileno())
            os.chmod(tmp, mode)
            os.replace(tmp, dst)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
        self.note_own_write(dst)
        st = os.stat(dst)
        return {"abs": self.guard.tilde(dst), "sha": h.hexdigest(), "size": st.st_size, "mtime": st.st_mtime}

    def cmd_folders(self, a):
        user = a.get("user")
        area = [self.guard.guest_dir(user)] if self.guard.is_guest(user) else [self.home]
        if self.guard.is_guest(user):
            os.makedirs(area[0], exist_ok=True)
        p = self.guard.check(a.get("abs") or ("~" if not self.guard.is_guest(user) else area[0]), user, areas=area)
        if not os.path.isdir(p):
            raise PressError("not_found", "That folder isn't there.")
        out = []
        try:
            with os.scandir(p) as it:
                for e in it:
                    if e.name.startswith(".") or e.name in SKIP_DIRS:
                        continue
                    try:
                        if e.is_dir(follow_symlinks=False):
                            out.append({"name": e.name, "path": self.guard.tilde(e.path)})
                    except OSError:
                        continue
        except OSError:
            raise PressError("unreadable", "That folder can't be read.")
        out.sort(key=lambda f: f["name"].lower())
        parent = None if p in area else self.guard.tilde(os.path.dirname(p))
        return {"path": self.guard.tilde(p), "parent": parent, "folders": out}

    def cmd_make_project(self, a):
        user = a.get("user")
        if self.guard.is_guest(user):
            os.makedirs(self.guard.guest_dir(user), exist_ok=True)
        d = self.guard.check(a.get("abs_dir"), user)
        if os.path.isdir(d) and os.listdir(d):
            raise PressError("exists", "That folder already has files in it.")
        writes = []
        for f in a.get("files") or []:
            rel = str(f.get("path") or "")
            parts = rel.replace("\\", "/").split("/")
            if not rel or rel.startswith("/") or any(x in ("", "..") or x.startswith(".") for x in parts):
                raise PressError("bad_path", "A file in the project has an unsafe name: %s" % rel)
            data = base64.b64decode(f["b64"]) if f.get("b64") is not None else str(f.get("text") or "").encode("utf-8")
            writes.append((os.path.join(d, *parts), data))
        os.makedirs(d, exist_ok=True)
        for p, data in writes:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            atomic_write(p, data)
            self.note_own_write(p)
        versions = self.scan_folder(d, user)
        return {"abs_dir": self.guard.tilde(d), "dir": self.guard.tilde(d), "files": len(writes), "versions": versions}

    cmd_unzip = cmd_make_project

    def cmd_thumb(self, a):
        p = self.guard.check(a.get("abs"), a.get("user"))
        if not os.path.isfile(p):
            raise PressError("not_found", "That file isn't there.")
        got = self.thumbs.cover(p) if a.get("kind") == "cover" else self.thumbs.figure(p)
        if not got:
            raise PressError("no_thumb", "This computer has no tool to draw that file.")
        return got[0], {"mime": got[1], "size": len(got[0])}

    def cmd_git_log(self, a):
        d = self.guard.check(a.get("abs_dir"), a.get("user"))
        git = self.tools.which("git")
        if not git:
            raise PressError("no_git", "git isn't installed on this computer.")
        paths = []
        for p in a.get("paths") or []:
            try:
                full = self.guard.check(p if str(p).startswith(("/", "~")) else os.path.join(d, str(p)), a.get("user"))
            except PressError:
                continue
            paths.append(os.path.relpath(full, d))
        limit = max(1, min(500, int(a.get("limit") or 50)))
        cmd = [git, "-C", d, "log", "-n", str(limit), "--no-color", "--format=%x1e%H%x1f%at%x1f%an%x1f%s", "--numstat"]
        rc, out, err = self.tools.run(cmd + (["--"] + paths if paths else []), timeout=30)
        if rc != 0:
            raise PressError("git", decode(err).strip()[:300] or "git log failed.")
        commits = []
        for block in decode(out).split("\x1e")[1:]:
            lines = block.strip("\n").split("\n")
            head = lines[0].split("\x1f")
            if len(head) < 4:
                continue
            added = removed = 0
            for ln in lines[1:]:
                parts = ln.split("\t")
                if len(parts) == 3:
                    added += int(parts[0]) if parts[0].isdigit() else 0
                    removed += int(parts[1]) if parts[1].isdigit() else 0
            commits.append({"sha": head[0], "at": int(head[1]), "author": head[2], "subject": head[3],
                            "added": added, "removed": removed})
        return {"commits": commits}

    def cmd_git_show(self, a):
        d = self.guard.check(a.get("abs_dir"), a.get("user"))
        sha, path = str(a.get("sha") or ""), str(a.get("path") or "")
        if not re.match(r"^[0-9a-fA-F]{4,64}$", sha) or not path or path.startswith(("/", "-", "~")):
            raise PressError("bad_args", "That commit or path doesn't look right.")
        full = self.guard.check(os.path.join(d, path), a.get("user"))
        rel = os.path.relpath(full, d).replace(os.sep, "/")
        git = self.tools.which("git")
        if not git:
            raise PressError("no_git", "git isn't installed on this computer.")
        if rel.startswith(".."):
            repo, _gd = find_git(d, set(self.guard.roots) | {self.guard.guests, self.guard.home})
            if not repo:
                raise PressError("not_found", "Not inside a git repository.")
            spec = "%s:%s" % (sha, os.path.relpath(full, repo).replace(os.sep, "/"))
            rc, out, err = self.tools.run([git, "-C", repo, "show", spec], timeout=30)
        else:
            rc, out, err = self.tools.run([git, "-C", d, "show", "%s:./%s" % (sha, rel)], timeout=30)
        if rc != 0:
            raise PressError("not_found", decode(err).strip()[:300] or "Not in that commit.")
        return out, {"sha": sha, "size": len(out)}

    def cmd_pdf_check(self, a):
        src = self.guard.check(a.get("abs_root"), a.get("user"))
        pdf = self.lane.latest_pdf(src)
        if not pdf:
            raise PressError("no_pdf", "Build it first: there's no PDF yet.")
        out = {"fonts": [], "page_size": None, "pages": None, "info": {}}
        t = self.tools
        if t.which("pdffonts"):
            rc, raw, _e = t.run([t.which("pdffonts"), pdf], timeout=60)
            lines = decode(raw).splitlines()
            if rc == 0 and len(lines) > 2:
                cols = lines[1]
                starts = [m.start() for m in re.finditer(r"-+", cols)]
                for ln in lines[2:]:
                    fields = [ln[s:e].strip() for s, e in zip(starts, starts[1:] + [len(ln)])]
                    if len(fields) >= 4:
                        out["fonts"].append({"name": fields[0], "type": fields[1], "embedded": fields[3] == "yes"})
        if t.which("pdfinfo"):
            rc, raw, _e = t.run([t.which("pdfinfo"), pdf], timeout=60)
            for ln in decode(raw).splitlines():
                k, _s, v = ln.partition(":")
                v = v.strip()
                if k == "Pages":
                    out["pages"] = int(v) if v.isdigit() else None
                elif k == "Page size":
                    out["page_size"] = v
                elif k in ("Title", "Author", "Subject", "Keywords", "Creator", "Producer", "CreationDate", "ModDate"):
                    out["info"][k.lower()] = v
        return out

    def cmd_synctex_edit(self, a):
        src = self.guard.check(a.get("abs_root"), a.get("user"))
        job = self.lane.paths_for(src)
        pdf = os.path.join(job["work"], job["stem"] + ".pdf")
        if not self.tools.which("synctex") or not os.path.isfile(os.path.join(job["work"], job["stem"] + ".synctex.gz")):
            raise PressError("no_synctex", "Build it here first to link the PDF and the source.")
        spec = "%d:%s:%s:%s" % (int(a.get("page") or 1), float(a.get("x") or 0), float(a.get("y") or 0), pdf)
        rc, out, _e = self.tools.run([self.tools.which("synctex"), "edit", "-o", spec], timeout=20, cwd=job["work"])
        rec = _synctex_records(decode(out))
        if rc != 0 or not rec or "Input" not in rec[0]:
            raise PressError("not_found", "Nothing in the source matches that spot.")
        inp = rec[0]["Input"]
        real = os.path.realpath(os.path.join(job["work"], inp))
        rel = os.path.relpath(real, os.path.dirname(src)).replace(os.sep, "/")
        col = int(rec[0].get("Column", "-1") or -1)
        return {"path": rel, "line": int(rec[0].get("Line", "0") or 0), "column": col if col >= 0 else None}

    def cmd_synctex_view(self, a):
        src = self.guard.check(a.get("abs_root"), a.get("user"))
        job = self.lane.paths_for(src)
        pdf = os.path.join(job["work"], job["stem"] + ".pdf")
        if not self.tools.which("synctex") or not os.path.isfile(os.path.join(job["work"], job["stem"] + ".synctex.gz")):
            raise PressError("no_synctex", "Build it here first to link the PDF and the source.")
        path = str(a.get("path") or "")
        if path.startswith(("/", "~")):
            path = os.path.relpath(self.guard.check(path, a.get("user")), os.path.dirname(src))
        elif ".." in path.split("/"):
            full = self.guard.check(os.path.join(os.path.dirname(src), path), a.get("user"))
            path = os.path.relpath(full, os.path.dirname(src))
        for cand in (os.path.join(job["work"], path), "./" + path, path):
            spec = "%d:0:%s" % (int(a.get("line") or 1), cand)
            rc, out, _e = self.tools.run([self.tools.which("synctex"), "view", "-i", spec, "-o", pdf], timeout=20,
                                         cwd=job["work"])
            rec = _synctex_records(decode(out))
            if rc == 0 and rec and "Page" in rec[0]:
                r = rec[0]
                w, h = float(r.get("W", 0)), float(r.get("H", 0))
                return {"page": int(r["Page"]), "x": float(r.get("h", r.get("x", 0))),
                        "y": float(r.get("v", r.get("y", 0))) - h, "w": w, "h": h}
        raise PressError("not_found", "That line isn't in the PDF.")

    def cmd_cancel(self, a):
        return {"cancelled": self.lane.cancel(a.get("build_id"))}

    def cmd_icons(self, a):
        return {"svgs": Icons(self).render(str(a.get("package") or ""), a.get("items") or [])}

    # ------------------------------------------------------------------ cleaning and trash

    def cmd_clean(self, a):
        return self.clean(a)

    def clean(self, a):
        return Cleaner(self).clean(a)

    def cmd_trash_file(self, a):
        p = self.guard.check(a.get("abs"), a.get("user"))
        if not os.path.isfile(p) or os.path.islink(p):
            raise PressError("not_found", "That file isn't there.")
        entry = Trash(self).put([(p, a.get("abs"))], a.get("reason") or "button", "file")
        return {"trash_id": entry["id"], "id": entry["id"], "entry": entry}

    def cmd_trash_list(self, a):
        return {"entries": Trash(self).list()}

    def cmd_trash_restore(self, a):
        return Trash(self).restore(a.get("id"))

    def cmd_trash_purge(self, a):
        Trash(self).purge(a.get("id"))
        return {"ok": True}

    def trash_purge_expired(self):
        Trash(self).purge_expired(int(self.config.get("trash_days") or 30))

    # ------------------------------------------------------------------ scanning

    def scan_in_background(self, trigger):
        if self.scan_lock.locked():
            return False
        t = threading.Thread(target=self._scan_safely, args=(trigger,), name="texloft-scan", daemon=True)
        t.start()
        return True

    def _scan_safely(self, trigger):
        try:
            self.scan(trigger)
        except Exception as e:  # noqa: BLE001
            log("scan failed: %s" % e)

    def scan(self, trigger="cli"):
        if not self.scan_lock.acquire(blocking=False):
            return None
        try:
            return Scanner(self).run(trigger)
        finally:
            self.scan_lock.release()

    def scan_folder(self, d, user=None):
        """Versions in one folder (a project just made); sent to the server like watcher changes."""
        sc = Scanner(self)
        versions = sc.versions_in([d], user)
        if versions:
            try:
                need = self.api.post("/press/changed", {"versions": versions})
                sc.upload(need)
            except Exception as e:  # noqa: BLE001
                log("couldn't send the new project: %s" % e)
        self.save_state()
        return versions

    def look_for_new(self):
        """Walk the folders (names only, well under a second) and scan when .tex files came or went."""
        if self.scan_lock.locked() or "tex_names" not in self.state:
            return False
        w = Walk().run(self.guard.roots, self.config.get("ignore") or [], skip_inside={self.guard.state_dir, self.guard.guests},
                       home=self.guard.home)
        if _names_sig(w.tex) == self.state["tex_names"]:
            return False
        return self.scan_in_background("watch")

    def tell_cleaned(self, got):
        """Automatic cleaning shows in the server's trash and activity, where it can be undone."""
        if got["entries"]:
            try:
                self.api.post("/press/cleaned", {"entries": got["entries"]})
            except Exception as e:  # noqa: BLE001
                log("couldn't report the cleaning: %s" % e)

    def watch_once(self):
        """Stat the files of known versions; a change re-reads that version and tells the server."""
        changed = []
        with self.state_lock:
            items = list(self.state["versions"].items())
        for root, rec in items:
            stats = rec.get("stats") or {}
            for p, old in stats.items():
                try:
                    st = os.stat(p)
                    now = [st.st_size, st.st_mtime]
                except OSError:
                    now = None
                if now == old:
                    continue
                own = self.own.get(p)
                if own and now and (own[0], own[1]) == (now[0], now[1]):
                    continue
                changed.append(root)
                break
        if not changed:
            return []
        sc = Scanner(self)
        with self.state_lock:
            for r, rec in self.state["versions"].items():
                if r not in changed:
                    for f in (rec.get("closure") or {}).get("files", []):
                        if f.get("kind") == "figure" and f.get("state") == "used" and f.get("abs"):
                            sc.used_figures.add(f["abs"])
        versions = []
        for root in changed:
            rec = self.state["versions"].get(root) or {}
            pv = sc.version(root, rec.get("user"), rec.get("texroot_by", "class"), force=True)
            if pv:
                versions.append(pv)
        if versions:
            sc.settle_texmf(versions)
            sc.add_unused(versions)
            need = self.api.post("/press/changed", {"versions": versions})
            sc.upload(need)
        self.save_state()
        return versions


def _names_sig(tex):
    return sha_bytes("\n".join(sorted(t[0] for t in tex)).encode("utf-8", "surrogateescape"))


def _synctex_records(text):
    recs, cur = [], None
    for ln in text.splitlines():
        if ln.startswith("SyncTeX result begin"):
            continue
        k, sep, v = ln.partition(":")
        if not sep:
            continue
        if k in ("Output", "Page") and cur and k in cur:
            recs.append(cur)
            cur = None
        if cur is None:
            cur = {}
        cur.setdefault(k, v.strip())
    if cur:
        recs.append(cur)
    return [r for r in recs if "Input" in r or "Page" in r]


# ---------------------------------------------------------------------------- scanning

class Scanner(object):
    def __init__(self, press):
        self.p = press
        self.g = press.guard
        self.state = press.state
        self.blob = {}
        self.pdfs = {}
        self.thumb_src = {}
        self.index = {}
        self.used_figures = set()
        self.listings = {}
        self.text_cache = {}

    # ------------------------------------------------------------------ file facts (cached by size + mtime)

    def facts(self, path, want_sha=True):
        try:
            st = os.stat(path)
        except OSError:
            return None
        key = [st.st_size, st.st_mtime]
        rec = self.state["files"].get(path)
        if rec and rec[:2] == key and (rec[2] or not want_sha):
            return {"size": st.st_size, "mtime": st.st_mtime, "sha": rec[2], "nsha": rec[3], "meta": rec[4] or {}}
        sha = nsha = None
        meta = {}
        ext = os.path.splitext(path)[1].lower()
        if want_sha:
            if st.st_size <= MAX_TEXT and ext not in IMAGE_EXTS:
                with open(path, "rb") as f:
                    data = f.read()
                sha, nsha = sha_bytes(data), normalized_sha(data)
            else:
                sha = sha_file(path)
            if ext in IMAGE_EXTS:
                meta = {"format": ext[1:]}
                meta.update(image_size(path, ext))
        with self.p.state_lock:
            self.state["files"][path] = [st.st_size, st.st_mtime, sha, nsha, meta]
        return {"size": st.st_size, "mtime": st.st_mtime, "sha": sha, "nsha": nsha, "meta": meta}

    def read_text(self, path):
        if path in self.text_cache:
            return self.text_cache[path]
        try:
            if os.path.getsize(path) > MAX_TEXT:
                return None
            with open(path, "rb") as f:
                text = decode(f.read())
        except OSError:
            text = None
        self.text_cache[path] = text
        return text

    def tex_facts(self, path, size, mtime):
        """[is_root, magic root, has \\begin{document}] for a .tex file, cached by size + mtime."""
        rec = self.state["tex"].get(path)
        if rec and rec[0] == size and rec[1] == mtime:
            return rec[2:]
        text = self.read_text(path) or ""
        s = parse.strip_comments(text)
        has_class = bool(re.search(r"\\document(?:class|style)(?![A-Za-z@])", s))
        has_body = bool(re.search(r"\\begin\s*\{document\}", s))
        mroot = parse.magic(text)["root"]
        out = [has_class and has_body, mroot, has_body]
        with self.p.state_lock:
            self.state["tex"][path] = [size, mtime] + out
        return out

    # ------------------------------------------------------------------ the full scan

    def run(self, trigger):
        p = self.p
        t0 = time.time()
        start = p.api.post("/press/scans", {"trigger": trigger})
        sid = start["scan_id"]
        known = {k["path"]: k.get("sha") for k in start.get("known") or []}
        try:
            areas = [(r, None) for r in self.g.roots]
            if os.path.isdir(self.g.guests):
                for name in sorted(os.listdir(self.g.guests)):
                    if name.isdigit() and os.path.isdir(os.path.join(self.g.guests, name)):
                        areas.append((os.path.join(self.g.guests, name), int(name)))
            w = Walk()
            names_sig = None
            for area, user in areas:
                if user is not None and names_sig is None:
                    names_sig = _names_sig(w.tex)
                w.run([area], p.config.get("ignore") or [],
                      skip_inside={self.g.state_dir, self.g.guests} if user is None else (), home=self.g.home)
            names_sig = names_sig or _names_sig(w.tex)
            self.index = w.index
            self.listings = w.listings
            roots = self.find_roots(w.tex, areas)
            versions = []
            for root, (user, by) in sorted(roots.items()):
                pv = self.version(root, user, by)
                if pv:
                    versions.append(pv)
            self.settle_texmf(versions)
            self.add_unused(versions)
            leftovers = self.leftovers(roots)
            sent = {}
            out_versions = []
            counts = {"folders": w.folders, "tex_files": len(w.tex), "versions": len(versions), "added": 0, "changed": 0,
                      "removed": 0, "files": sum(len(v["files"]) for v in versions)}
            for pv in versions:
                fp = hashlib.sha1(json.dumps(pv, sort_keys=True).encode("utf-8")).hexdigest()
                rec = self.state["versions"].get(self.g.expand(pv["path"]), {})
                if pv["path"] not in known:
                    counts["added"] += 1
                elif known[pv["path"]] != pv["closure_sha"]:
                    counts["changed"] += 1
                elif rec.get("fp") == fp:
                    continue
                out_versions.append(pv)
                sent[self.g.expand(pv["path"])] = fp
            here = {pv["path"] for pv in versions}
            removed = sorted(k for k in known if k not in here)
            counts["removed"] = len(removed)
            self.send(sid, out_versions, removed, leftovers, counts)
            with p.state_lock:
                live = {self.g.expand(v["path"]) for v in versions}
                for k in list(self.state["versions"]):
                    if k not in live:
                        del self.state["versions"][k]
                for k, fp in sent.items():
                    self.state["versions"].setdefault(k, {})["fp"] = fp
                self.prune(live)
                self.state["last_scan"] = time.time()
                self.state["tex_names"] = names_sig
            p.last_look = time.time()
            p.save_state()
            p.api.post("/press/scans/%s/finish" % sid, {"status": "done", "counts": counts})
            counts["seconds"] = round(time.time() - t0, 3)
            counts["sent"] = len(out_versions)
            return counts
        except Exception as e:
            try:
                p.api.post("/press/scans/%s/finish" % sid, {"status": "failed", "error": str(e)[:400]}, tries=1)
            except Exception:  # noqa: BLE001
                pass
            raise

    def send(self, sid, versions, removed, leftovers, counts):
        batches, cur, size = [], [], 0
        for pv in versions:
            n = len(json.dumps(pv))
            if cur and (len(cur) >= BATCH_VERSIONS or size + n > BATCH_BYTES):
                batches.append(cur)
                cur, size = [], 0
            cur.append(pv)
            size += n
        if cur or not batches:
            batches.append(cur)
        left = list(leftovers)
        for i, batch in enumerate(batches):
            body = {"versions": batch, "removed": removed if i == 0 else [], "counts": counts,
                    "leftovers": left[:5000] if i == 0 else [], "leftovers_replace": i == 0}
            need = self.p.api.post("/press/scans/%s/batch" % sid, body, gz=True)
            self.upload(need)
        left = left[5000:]
        while left:
            self.p.api.post("/press/scans/%s/batch" % sid, {"versions": [], "removed": [], "counts": counts,
                                                             "leftovers": left[:5000], "leftovers_replace": False}, gz=True)
            left = left[5000:]

    def upload(self, need):
        need = need or {}
        api = self.p.api
        jobs = []
        for sha in need.get("need_blobs") or []:
            if sha in self.blob:
                jobs.append(("blob", sha, self.blob[sha]))
        for sha in need.get("need_pdfs") or []:
            if sha in self.pdfs:
                jobs.append(("pdf", sha, self.pdfs[sha]))
        for sha in need.get("need_thumbs") or []:
            if sha in self.thumb_src:
                for tk, path in self.thumb_src[sha].items():
                    jobs.append(("thumb", sha, (path, tk)))

        def one(job):
            kind, sha, src = job
            try:
                if kind == "thumb":
                    path, tk = src
                    got = self.p.thumbs.cover(path) if tk == "cover" else self.p.thumbs.figure(path)
                    if got:
                        api.put("/press/thumbs/%s?kind=%s" % (sha, tk), got[0], got[1])
                    return
                with open(src, "rb") as f:
                    data = f.read()
                if sha_bytes(data) != sha:
                    return
                api.put("/press/%s/%s" % ("blobs" if kind == "blob" else "pdfs", sha), data)
            except Exception as e:  # noqa: BLE001 - one upload failing shouldn't stop the others
                log("upload of %s failed: %s" % (os.path.basename(src if isinstance(src, str) else src[0]), e))
        if len(jobs) <= 1:
            for j in jobs:
                one(j)
        else:
            with ThreadPoolExecutor(4) as ex:
                list(ex.map(one, jobs))

    def prune(self, live):
        keep = set()
        for root in live:
            rec = self.state["versions"].get(root) or {}
            keep.update(rec.get("stats") or {})
            keep.update(f["abs"] for f in (rec.get("closure") or {}).get("files", []) if f.get("abs"))
            keep.update(rec.get("unused") or [])
        for k in list(self.state["files"]):
            if k not in keep:
                del self.state["files"][k]
        live_tex = {k for k in self.state["tex"] if os.path.dirname(k) in self.listings}
        for k in list(self.state["tex"]):
            if k not in live_tex:
                del self.state["tex"][k]

    def find_roots(self, tex_files, areas):
        """root abs -> (user, texroot_by). A file another root pulls in is never a root."""
        found = {}
        named = {}

        def user_of(path):
            for area, user in areas:
                if path.startswith(area.rstrip("/") + "/"):
                    return user
            return None
        for path, size, mtime in tex_files:
            is_root, mroot, has_body = self.tex_facts(path, size, mtime)
            if mroot:
                target = os.path.normpath(os.path.join(os.path.dirname(path), mroot))
                if os.path.normpath(path) != target:
                    named[target] = True
                    if is_root:
                        continue
            if is_root:
                found[path] = (user_of(path), "class")
        for target in named:
            if target in found or not os.path.isfile(target) or target.endswith((".sty", ".cls")):
                continue
            try:
                st = os.stat(target)
            except OSError:
                continue
            if not self.g.inside_any(target, user_of(target)):
                continue
            _r, _m, has_body = self.tex_facts(target, st.st_size, st.st_mtime)
            if has_body:
                found[target] = (user_of(target), "magic")
        included = set()
        for root, (user, _by) in found.items():
            c = self.closure(root, user)
            for f in c["files"]:
                if f["kind"] == "tex" and f["state"] == "used" and f["abs"] != root:
                    included.add(f["abs"])
        return {r: v for r, v in found.items() if r not in included}

    def closure(self, root, user=None, force=False):
        """The parse.closure of a root, reused while its text files and folders are unchanged. It sees only the
        folders of the version's owner, so a guest's document can't pull in the owner's files."""
        rec = self.state["versions"].get(root)
        if rec and not force and rec.get("closure") and rec.get("user") == user and self._still(rec):
            return rec["closure"]
        fs = self.g.fs(user)
        read = fs["read"]

        def cached_read(p):
            if p not in self.text_cache:
                self.text_cache[p] = read(p)
            return self.text_cache[p]
        c = parse.closure(root, read=cached_read, exists=fs["exists"], listdir=fs["listdir"])
        stats, dirs = {}, {}
        for f in c["files"]:
            if f.get("abs") and f["state"] == "used":
                try:
                    st = os.stat(f["abs"])
                    stats[f["abs"]] = [st.st_size, st.st_mtime]
                except OSError:
                    pass
            if f.get("abs"):
                d = os.path.dirname(f["abs"])
                if d not in dirs:
                    try:
                        dirs[d] = os.stat(d).st_mtime
                    except OSError:
                        dirs[d] = None
        with self.p.state_lock:
            r = self.state["versions"].setdefault(root, {})
            r.update({"closure": c, "stats": stats, "dirs": dirs, "user": user})
        return c

    def _still(self, rec):
        for p, old in (rec.get("stats") or {}).items():
            try:
                st = os.stat(p)
            except OSError:
                return False
            if [st.st_size, st.st_mtime] != old:
                return False
        for d, old in (rec.get("dirs") or {}).items():
            try:
                if os.stat(d).st_mtime != old:
                    return False
            except OSError:
                if old is not None:
                    return False
        return True

    def versions_in(self, dirs, user):
        w = Walk().run(dirs)
        self.index.update(w.index)
        self.listings.update(w.listings)
        roots = self.find_roots(w.tex, [(d, user) for d in dirs])
        out = [pv for pv in (self.version(r, u, by) for r, (u, by) in sorted(roots.items())) if pv]
        self.settle_texmf(out)
        self.add_unused(out)
        return out

    def settle_texmf(self, versions):
        """Drop missing entries that TeX Live itself ships (e.g. example-image* from mwe), via one kpsewhich call."""
        pending = []
        all_names = []
        for pv in versions:
            for item in pv["files"]:
                if item.get("state") != "missing":
                    continue
                raw = str(item.get("path") or "")
                if not raw or raw.startswith(("/", "../")):
                    continue
                kind = item.get("kind")
                ext = os.path.splitext(raw)[1].lower()
                if kind == "figure" and ext not in IMAGE_EXTS:
                    cands = [raw + e for e in (".pdf", ".png", ".jpg", ".jpeg", ".eps", ".svg")] + [raw]
                elif kind == "tex" and ext not in (".tex", ".ltx"):
                    cands = [raw + ".tex", raw]
                elif kind == "bib" and ext != ".bib":
                    cands = [raw + ".bib", raw]
                else:
                    cands = [raw]
                pending.append((pv, item, cands))
                all_names.extend(cands)
        if not pending:
            return
        hits = self.p.tools.kpse_exists(all_names)
        drop = {id(item) for _pv, item, cands in pending if any(hits.get(c) for c in cands)}
        if drop:
            for pv in versions:
                pv["files"] = [it for it in pv["files"] if id(it) not in drop]

    def version(self, root, user, by, force=False):
        g = self.g
        if not os.path.isfile(root):
            return None
        c = self.closure(root, user, force)
        with self.p.state_lock:
            rec = self.state["versions"][root]
            rec["texroot_by"] = by
        d = c["dir"]
        files, used_text = [], []
        mtime = 0
        for f in c["files"]:
            item = {"path": f["path"], "abs": g.tilde(f["abs"]) if f.get("abs") else None, "kind": f["kind"],
                    "size": None, "mtime": None, "sha": None, "state": f["state"], "used_by": f["used_by"], "meta": {}}
            if f["state"] == "used" and f.get("abs"):
                fa = self.facts(f["abs"])
                if fa is None:
                    item["state"] = "missing"
                else:
                    item.update(size=fa["size"], mtime=fa["mtime"], sha=fa["sha"], meta=fa["meta"])
                    if fa["size"] <= MAX_TEXT:
                        self.blob[fa["sha"]] = f["abs"]
                    if f["kind"] in TEXT_KINDS:
                        mtime = max(mtime, fa["mtime"])
                        if fa["nsha"]:
                            used_text.append((f["path"], fa["nsha"]))
                    elif f["kind"] == "figure":
                        self.used_figures.add(f["abs"])
                        self.thumb_src.setdefault(fa["sha"], {})["figure"] = f["abs"]
            if item["state"] == "missing":
                item["found"] = self.found(f)
            files.append(item)
        closure_sha = sha_bytes("\n".join("%s\0%s" % x for x in sorted(used_text)).encode("utf-8"))
        stem = os.path.splitext(os.path.basename(root))[0]
        pdf = None
        pdf_path = os.path.join(d, stem + ".pdf")
        fa = self.facts(pdf_path) if os.path.isfile(pdf_path) else None
        if fa:
            pdf = {"path": stem + ".pdf", "size": fa["size"], "mtime": fa["mtime"], "sha": fa["sha"],
                   "pages": self.pdf_pages(pdf_path, fa["sha"])}
            self.pdfs[fa["sha"]] = pdf_path
            self.thumb_src.setdefault(fa["sha"], {})["cover"] = pdf_path
            with self.p.state_lock:
                rec.setdefault("stats", {})[pdf_path] = [fa["size"], fa["mtime"]]
        git = None
        repo, gd = find_git(d, set(g.roots) | {g.guests, g.home})
        if repo:
            branch, head = git_head(gd)
            git = {"repo": g.tilde(repo), "branch": branch, "head": head}
        return {"path": g.tilde(root), "dir": g.tilde(d), "root": c["root"], "user": user, "mtime": mtime or None,
                "closure_sha": closure_sha, "files": files, "pdf": pdf, "git": git, "texroot_by": by}

    def pdf_pages(self, path, sha):
        cached = self.state["pdfs"].get(sha)
        if cached is not None:
            return cached
        pages = None
        t = self.p.tools
        if t.which("pdfinfo"):
            rc, out, _e = t.run([t.which("pdfinfo"), path], timeout=30)
            m = re.search(r"^Pages:\s+(\d+)", decode(out), re.M)
            pages = int(m.group(1)) if rc == 0 and m else None
        if pages is None:
            try:
                with open(path, "rb") as f:
                    data = f.read(64 << 20)
                pages = len(re.findall(rb"/Type\s*/Page[^s]", data)) or None
            except OSError:
                pages = None
        with self.p.state_lock:
            self.state["pdfs"][sha] = pages
            if len(self.state["pdfs"]) > 5000:
                self.state["pdfs"].clear()
        return pages

    def found(self, f):
        raw = os.path.basename(f["path"])
        names = [raw]
        if f["kind"] == "figure" and not os.path.splitext(raw)[1]:
            names = [raw + e for e in (".pdf", ".png", ".jpg", ".jpeg", ".eps", ".svg")]
        out = []
        for n in names:
            for p in self.index.get(n, []):
                if p != f.get("abs") and len(out) < 5:
                    out.append(self.g.tilde(p))
        return out

    def add_unused(self, versions):
        """Figures lying in folders a version takes figures from (and figures/ figs/ … beside the root) that nothing uses."""
        listing = {}
        for pv in versions:
            d = self.g.expand(pv["dir"])
            folders = set()
            for f in pv["files"]:
                if f["kind"] == "figure" and f["state"] == "used" and f.get("abs"):
                    folders.add(os.path.dirname(self.g.expand(f["abs"])))
            for name in FIGURE_DIRS:
                if os.path.isdir(os.path.join(d, name)):
                    folders.add(os.path.join(d, name))
            stems = {os.path.splitext(n)[0] for n in self.listings.get(d, []) if n.endswith((".tex", ".ltx"))}
            unused = []
            for folder in sorted(folders):
                if folder not in listing:
                    listing[folder] = _listdir(folder)
                for name in listing[folder]:
                    ext = os.path.splitext(name)[1].lower()
                    if name.startswith(".") or ext not in IMAGE_EXTS:
                        continue
                    full = os.path.join(folder, name)
                    if full in self.used_figures or name.endswith(leftovers.EPS_CONVERTED) or os.path.islink(full):
                        continue
                    if ext == ".pdf" and folder == d and os.path.splitext(name)[0] in stems:
                        continue
                    if not os.path.isfile(full):
                        continue
                    fa = self.facts(full)
                    if not fa:
                        continue
                    self.thumb_src.setdefault(fa["sha"], {})["figure"] = full
                    unused.append(full)
                    pv["files"].append({"path": os.path.relpath(full, d).replace(os.sep, "/"), "abs": self.g.tilde(full),
                                        "kind": "figure", "size": fa["size"], "mtime": fa["mtime"], "sha": fa["sha"],
                                        "state": "unused", "used_by": [], "meta": fa["meta"]})
            with self.p.state_lock:
                rec = self.state["versions"].get(self.g.expand(pv["path"]))
                if rec is not None:
                    rec["unused"] = unused

    def leftovers(self, roots):
        by_dir = {}
        for root in roots:
            if self.g.guest_of(root) is None:       # other accounts' documents build in the cache; their folders stay theirs
                by_dir.setdefault(os.path.dirname(root), []).append(root)
        out = []
        tracked_cache = {}
        for d, rs in by_dir.items():
            names = self.listings.get(d)
            if names is None:
                names = _listdir(d)
            stems = {os.path.splitext(os.path.basename(r))[0]: r for r in rs}
            has_bib = _bib_checker(stems, lambda r: (self.state["versions"].get(r) or {}).get("closure"))
            for item in leftovers.scan_folder(names, set(stems), has_bib=has_bib):
                full = os.path.join(d, item["name"])
                try:
                    st = os.lstat(full)
                except OSError:
                    continue
                if stat.S_ISLNK(st.st_mode):
                    continue
                is_minted = item["ext"] == leftovers.MINTED
                if stat.S_ISDIR(st.st_mode) != is_minted or not (stat.S_ISREG(st.st_mode) or is_minted):
                    continue
                newest = _newest_mtime(full) if is_minted else st.st_mtime
                if time.time() - newest < FRESH_SECONDS or not (is_minted or leftovers.looks_made(item["ext"], _head(full))):
                    continue
                size = _tree_size(full) if is_minted else st.st_size
                if _git_tracked(self.p.tools, d, item["name"], tracked_cache):
                    continue
                out.append({"path": self.g.tilde(full), "size": size, "mtime": st.st_mtime, "ext": item["ext"],
                            "stem": item["stem"]})
        return out


def _listdir(d):
    try:
        return os.listdir(d)
    except OSError:
        return []


def _head(p, n=1024):
    try:
        with open(p, "rb") as f:
            return f.read(n)
    except OSError:
        return b""


def _tree_size(d):
    total = 0
    for base, _dirs, files in os.walk(d):
        for n in files:
            try:
                total += os.lstat(os.path.join(base, n)).st_size
            except OSError:
                pass
    return total


def _bib_checker(stems, closure_of):
    """has_bib(stem): the .bib files that root uses all exist (so its .bbl can be made again)."""
    def has_bib(stem):
        root = stems.get(stem)
        c = closure_of(root) if root else None
        if not c:
            return False
        bibs = [f for f in c["files"] if f["kind"] == "bib"]
        return bool(bibs) and all(f["state"] == "used" and f.get("abs") and os.path.isfile(f["abs"]) for f in bibs)
    return has_bib


def _git_tracked(tools, d, name, cache):
    """True when git tracks d/name (or when it can't tell inside a repository: safer to keep it)."""
    if d not in cache:
        repo, _gd = find_git(d, {"/"})
        if not repo:
            cache[d] = set()
        else:
            git = tools.which("git")
            if not git:
                cache[d] = None
            else:
                rc, out, _e = tools.run([git, "-C", d, "ls-files", "-z", "--", "."], timeout=30)
                cache[d] = {x.split("/")[0] for x in decode(out).split("\0") if x} if rc == 0 else None
    tracked = cache[d]
    return tracked is None or name in tracked


# ---------------------------------------------------------------------------- cleaning and trash

class Trash(object):
    def __init__(self, press):
        self.p = press
        self.dir = os.path.join(press.state_dir, "trash")

    def _new_id(self):
        os.makedirs(self.dir, exist_ok=True)
        n = int(time.time() * 1000)
        while True:
            try:
                os.mkdir(os.path.join(self.dir, str(n)))
                return n
            except FileExistsError:
                n += 1

    def put(self, items, reason, kind):
        """Move [(real path, path as the server named it)] into a new trash entry."""
        tid = self._new_id()
        base = os.path.join(self.dir, str(tid))
        os.makedirs(os.path.join(base, "files"))
        manifest = {"id": tid, "at": time.time(), "reason": reason, "kind": kind, "files": []}
        for i, (real, shown) in enumerate(items):
            st = os.lstat(real)
            is_dir = stat.S_ISDIR(st.st_mode)
            sha = None if is_dir else sha_file(real)
            stored = os.path.join("files", str(i))
            shutil.move(real, os.path.join(base, stored))
            manifest["files"].append({"path": real, "shown": shown or self.p.guard.tilde(real),
                                      "size": _tree_size(os.path.join(base, stored)) if is_dir else st.st_size,
                                      "mtime": st.st_mtime, "sha": sha, "stored": stored, "dir": is_dir})
            save_json(os.path.join(base, "manifest.json"), manifest)
        save_json(os.path.join(base, "manifest.json"), manifest)
        return self.entry(manifest)

    def entry(self, m, cap=None):
        days = int(self.p.config.get("trash_days") or 30)
        paths = [f["shown"] for f in m["files"]]
        if cap is not None:
            paths = paths[:cap]
        return {"id": m["id"], "at": m["at"], "files": len(m["files"]), "bytes": sum(f["size"] for f in m["files"]),
                "reason": m["reason"], "paths": paths, "expires_at": m["at"] + days * 86400,
                "kind": m["kind"]}

    def manifests(self):
        out = []
        for name in sorted(_listdir(self.dir)):
            m = load_json(os.path.join(self.dir, name, "manifest.json"), None)
            if m and m.get("files"):
                out.append(m)
        return out

    def list(self):
        return [self.entry(m, cap=50) for m in self.manifests()]

    def _manifest(self, tid):
        if not re.match(r"^\d+$", str(tid or "")):
            raise PressError("not_found", "No such trash entry.")
        m = load_json(os.path.join(self.dir, str(tid), "manifest.json"), None)
        if not m:
            raise PressError("not_found", "No such trash entry.")
        return m

    def restore(self, tid):
        m = self._manifest(tid)
        base = os.path.join(self.dir, str(m["id"]))
        restored, skipped, left, names = 0, [], [], []
        for f in m["files"]:
            src = os.path.join(base, f["stored"])
            if m["kind"] == "pdf" and os.path.lexists(f["path"]):
                # The newer PDF has its place, so the earlier one comes back beside it under its own date.
                stem, ext = os.path.splitext(f["path"])
                name = "%s (%s)" % (stem, time.strftime("%Y-%m-%d", time.localtime(f["mtime"])))
                n = 2
                f = dict(f, path=name + ext)
                while os.path.lexists(f["path"]):
                    f["path"] = "%s %d%s" % (name, n, ext)
                    n += 1
                names.append(self.p.guard.tilde(f["path"]))
            if os.path.lexists(f["path"]):
                skipped.append({"path": f["shown"], "why": "Something is already there."})
                left.append(f)
                continue
            try:
                self.p.guard.check(os.path.dirname(f["path"]))
            except PressError as e:
                skipped.append({"path": f["shown"], "why": e.message})
                left.append(f)
                continue
            os.makedirs(os.path.dirname(f["path"]), exist_ok=True)
            shutil.move(src, f["path"])
            restored += 1
        if left:
            m["files"] = left
            save_json(os.path.join(base, "manifest.json"), m)
        else:
            shutil.rmtree(base, ignore_errors=True)
        return {"restored": restored, "skipped": skipped, "names": names}

    def purge(self, tid):
        m = self._manifest(tid)
        shutil.rmtree(os.path.join(self.dir, str(m["id"])), ignore_errors=True)

    def purge_expired(self, days):
        cutoff = time.time() - days * 86400
        for name in _listdir(self.dir):
            m = load_json(os.path.join(self.dir, name, "manifest.json"), None)
            if (m and m.get("at", 0) < cutoff) or (m and not m.get("files")):
                shutil.rmtree(os.path.join(self.dir, name), ignore_errors=True)


class Cleaner(object):
    """Moves leftovers to the trash, re-checking every safety rule at the moment of moving."""

    def __init__(self, press):
        self.p = press
        self.g = press.guard
        self.tracked = {}
        self.folder_roots = {}

    def clean(self, a):
        reason = a.get("reason") or "button"
        paths = a.get("paths")
        if paths is None:
            paths = self.scope_paths(a.get("scope"), a.get("stems"))
        by_dir, skipped = {}, []
        for shown in paths:
            try:
                real = self.check(shown)
            except PressError as e:
                skipped.append({"path": shown, "why": e.message})
                continue
            by_dir.setdefault(os.path.dirname(real), []).append((real, shown))
        entries = []
        trash = Trash(self.p)
        for _d, items in sorted(by_dir.items()):
            entries.append(trash.put(items, reason, "leftovers"))
        return {"entries": entries, "skipped": skipped}

    def scope_paths(self, scope, stems=None):
        """Leftover paths for scope "all" or one folder (as the last scan saw them, checked again on moving)."""
        sc = Scanner(self.p)
        if scope in (None, "all"):
            roots = list(self.p.state["versions"])
        else:
            d = self.g.check(scope if isinstance(scope, str) else scope.get("dir"))
            roots = [r for r in self.p.state["versions"] if os.path.dirname(r) == d]
        if stems:
            roots = [r for r in roots if os.path.splitext(os.path.basename(r))[0] in set(stems)]
        return [x["path"] for x in sc.leftovers(roots)]

    def check(self, shown):
        p = self.g.expand(shown)
        if not os.path.isabs(p) or os.path.normpath(p) != p.rstrip("/"):
            raise PressError("bad_path", "Not a plain absolute path.")
        real = self.g.check(p)
        if real != os.path.normpath(p):
            raise PressError("link", "It goes through a link.")
        try:
            st = os.lstat(real)
        except OSError:
            raise PressError("gone", "It isn't there any more.")
        d, name = os.path.split(real)
        roots = self.roots_in(d)
        found = leftovers.scan_folder([name] + _listdir(d), set(roots),
                                      has_bib=_bib_checker(roots, lambda r: self.closure(r)))
        item = next((x for x in found if x["name"] == name), None)
        if item is None:
            raise PressError("not_leftover", "It isn't a leftover of a root .tex file in its folder.")
        is_minted = item["ext"] == leftovers.MINTED
        if stat.S_ISDIR(st.st_mode) != is_minted or not (stat.S_ISREG(st.st_mode) or is_minted):
            raise PressError("not_leftover", "It isn't a regular file.")
        if name.lower().endswith(".pdf") and item["ext"] != leftovers.EPS_CONVERTED[1:]:
            raise PressError("pdf", "PDFs are never cleaned.")
        if not is_minted and not leftovers.looks_made(item["ext"], _head(real)):
            raise PressError("not_leftover", "It doesn't look like something TeX wrote.")
        newest = _newest_mtime(real) if is_minted else st.st_mtime
        if time.time() - newest < FRESH_SECONDS:
            raise PressError("fresh", "It changed in the last 10 minutes.")
        if _git_tracked(self.p.tools, d, name, self.tracked):
            raise PressError("tracked", "git tracks it.")
        return real

    def roots_in(self, d):
        if d not in self.folder_roots:
            out = {}
            for name in _listdir(d):
                if name.endswith((".tex", ".ltx")) and not name.startswith("."):
                    full = os.path.join(d, name)
                    try:
                        with open(full, "rb") as f:
                            text = decode(f.read(MAX_TEXT))
                    except OSError:
                        continue
                    if parse.is_root(text):
                        out[os.path.splitext(name)[0]] = full
            self.folder_roots[d] = out
        return self.folder_roots[d]

    def closure(self, root):
        rec = self.p.state["versions"].get(root)
        if rec and rec.get("closure"):
            return rec["closure"]
        return parse.closure(root, read=lambda p: _read_text(p), exists=os.path.exists, listdir=_listdir)


def _read_text(p):
    try:
        with open(p, "rb") as f:
            return decode(f.read(MAX_TEXT))
    except OSError:
        return None


def _newest_mtime(d):
    newest = os.lstat(d).st_mtime
    for base, _dirs, files in os.walk(d):
        for n in files:
            try:
                newest = max(newest, os.lstat(os.path.join(base, n)).st_mtime)
            except OSError:
                pass
    return newest


# ---------------------------------------------------------------------------- builds

SHADOWED = {"aux", "toc", "lof", "lot", "lol", "loa", "loe", "out", "nav", "snm", "thm", "bbl", "gls", "acr", "ind"}
LAST_LOG = 2 << 20
ENGINE_FLAG = {"pdflatex": "-pdf", "xelatex": "-pdfxe", "lualatex": "-pdflua"}
RERUN = re.compile(r"Rerun to get|Label\(s\) may have changed|Please rerun LaTeX|Please \(re\)run|"
                   r"Package rerunfilecheck Warning|Rerun LaTeX")


class Job(object):
    def __init__(self, kind, build_id, key):
        self.kind = kind
        self.build_id = build_id
        self.key = key
        self.cancel = threading.Event()
        self.proc = None
        self.sandboxed = False
        self.guest = False
        self.only = None
        self.again = False
        self.last_log = ""
        self.args = {}


GLOSSARIES = ("unless (grep { /^glo gls/ } @cus_dep_list) { add_cus_dep('glo','gls',0,'texloft_glo'); "
              "add_cus_dep('acn','acr',0,'texloft_glo'); } "
              "sub texloft_glo { my ($b,$p) = fileparse($_[0]); return system('makeglossaries','-q','-d',$p||'.',$b); }")


def latexmk_cmd(latexmk, engine, name, work, *, shell_escape, guest, again=False, glossaries=False):
    cmd = [latexmk, "-cd-", ENGINE_FLAG.get(engine, "-pdf"), "-outdir=" + work, "-recorder", "-synctex=1",
           "-interaction=nonstopmode", "-file-line-error", "-f", "-shell-escape" if shell_escape else "-no-shell-escape"]
    if guest:
        cmd.insert(1, "-norc")
    if again:
        cmd.append("-g")
    if glossaries:
        cmd += ["-e", GLOSSARIES]
    return cmd + [name]


def bwrap_cmd(inner, *, bwrap, home, build_dir, work, ro_dirs):
    """The sandbox: no network, system folders and the sources read-only, only the build folder writable, home hidden."""
    cmd = [bwrap, "--unshare-all", "--die-with-parent", "--new-session", "--ro-bind", "/usr", "/usr"]
    for d in ("/bin", "/sbin", "/lib", "/lib32", "/lib64", "/etc", "/opt", "/nix", "/var/lib/texmf"):
        cmd += ["--ro-bind-try", d, d]
    cmd += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", "/var/tmp", "--tmpfs", home]
    for rel in ("texmf", ".fonts", ".local/share/fonts", ".config/fontconfig", "Library/Fonts"):
        p = os.path.join(home, rel)
        cmd += ["--ro-bind-try", p, p]
    for name in sorted(_listdir(home)):
        if name.startswith(".texlive"):
            p = os.path.join(home, name)
            cmd += ["--ro-bind-try", p, p]
    for d in ro_dirs:
        cmd += ["--ro-bind", d, d]
    cmd += ["--bind", build_dir, build_dir, "--chdir", work, "--setenv", "HOME", home, "--"]
    return cmd + inner


class BuildLane(object):
    """One build at a time. A newer request for the same version replaces a waiting one."""

    def __init__(self, press):
        self.p = press
        self.waiting = []
        self.running = None
        self.cond = threading.Condition()
        self.thread = None
        self.stopped = False

    def start(self):
        self.stopped = False
        self.thread = threading.Thread(target=self._run, name="texloft-build", daemon=True)
        self.thread.start()

    def stop(self):
        with self.cond:
            self.stopped = True
            for job in self.waiting:
                job.cancel.set()
            self.waiting = []
            if self.running:
                self.running.cancel.set()
                _kill(self.running)
            self.cond.notify_all()

    def make_job(self, kind, a):
        p = self.p
        user = a.get("user")
        if kind == "build":
            src = p.guard.check(a.get("abs_root"), user)
            if not os.path.isfile(src):
                raise PressError("not_found", "The root file isn't there.")
            key = src
        else:
            src = p.guard.check(a.get("abs_dir"), user)
            if not os.path.isdir(src):
                raise PressError("not_found", "That folder isn't there.")
            key = "diff:%s" % a.get("build_id")
        eff_user = user if user is not None else p.guard.guest_of(src)
        guest = bool(a.get("sandbox_required")) or p.guard.is_guest(eff_user)
        if guest and not p.tools.sandbox():
            raise PressError("no_sandbox", "This computer can't sandbox builds, so it can't build for other people.")
        if not (p.tools.which("latexmk") or p.tools.which(a.get("engine") or "pdflatex") or p.tools.which("pdflatex")):
            raise PressError("no_tex", "TeX isn't installed on this computer.")
        job = Job(kind, a.get("build_id"), key)
        job.args = dict(a)
        job.src = src
        job.user = eff_user
        job.guest = guest
        job.sandboxed = p.tools.sandbox()
        job.only = None
        if a.get("only") is not None:
            # Someone else can edit this document: the build sees its folder and the files noted when it was shared.
            files = []
            for f in a["only"]:
                try:
                    files.append(p.guard.check(f, user))
                except PressError:
                    continue
            job.only = (src if kind != "build" else os.path.dirname(src), files)
        return job

    def submit(self, job):
        replaced = []
        with self.cond:
            keep = []
            for w in self.waiting:
                (replaced if w.key == job.key else keep).append(w)
            self.waiting = keep + [job]
            self.cond.notify_all()
        for old in replaced:
            self._finish(old, "cancelled", 0, None, "Replaced by a newer build.", [], 0)

    def cancel(self, build_id):
        with self.cond:
            for w in self.waiting:
                if str(w.build_id) == str(build_id):
                    self.waiting.remove(w)
                    break
            else:
                w = None
            run = self.running if self.running and str(self.running.build_id) == str(build_id) else None
        if w:
            self._finish(w, "cancelled", 0, None, "Cancelled before it started.", [], 0)
            return True
        if run:
            run.cancel.set()
            _kill(run)
            return True
        return False

    def _run(self):
        while True:
            with self.cond:
                while not self.waiting and not self.stopped:
                    self.cond.wait(1)
                if self.stopped:
                    return
                job = self.waiting.pop(0)
                self.running = job
            try:
                if job.kind == "build":
                    self.build(job)
                else:
                    self.latexdiff(job)
            except Exception as e:  # noqa: BLE001 - one broken build never ends the daemon
                log("build %s broke: %s" % (job.build_id, e))
                self._finish(job, "failed", 0, None, "The press couldn't run the build: %s\n" % e, [], 0)
            finally:
                with self.cond:
                    self.running = None

    # ------------------------------------------------------------------ places

    def build_dir(self, src):
        return os.path.join(self.p.state_dir, "builds", hashlib.sha1(src.encode("utf-8")).hexdigest()[:16])

    def paths_for(self, src, ups=None):
        bdir = self.build_dir(src)
        if ups is None:
            ups = load_json(os.path.join(bdir, "layout.json"), {}).get("ups", 0)
        work = os.path.join(bdir, *(["_"] * ups)) if ups else bdir
        return {"bdir": bdir, "work": work, "stem": os.path.splitext(os.path.basename(src))[0]}

    def latest_pdf(self, src):
        j = self.paths_for(src)
        built = os.path.join(j["work"], j["stem"] + ".pdf")
        beside = os.path.join(os.path.dirname(src), j["stem"] + ".pdf")
        return built if os.path.isfile(built) else (beside if os.path.isfile(beside) else None)

    # ------------------------------------------------------------------ a build

    def build(self, job):
        p, a, src = self.p, job.args, job.src
        t0 = time.time()
        d, name = os.path.split(src)
        fs = p.guard.fs(job.user, job.only)
        c = parse.closure(src, read=fs["read"], exists=fs["exists"], listdir=fs["listdir"])
        engine = a.get("engine") if a.get("engine") in ENGINE_FLAG else c.get("engine") or "pdflatex"
        rels = [f["path"] for f in c["files"] if f.get("abs") and f["state"] == "used"]
        ups = max([len(re.match(r"^(\.\./)*", r).group(0)) // 3 for r in rels] + [0])
        lay = self.paths_for(src, ups)
        bdir, work, stem = lay["bdir"], lay["work"], lay["stem"]
        if a.get("clean") and os.path.isdir(bdir):
            shutil.rmtree(bdir)
        os.makedirs(work, exist_ok=True)
        before = load_json(os.path.join(bdir, "layout.json"), {}).get("status")
        job.again = before not in (None, "ok")       # latexmk won't retry an unchanged file that failed, unless told to
        save_json(os.path.join(bdir, "layout.json"), {"ups": ups, "src": src, "status": "running"})
        links = {}
        for f in c["files"]:
            if f.get("abs") and f["state"] == "used":
                links[os.path.normpath(os.path.join(work, f["path"]))] = f["abs"]
        if not job.guest and not job.only:
            for rc_name in ("latexmkrc", ".latexmkrc"):
                if os.path.isfile(os.path.join(d, rc_name)):
                    links[os.path.join(work, rc_name)] = os.path.join(d, rc_name)
        _farm(bdir, links)
        _shadow(work, d, {f["path"] for f in c["files"] if f["state"] == "used"},
                bibs=any(f["kind"] == "bib" and f["state"] == "used" for f in c["files"])
                and not any(f["kind"] == "bib" and f["state"] == "missing" for f in c["files"]))
        ro = {d}
        for f in c["files"]:
            if f.get("abs") and f["state"] == "used":
                ro.add(f["abs"] if job.only else os.path.dirname(f["abs"]))
        for dep in a.get("deps") or []:
            if job.only:
                break
            try:
                ro.add(os.path.dirname(p.guard.check(dep, job.user)))
            except PressError:
                continue
        wide = {x for x in ro if p.home == x or p.home.startswith(x.rstrip("/") + "/")}
        if wide:
            # A document lying loose in the home folder must not show the whole home folder to TeX: only its own files.
            ro -= wide
            ro.update(f["abs"] for f in c["files"]
                      if f.get("abs") and f["state"] == "used" and os.path.dirname(f["abs"]) in wide)
        pdf_path = os.path.join(work, stem + ".pdf")
        prev_sig = _file_sig(pdf_path)
        started = time.time()
        status, logtext = self.compile(job, work, bdir, name, engine, sorted(_outermost(ro)), d)
        save_json(os.path.join(bdir, "layout.json"), {"ups": ups, "src": src, "status": status})
        job.last_log = (_read_text(os.path.join(work, stem + ".log")) or "").replace(work + "/", "./").replace(d + "/", "./")
        pdf, pdf_data = None, None
        has_pdf = os.path.isfile(pdf_path)
        fresh_pdf = has_pdf and (status == "ok" or (_file_sig(pdf_path) != prev_sig and os.path.getmtime(pdf_path) >= started - 1))
        if status in ("ok", "failed") and fresh_pdf:
            with open(pdf_path, "rb") as f:
                pdf_data = f.read()
            pdf_sha = sha_bytes(pdf_data)
            parsed = logparse.parse_log(_read_text(os.path.join(work, stem + ".log")) or "", d)
            pages = parsed.get("pages")
            if pages is None:
                pages = Scanner(p).pdf_pages(pdf_path, pdf_sha)
            pdf = {"sha": pdf_sha, "size": len(pdf_data), "pages": pages}
            if status == "ok" and a.get("pdf_beside", p.config.get("pdf_beside", True)):
                target = os.path.join(d, stem + ".pdf")
                try:
                    p.guard.check(target, job.user)
                    self._pdf_beside(target, pdf_data, pdf["sha"])
                except (PressError, OSError) as e:
                    logtext += "\nTexloft: couldn't copy the PDF beside the source (%s).\n" % e
        elif status == "ok":
            status = "failed"
        inputs = self.inputs(os.path.join(work, stem + ".fls"), work, job.user)
        removed = 0
        if pdf and p.config.get("auto_clean") == "after_build" and not job.guest:
            stems = a.get("stems") or [stem]
            got = Cleaner(p).clean({"scope": d, "stems": stems, "reason": "after_build"})
            removed = sum(e["files"] for e in got["entries"])
            p.tell_cleaned(got)
        logtext = logtext.replace(work + "/", "./").replace(d + "/", "./")
        self._send_pdf(job, pdf, pdf_data)
        need = self._finish(job, status, time.time() - t0, pdf, logtext, inputs, removed, engine)
        if pdf and pdf_data is not None and need is not None:
            self._send_pdf(job, pdf, pdf_data, need)
            got = p.thumbs.cover(pdf_path)
            if got:
                try:
                    p.api.put("/press/thumbs/%s?kind=cover" % pdf["sha"], got[0], got[1])
                except Exception as e:  # noqa: BLE001
                    log("cover upload failed: %s" % e)

    def _pdf_beside(self, target, data, sha):
        """Copy the PDF beside its source. A PDF there that this press didn't write (one you submitted, say) goes to the
        trash first, where it can be restored for 30 days."""
        p = self.p
        ours = p.state.setdefault("beside", {})
        key, mode, now = p.guard.tilde(target), None, sha_file(target) if os.path.isfile(target) else None
        if now == sha:
            os.utime(target)
        else:
            if now is not None:
                mode = stat.S_IMODE(os.stat(target).st_mode)
                if now != ours.get(key):
                    p.tell_cleaned({"entries": [Trash(p).put([(target, key)], "replaced", "pdf")]})
            atomic_write(target, data, mode)
        p.note_own_write(target)
        if ours.get(key) != sha:
            ours[key] = sha
            p.save_state()

    def inputs(self, fls, work, user):
        out = []
        text = _read_text(fls) or ""
        pwd = work
        for ln in text.splitlines():
            if ln.startswith("PWD "):
                pwd = ln[4:].strip()
            elif ln.startswith("INPUT "):
                f = ln[6:].strip()
                full = os.path.realpath(f if os.path.isabs(f) else os.path.join(pwd, f))
                if full.startswith(self.p.state_dir + "/"):
                    continue
                if self.p.guard.inside_any(full, user):
                    t = self.p.guard.tilde(full)
                    if t not in out:
                        out.append(t)
        return out

    def env(self, job, d):
        p = self.p
        e = {"max_print_line": "10000", "error_line": "254", "half_error_line": "238", "openout_any": "p",
             "TEXINPUTS": ".:%s:" % d, "BIBINPUTS": ".:%s:" % d, "BSTINPUTS": ".:%s:" % d,
             "TEXMF_OUTPUT_DIRECTORY": "", "TEXMFOUTPUT": ""}
        e.update(p.tools.env())
        if job.guest or (job.only and not job.sandboxed):
            e["openin_any"] = "p"
        return e

    def compile(self, job, work, bdir, name, engine, ro_dirs, d):
        """(status, log text). Runs latexmk, or the engine/biber/bibtex loop without it."""
        p, a = self.p, job.args
        env = self.env(job, d)
        env["TEXMF_OUTPUT_DIRECTORY"] = work
        env["TEXMFOUTPUT"] = work
        strict = job.guest or job.only is not None
        shell = bool(a.get("shell_escape")) and not strict      # never run commands for text someone else wrote
        if job.only and not job.sandboxed and engine == "lualatex":
            return "failed", ("Texloft: LuaLaTeX documents that other people can edit need a build sandbox (bwrap), "
                              "which this computer doesn't have.\n")
        deadline = time.time() + p.build_timeout
        out = []
        if job.only and job.only[1] and not job.sandboxed:
            out.append("Texloft: other people can edit this document and this computer has no build sandbox (bwrap), so files "
                       "outside its folder can't be read in this build.\n")
        streamer = LogStream(p.api, job.build_id)

        def wrap(cmd):
            if job.sandboxed:
                return bwrap_cmd(cmd, bwrap=p.tools.which("bwrap"), home=p.home, build_dir=bdir, work=work, ro_dirs=ro_dirs)
            return cmd
        stem = os.path.splitext(name)[0]
        latexmk = p.tools.which("latexmk")
        try:
            if latexmk:
                rc = self._exec(job, wrap(latexmk_cmd(latexmk, engine, name, work, shell_escape=shell, guest=strict, again=job.again,
                                                       glossaries=bool(p.tools.which("makeglossaries")))),
                                work, env, deadline, streamer, out)
                return self._status(job, rc), "".join(out)
            exe = p.tools.which(engine) or p.tools.which("pdflatex")
            eng = [exe, "-recorder", "-synctex=1", "-interaction=nonstopmode", "-file-line-error",
                   "-shell-escape" if shell else "-no-shell-escape", "-output-directory=" + work, name]
            rc = self._exec(job, wrap(eng), work, env, deadline, streamer, out)
            if job.cancel.is_set() or rc is None:
                return self._status(job, rc), "".join(out)
            aux = _read_text(os.path.join(work, stem + ".aux")) or ""
            if os.path.isfile(os.path.join(work, stem + ".bcf")) and p.tools.which("biber"):
                self._exec(job, wrap([p.tools.which("biber"), stem]), work, env, deadline, streamer, out)
            elif "\\bibdata" in aux and p.tools.which("bibtex"):
                self._exec(job, wrap([p.tools.which("bibtex"), stem]), work, env, deadline, streamer, out)
            for _i in range(3):
                if job.cancel.is_set() or rc is None:
                    break
                rc = self._exec(job, wrap(eng), work, env, deadline, streamer, out)
                if not RERUN.search(_read_text(os.path.join(work, stem + ".log")) or ""):
                    break
            return self._status(job, rc), "".join(out)
        finally:
            streamer.close()

    def _status(self, job, rc):
        if job.cancel.is_set():
            return "cancelled"
        if rc is None:
            return "timeout"
        return "ok" if rc == 0 else "failed"

    def _exec(self, job, cmd, cwd, env, deadline, streamer, out):
        """Run one step; returns its exit code, or None when it ran out of time."""
        keep = ("PATH", "HOME", "USER", "LANG", "LANGUAGE", "TZ", "TMPDIR")
        full_env = {k: v for k, v in os.environ.items()
                    if not (job.guest or job.only is not None) or k in keep or k.startswith(("LC_", "TEX", "BIB", "KPSE"))}
        full_env.update(env)
        try:
            proc = subprocess.Popen(cmd, cwd=cwd, env=full_env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, start_new_session=True)
        except OSError as e:
            out.append("Texloft: couldn't start %s: %s\n" % (os.path.basename(cmd[0]), e))
            return 127
        job.proc = proc
        if job.cancel.is_set():
            _kill(job)

        def reader():
            for raw in iter(proc.stdout.readline, b""):
                text = raw.decode("utf-8", "replace")
                out.append(text)
                streamer.add(text)
        t = threading.Thread(target=reader, daemon=True)
        t.start()
        timed_out = False
        while True:
            try:
                proc.wait(timeout=LOG_EVERY)
                break
            except subprocess.TimeoutExpired:
                streamer.flush()
                if time.time() > deadline:
                    timed_out = True
                    _kill(job)
                if job.cancel.is_set():
                    _kill(job)
        t.join(5)
        streamer.flush()
        job.proc = None
        if timed_out:
            out.append("\nTexloft: the build took longer than %d s and was stopped.\n" % self.p.build_timeout)
            return None
        return proc.returncode

    def _send_pdf(self, job, pdf, data, need=None):
        """Send the PDF before the result, and once more if the server still asks for it afterwards."""
        if not pdf or not data or (need is not None and pdf["sha"] not in (need.get("need_pdfs") or [])):
            return
        try:
            self.p.api.put("/press/pdfs/%s%s" % (pdf["sha"], "" if need is not None else "?build=%s" % job.build_id), data)
        except Exception as e:  # noqa: BLE001
            log("PDF upload failed: %s" % e)

    def _finish(self, job, status, seconds, pdf, logtext, inputs, removed, engine=None):
        body = {"status": status, "seconds": round(seconds, 2), "engine": engine or job.args.get("engine"),
                "sandboxed": job.sandboxed, "pdf": pdf, "log": logtext[-LOG_KEEP:], "inputs": inputs,
                "leftovers_removed": removed}
        if job.last_log:
            body["last_log"] = job.last_log if len(job.last_log) <= LAST_LOG else (
                job.last_log[:LAST_LOG // 2] + "\n" + job.last_log[-(LAST_LOG // 2):])
        try:
            return self.p.api.post("/press/builds/%s/finish" % job.build_id, body)
        except Exception as e:  # noqa: BLE001
            log("couldn't report build %s: %s" % (job.build_id, e))
            return None

    # ------------------------------------------------------------------ a marked-up comparison

    def latexdiff(self, job):
        p, a = self.p, job.args
        t0 = time.time()
        d = job.src
        root = str(a.get("root") or "main.tex")
        if root.startswith("/") or ".." in root.split("/"):
            raise PressError("bad_path", "The root must be a path inside the folder.")
        bdir = os.path.join(p.state_dir, "builds", "diff-%s" % re.sub(r"[^\w-]", "", str(job.build_id)))
        shutil.rmtree(bdir, ignore_errors=True)
        work = os.path.join(bdir, "work")
        os.makedirs(work)
        texts = {}
        for side in ("a", "b"):
            texts[side] = {}
            for f in a.get(side) or []:
                rel = str(f.get("path") or "")
                if rel.startswith("/") or ".." in rel.split("/"):
                    continue
                texts[side][rel] = str(f.get("text") or "")
        old = os.path.join(bdir, "old.tex")
        new = os.path.join(bdir, "new.tex")
        with open(old, "w", encoding="utf-8") as f:
            f.write(parse.flatten(texts["a"], root))
        with open(new, "w", encoding="utf-8") as f:
            f.write(parse.flatten(texts["b"], root))
        ld = p.tools.which("latexdiff")
        if not ld:
            self._finish(job, "failed", time.time() - t0, None, "latexdiff isn't installed on this computer.\n", [], 0)
            return
        rc, out, err = p.tools.run([ld, "--encoding=utf8", old, new], timeout=180)
        if rc != 0 or not out:
            self._finish(job, "failed", time.time() - t0, None, "latexdiff failed:\n" + decode(err)[-4000:], [], 0)
            return
        name = os.path.basename(root)
        with open(os.path.join(work, name), "wb") as f:
            f.write(out)
        links = {}
        for base, dirs, files in os.walk(d):
            dirs[:] = [x for x in dirs if not x.startswith(".") and x not in SKIP_DIRS]
            for n in files:
                if n.startswith(".") or n.endswith((".tex", ".ltx")) or leftovers.split(n)[0] is not None:
                    continue
                full = os.path.join(base, n)
                if os.path.islink(full):
                    continue
                links[os.path.join(work, os.path.relpath(full, d))] = full
                if len(links) > 3000:
                    break
        _farm(bdir, links)
        engine = a.get("engine") if a.get("engine") in ENGINE_FLAG else parse.engine_of(list(texts["b"].values()))
        started = time.time()
        status, logtext = self.compile(job, work, bdir, name, engine, [d], d)
        stem = os.path.splitext(name)[0]
        pdf_path = os.path.join(work, stem + ".pdf")
        pdf, data = None, None
        if status in ("ok", "failed") and os.path.isfile(pdf_path) and os.path.getmtime(pdf_path) >= started - 1:
            with open(pdf_path, "rb") as f:
                data = f.read()
            pdf = {"sha": sha_bytes(data), "size": len(data), "pages": logparse.parse_log(
                _read_text(os.path.join(work, stem + ".log")) or "").get("pages")}
            status = "ok"
        self._send_pdf(job, pdf, data)
        self._send_pdf(job, pdf, data, self._finish(job, status, time.time() - t0, pdf, logtext.replace(work + "/", "./"), [], 0, engine))
        shutil.rmtree(bdir, ignore_errors=True)


def _file_sig(path):
    try:
        st = os.stat(path)
        return (st.st_size, st.st_mtime_ns)
    except OSError:
        return None


def _outermost(dirs):
    out = []
    for d in sorted(dirs, key=len):
        if not any(d == o or d.startswith(o.rstrip("/") + "/") for o in out):
            out.append(d)
    return out


def _farm(bdir, links):
    """Make the build folder hold links to exactly these sources (real folders, linked files); old links go."""
    for base, _dirs, files in os.walk(bdir):
        for n in files:
            full = os.path.join(base, n)
            if os.path.islink(full) and links.get(full) != os.readlink(full):
                os.unlink(full)
    for link, target in links.items():
        if not link.startswith(bdir + "/"):
            continue
        os.makedirs(os.path.dirname(link), exist_ok=True)
        if os.path.islink(link):
            continue
        if os.path.lexists(link):
            os.unlink(link)
        os.symlink(target, link)


def _shadow(work, d, used, bibs):
    """TeX also looks in the source folder, so leftovers there (.aux, .toc, .bbl…) would leak into the build: a stale .bbl
    even keeps latexmk from running BibTeX at all. An empty file of the same name in the build folder hides each one.
    A .bbl stays visible when its .bib is gone, because then it's the only bibliography there is."""
    for name in _listdir(d):
        stem, ext = leftovers.split(name)
        full = os.path.join(work, name)
        if ext not in SHADOWED or name in used or os.path.lexists(full) or not os.path.isfile(os.path.join(d, name)):
            continue
        if ext == "bbl" and not bibs or not leftovers.looks_made(ext, _head(os.path.join(d, name))):
            continue
        with open(full, "w", encoding="utf-8") as f:
            f.write("\\relax \n" if ext == "aux" else "")


def _kill(job):
    proc = job.proc
    if proc is None or proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, ProcessLookupError):
        try:
            proc.kill()
        except OSError:
            pass


class LogStream(object):
    """Sends build log text in chunks, at most four times a second."""

    def __init__(self, api, build_id):
        self.api, self.build_id = api, build_id
        self.buf = []
        self.last = 0.0
        self.lock = threading.Lock()

    def add(self, text):
        with self.lock:
            self.buf.append(text)

    def flush(self, force=False):
        now = time.time()
        if not force and now - self.last < LOG_EVERY:
            return
        with self.lock:
            text = "".join(self.buf)
            self.buf = []
        if not text:
            return
        self.last = now
        try:
            self.api.post("/press/builds/%s/log" % self.build_id, {"text": text[-(256 << 10):]}, timeout=20, tries=1)
        except Exception:  # noqa: BLE001 - a lost log chunk is fine; the full log goes with finish
            pass

    def close(self):
        self.flush(force=True)


# ---------------------------------------------------------------------------- icons

ICON_COMMAND = re.compile(r"^\\[A-Za-z]+\*?(\[[a-z-]+\])?(\{[A-Za-z0-9 -]+\})?$")
ICON_PACKAGES = {"fontawesome5": "pdflatex", "fontawesome6": "pdflatex", "fontawesome": "pdflatex",
                 "academicons": "xelatex", "pifont": "pdflatex", "bbding": "pdflatex", "marvosym": "pdflatex"}


class Icons(object):
    """Each glyph is a page of a tiny standalone document, compiled once and kept as SVG."""

    def __init__(self, press):
        self.p = press
        self.dir = os.path.join(press.state_dir, "icons")

    def key(self, package, command):
        return os.path.join(self.dir, hashlib.sha1(("%s %s" % (package, command)).encode("utf-8")).hexdigest() + ".svg")

    def render(self, package, items):
        if package not in ICON_PACKAGES:
            raise PressError("bad_package", "Texloft doesn't draw icons from %s." % package)
        out, todo = {}, []
        for it in items:
            cmd = str(it.get("command") or "")
            if not ICON_COMMAND.match(cmd):
                continue
            path = self.key(package, cmd)
            if os.path.isfile(path):
                with open(path, encoding="utf-8") as f:
                    out[cmd] = f.read()
            elif cmd not in todo:
                todo.append(cmd)
        if todo:
            os.makedirs(self.dir, exist_ok=True)
            got = self.compile(package, todo)
            if len(got) < len(todo) and len(todo) > 1:
                for cmd in todo:
                    if cmd not in got:
                        got.update(self.compile(package, [cmd]))
            for cmd, svg in got.items():
                with open(self.key(package, cmd), "w", encoding="utf-8") as f:
                    f.write(svg)
                out[cmd] = svg
        return out

    def compile(self, package, cmds):
        t = self.p.tools
        engine = t.which(ICON_PACKAGES[package]) or t.which("lualatex") or t.which("pdflatex")
        if not engine:
            return {}
        tmp = tempfile.mkdtemp(prefix="icons-", dir=self.dir)
        try:
            pages = "".join("\\begin{texloftglyph}%s\\end{texloftglyph}\n" % c for c in cmds)
            doc = ("\\documentclass[multi=texloftglyph,border=0.5pt]{standalone}\n\\usepackage{%s}\n"
                   "\\begin{document}\n%s\\end{document}\n" % (package, pages))
            with open(os.path.join(tmp, "g.tex"), "w", encoding="utf-8") as f:
                f.write(doc)
            t.run([engine, "-interaction=nonstopmode", "-halt-on-error", "-no-shell-escape", "g.tex"], timeout=120, cwd=tmp,
                  env={"openout_any": "p", "openin_any": "p"})
            pdf = os.path.join(tmp, "g.pdf")
            if not os.path.isfile(pdf):
                return {}
            got = {}
            for i, cmd in enumerate(cmds, 1):
                svg = os.path.join(tmp, "p%d.svg" % i)
                if t.which("pdftocairo"):
                    t.run([t.which("pdftocairo"), "-svg", "-f", str(i), "-l", str(i), pdf, svg], timeout=60)
                elif t.which("dvisvgm"):
                    t.run([t.which("dvisvgm"), "--pdf", "--page=%d" % i, "--no-fonts", "-o", svg, pdf], timeout=60)
                if os.path.isfile(svg):
                    with open(svg, encoding="utf-8") as f:
                        got[cmd] = f.read()
            return got
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------- service

def service_paths(home):
    return {"systemd": os.path.join(home, ".config", "systemd", "user", UNIT),
            "launchd": os.path.join(home, "Library", "LaunchAgents", LAUNCHD_LABEL + ".plist"),
            "log": os.path.join(default_state_dir(home), "press.log")}


def _passthrough_env():
    return {k: os.environ[k] for k in ("TEXLOFT_PRESS_CONFIG", "TEXLOFT_PRESS_STATE", "TEXLOFT_PRESS_HOME")
            if os.environ.get(k)}


def install_service(home=None, mac=None, execute=True, script=None, run=None):
    """Write the user service for this OS and start it. Returns the lines to print."""
    home = home or press_home()
    mac = (sys.platform == "darwin") if mac is None else mac
    script = os.path.abspath(script or sys.argv[0])
    run = run or (lambda cmd: Tools().run(cmd, timeout=30)[0])
    paths = service_paths(home)
    done = []
    env = _passthrough_env()
    if mac:
        env["PATH"] = "/Library/TeX/texbin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
        os.makedirs(os.path.dirname(paths["log"]), exist_ok=True)
        plist = {"Label": LAUNCHD_LABEL, "ProgramArguments": [sys.executable, script, "run"], "RunAtLoad": True,
                 "KeepAlive": True, "StandardOutPath": paths["log"], "StandardErrorPath": paths["log"],
                 "EnvironmentVariables": env}
        os.makedirs(os.path.dirname(paths["launchd"]), exist_ok=True)
        with open(paths["launchd"], "wb") as f:
            plistlib.dump(plist, f)
        done.append("Wrote %s" % paths["launchd"])
        if execute:
            uid = str(os.getuid())
            run(["launchctl", "bootout", "gui/%s/%s" % (uid, LAUNCHD_LABEL)])
            ok = run(["launchctl", "bootstrap", "gui/" + uid, paths["launchd"]]) == 0
            done.append("Started it with launchctl; it starts again when you log in." if ok else
                        "Couldn't start it. Run: launchctl load -w %s" % paths["launchd"])
    else:
        lines = ["[Unit]", "Description=Texloft press", "After=network-online.target", "", "[Service]",
                 "ExecStart=%s %s run" % (sys.executable, script), "Restart=always", "RestartSec=10",
                 "Environment=PYTHONUNBUFFERED=1"]
        lines += ["Environment=%s=%s" % (k, v) for k, v in sorted(env.items())]
        lines += ["", "[Install]", "WantedBy=default.target", ""]
        os.makedirs(os.path.dirname(paths["systemd"]), exist_ok=True)
        with open(paths["systemd"], "w") as f:
            f.write("\n".join(lines))
        done.append("Wrote %s" % paths["systemd"])
        if execute:
            run(["systemctl", "--user", "daemon-reload"])
            ok = run(["systemctl", "--user", "enable", "--now", UNIT]) == 0
            done.append("Enabled and started %s; it starts again when you log in." % UNIT if ok else
                        "Couldn't start it. Run: systemctl --user enable --now %s" % UNIT)
        done.append("To keep it running after you log out, run: loginctl enable-linger $USER")
    return done


def uninstall_service(home=None, mac=None, execute=True, run=None):
    home = home or press_home()
    mac = (sys.platform == "darwin") if mac is None else mac
    run = run or (lambda cmd: Tools().run(cmd, timeout=30)[0])
    paths = service_paths(home)
    done = []
    if mac:
        if execute:
            run(["launchctl", "bootout", "gui/%d/%s" % (os.getuid(), LAUNCHD_LABEL)])
        if os.path.exists(paths["launchd"]):
            os.unlink(paths["launchd"])
            done.append("Removed %s" % paths["launchd"])
    else:
        if execute:
            run(["systemctl", "--user", "disable", "--now", UNIT])
        if os.path.exists(paths["systemd"]):
            os.unlink(paths["systemd"])
            done.append("Removed %s" % paths["systemd"])
            if execute:
                run(["systemctl", "--user", "daemon-reload"])
    return done or ["Nothing to remove."]


# ---------------------------------------------------------------------------- command line

def _load_config():
    cfg = load_json(config_file(), None)
    if not cfg or not cfg.get("server") or not cfg.get("token"):
        print("Not set up yet. Run: texloft-press login <server> --key txk_...", file=sys.stderr)
        return None
    return cfg


def main(argv=None):
    ap = argparse.ArgumentParser(prog="texloft-press", description="Texloft press. Every draft finds its shelf.")
    ap.add_argument("--version", action="version", version="texloft-press " + VERSION)
    sub = ap.add_subparsers(dest="cmd")
    lg = sub.add_parser("login", help="save the server address and this computer's key")
    lg.add_argument("server")
    lg.add_argument("--key", required=True)
    sub.add_parser("run", help="wait for the server's commands, scan, watch and build")
    sub.add_parser("scan", help="scan now and exit")
    sub.add_parser("status", help="show the setup, the server and the TeX here")
    sub.add_parser("install-service", help="start the press at login (no sudo)")
    sub.add_parser("uninstall-service", help="remove that service")
    a = ap.parse_args(argv)
    if not a.cmd:
        ap.print_help()
        return 0
    if a.cmd == "login":
        server = a.server if "://" in a.server else "http://" + a.server
        press = Press(server, a.key)
        try:
            got = press.hello()
        except (ApiError, urllib.error.URLError, OSError) as e:
            print("Couldn't sign in to %s: %s" % (server, e), file=sys.stderr)
            return 1
        save_json(config_file(), {"server": server.rstrip("/"), "token": a.key, "computer": got.get("name")}, 0o600)
        print("Signed in as the computer '%s'. Saved %s (only you can read it)." % (got.get("name"), config_file()))
        print("Next: texloft-press install-service   (or: texloft-press run)")
        return 0
    if a.cmd == "install-service":
        for line in install_service():
            print(line)
        return 0
    if a.cmd == "uninstall-service":
        for line in uninstall_service():
            print(line)
        return 0
    cfg = _load_config()
    if cfg is None:
        return 1
    press = Press(cfg["server"], cfg["token"])
    if a.cmd == "run":
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: press.stop_event.set())
        press.run_forever()
        return 0
    if a.cmd == "scan":
        try:
            press.hello()
            counts = press.scan("cli")
        except Exception as e:  # noqa: BLE001
            print("Scan failed: %s" % e, file=sys.stderr)
            return 1
        if counts is None:
            print("A scan is already running.")
            return 0
        print("Scanned %(folders)d folders and %(tex_files)d .tex files in %(seconds).1f s: %(versions)d versions, "
              "%(added)d new, %(changed)d changed, %(removed)d gone." % counts)
        return 0
    if a.cmd == "status":
        tex = press.tools.tex()
        print("server:     %s" % cfg["server"])
        print("computer:   %s" % (cfg.get("computer") or "?"))
        last = press.state.get("last_scan")
        print("last scan:  %s" % (time.strftime("%Y-%m-%d %H:%M", time.localtime(last)) if last else "never"))
        print("versions:   %d" % len(press.state.get("versions", {})))
        print("TeX:        %s (%s)" % (tex.get("distribution") or "not found", ", ".join(tex["engines"]) or "no engines"))
        print("sandbox:    %s" % ("bwrap" if tex["sandbox"] else "none"))
        try:
            got = press.hello()
            print("server says: reachable; roots %s" % ", ".join(got.get("config", {}).get("roots") or ["~"]))
        except Exception as e:  # noqa: BLE001
            print("server says: unreachable (%s)" % e)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
