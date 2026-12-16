"""Read LaTeX sources: comments, dependencies, the file closure of a root, and what a document is about.

Pure functions, standard library only, Python 3.9 compatible (this file also ships inside the press).
Positions are kept: `strip_comments` blanks characters instead of removing them, so an offset in the stripped
text is the same offset in the original.
"""

import bisect
import os
import posixpath
import re
import unicodedata

# ---------------------------------------------------------------------------- comments and verbatim

VERBATIM_ENVS = {
    "verbatim", "verbatim*", "Verbatim", "Verbatim*", "BVerbatim", "LVerbatim", "SaveVerbatim", "VerbatimOut",
    "lstlisting", "minted", "comment", "filecontents", "filecontents*", "spverbatim", "boxedverbatim", "tcblisting",
    "luacode", "luacode*", "pycode", "pyblock", "sagesilent", "sageblock", "asy", "asydef", "gnuplot", "dot2tex",
}
_SCAN = re.compile(
    r"\\(?:verb\*?|Verb\*?)(?![A-Za-z@])"
    r"|\\(?:lstinline|mintinline|mint)(?![A-Za-z@])"
    r"|\\(?:url|path)\s*\{"
    r"|\\begin\s*\{([^{}\n]*)\}"
    r"|\\iffalse(?![A-Za-z@])"
    r"|\\[^A-Za-z@]"
    r"|%")
_COND = re.compile(r"\\(?:if(?!f(?![A-Za-z@])|thenelse)[A-Za-z@]*|fi(?![A-Za-z@])|else(?![A-Za-z@])|or(?![A-Za-z@]))|\\[^A-Za-z@]|%")
_EXCLUDED = re.compile(r"\\excludecomment\s*\{([^{}]+)\}")


def _blank(s):
    return " " * len(s)


def strip_comments(text):
    """Same text with comments, `\\iffalse` blocks, `\\verb` and verbatim-like bodies blanked (same length, same lines)."""
    envs = VERBATIM_ENVS | {m.group(1).strip() for m in _EXCLUDED.finditer(text)}
    out = []
    state = {"env": None, "iff": 0}
    for line in text.split("\n"):
        out.append(_strip_line(line, state, envs))
    return "\n".join(out)


def _strip_line(line, st, envs):
    parts = []
    i, n = 0, len(line)
    while i < n:
        if st["env"]:
            end = "\\end{%s}" % st["env"]
            k = line.find(end, i)
            if k < 0:
                parts.append(_blank(line[i:]))
                return "".join(parts)
            parts.append(_blank(line[i:k]) + end)
            i = k + len(end)
            st["env"] = None
            continue
        if st["iff"]:
            m = _COND.search(line, i)
            if not m:
                parts.append(_blank(line[i:]))
                return "".join(parts)
            tok = m.group(0)
            parts.append(_blank(line[i:m.end()]))
            i = m.end()
            if tok == "%":
                parts.append(_blank(line[i:]))
                return "".join(parts)
            if tok == "\\fi":
                st["iff"] -= 1
            elif tok in ("\\else", "\\or"):
                if st["iff"] == 1:
                    st["iff"] = 0
            elif tok.startswith("\\if"):
                st["iff"] += 1
            continue
        m = _SCAN.search(line, i)
        if not m:
            parts.append(line[i:])
            break
        parts.append(line[i:m.start()])
        tok = m.group(0)
        if tok == "%":
            parts.append(_blank(line[m.start():]))
            break
        if tok.startswith("\\verb") or tok.startswith("\\Verb"):
            j = m.end()
            if j < n:
                d = "}" if line[j] == "{" else line[j]
                k = line.find(d, j + 1)
                j = n if k < 0 else k + 1
            parts.append(_blank(line[m.start():j]))
            i = j
        elif tok in ("\\lstinline", "\\mintinline", "\\mint"):
            j = m.end()
            if j < n and line[j] == "[":
                k = line.find("]", j)
                j = n if k < 0 else k + 1
            if tok != "\\lstinline" and j < n and line[j] == "{":
                k = line.find("}", j)
                j = n if k < 0 else k + 1
            if j < n:
                d = "}" if line[j] == "{" else line[j]
                k = line.find(d, j + 1)
                j = n if k < 0 else k + 1
            parts.append(_blank(line[m.start():j]))
            i = j
        elif tok.startswith("\\url") or tok.startswith("\\path"):
            k = line.find("}", m.end())
            j = n if k < 0 else k + 1
            parts.append(line[m.start():j])
            i = j
        elif tok.startswith("\\begin"):
            parts.append(tok)
            i = m.end()
            name = (m.group(1) or "").strip()
            if name in envs:
                st["env"] = name
        elif tok == "\\iffalse":
            parts.append(_blank(tok))
            st["iff"] = 1
            i = m.end()
        else:
            parts.append(tok)
            i = m.end()
    return "".join(parts)


# ---------------------------------------------------------------------------- magic comments

_MAGIC = re.compile(r"^\s*%\s*!\s*T[Ee]X\s+(TS-)?(\w+)\s*=\s*(.+?)\s*$", re.I)
_PROGRAMS = {"pdflatex": "pdflatex", "pdftex": "pdflatex", "latex": "pdflatex", "xelatex": "xelatex", "xetex": "xelatex",
             "lualatex": "lualatex", "luatex": "lualatex", "lualatexmk": "lualatex"}


def magic(text):
    """`% !TEX root = …` and `% !TEX program = …` from the first lines."""
    out = {"root": None, "program": None}
    for line in text.split("\n", 40)[:40]:
        m = _MAGIC.match(line)
        if not m:
            continue
        key, val = m.group(2).lower(), m.group(3)
        if key == "root" and out["root"] is None:
            out["root"] = val
        elif key == "program" and out["program"] is None:
            out["program"] = _PROGRAMS.get(val.lower().split()[0] if val.split() else "", val.lower())
    return out


_DOCCLASS = re.compile(r"\\document(?:class|style)(?![A-Za-z@])")
_BEGIN_DOC = re.compile(r"\\begin\s*\{document\}")


def is_root(text):
    s = strip_comments(text)
    return bool(_DOCCLASS.search(s) and _BEGIN_DOC.search(s))


# ---------------------------------------------------------------------------- argument reading

_BRACE = re.compile(r"[\\{}]")


def _group(s, i, limit=200000):
    """s[i] == "{": (inner text, index after the closing brace); unbalanced: (None, i)."""
    depth = 0
    stop = min(len(s), i + limit)
    for m in _BRACE.finditer(s, i, stop):
        c = m.group(0)
        if c == "\\":
            continue
        if c == "{":
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                return s[i + 1:m.start()], m.end()
    return None, i


def _bracket(s, i, close="]"):
    depth = 0
    j, n = i + 1, min(len(s), i + 20000)
    while j < n:
        c = s[j]
        if c == "\\":
            j += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        elif c == close and depth <= 0:
            return s[i + 1:j], j + 1
        elif c == "\n" and j + 1 < n and s[j + 1] == "\n":
            break
        j += 1
    return None, i


def _skip(s, i):
    """Skip spaces and at most one line break (a blank line ends a command's arguments)."""
    n = len(s)
    nl = False
    while i < n and s[i] in " \t\r\n":
        if s[i] == "\n":
            if nl:
                break
            nl = True
        i += 1
    return i


def _args(s, i, opt=2, mand=1, angle=False, star=False):
    """Read `*`, up to `opt` [..] (and <..> when `angle`) and `mand` {..} arguments starting at i."""
    opts, mands = [], []
    if star and i < len(s) and s[i] == "*":
        i += 1
    while len(mands) < mand:
        j = _skip(s, i)
        if j >= len(s):
            break
        c = s[j]
        if c == "[" and len(opts) < opt:
            o, k = _bracket(s, j)
            if o is None:
                break
            opts.append(o)
            i = k
        elif c == "<" and angle:
            o, k = _bracket(s, j, ">")
            if o is None:
                break
            i = k
        elif c == "{":
            g, k = _group(s, j)
            if g is None:
                break
            mands.append(g)
            i = k
        else:
            break
    return opts, mands, i


class _Lines(object):
    def __init__(self, text):
        self.starts = [0]
        k = text.find("\n")
        while k >= 0:
            self.starts.append(k + 1)
            k = text.find("\n", k + 1)

    def line(self, pos):
        return bisect.bisect_right(self.starts, pos)


# ---------------------------------------------------------------------------- dependencies

TEX_CMDS = {"input", "include", "subfile", "InputIfFileExists", "loadglsentries", "includestandalone"}
IMPORT_CMDS = {"import", "subimport", "inputfrom", "subinputfrom", "includefrom", "subincludefrom"}
FIGURE_CMDS = {"includegraphics", "includesvg", "includepdf", "epsfbox", "epsffile", "epsfig", "psfig"}
LISTING_CMDS = {"lstinputlisting", "inputminted", "verbatiminput", "VerbatimInput", "BVerbatimInput", "LVerbatimInput"}
DATA_CMDS = {"pgfplotstableread", "csvreader", "csvautotabular", "csvautobooktabular", "csvautolongtable", "DTLloaddb"}
FONT_CMDS = {"setmainfont", "setsansfont", "setmonofont", "setmathfont", "newfontfamily", "newfontface", "fontspec",
             "setCJKmainfont", "setCJKsansfont", "setCJKmonofont"}
BIB_CMDS = {"bibliography", "nobibliography", "addbibresource", "addglobalbib", "addsectionbib"}
THEME_CMDS = {"usetheme": "beamertheme", "usecolortheme": "beamercolortheme", "usefonttheme": "beamerfonttheme",
              "useinnertheme": "beamerinnertheme", "useoutertheme": "beameroutertheme"}
STYLE_CMDS = {"usepackage", "RequirePackage", "RequirePackageWithOptions"}
CLASS_CMDS = {"documentclass", "documentstyle", "LoadClass", "LoadClassWithOptions"}
_ALL = (TEX_CMDS | IMPORT_CMDS | FIGURE_CMDS | LISTING_CMDS | DATA_CMDS | FONT_CMDS | BIB_CMDS | set(THEME_CMDS)
        | STYLE_CMDS | CLASS_CMDS | {"bibliographystyle", "externaldocument", "externalcitedocument"})
_CMD = re.compile(r"\\(" + "|".join(sorted(_ALL, key=len, reverse=True)) + r")(?![A-Za-z@])"
                  r"|\\begin\s*\{overpic\}"
                  r"|\\addplot(?![A-Za-z@])")
_FONT_EXT = re.compile(r"\.(otf|ttf|ttc|pfb|woff2?)$", re.I)
_BARE_INPUT = re.compile(r"[ \t]+([^\s{}%\\]+)|([^\s{}%\\]+)")
_ADDPLOT = re.compile(r"\b(table|file)\s*(\[[^\]]*\])?\s*\{")


def _split_list(raw):
    return [p.strip() for p in raw.split(",") if p.strip()]


def _keyval(opts):
    out = {}
    for part in _split_list(opts or ""):
        k, _, v = part.partition("=")
        out[k.strip()] = v.strip().strip("{}").strip()
    return out


def _deps_at(text):
    """Dependencies with their positions in `text`: [{kind, command, raw, line, options, pos, end, dir?}]."""
    s = strip_comments(text)
    lines = _Lines(s)
    out = []

    def add(kind, cmd, raw, pos, end, options="", **extra):
        raw = raw.strip().strip('"').strip()
        if not raw or "#" in raw:
            return
        d = {"kind": kind, "command": cmd, "raw": raw, "line": lines.line(pos), "options": options or "",
             "pos": pos, "end": end}
        d.update(extra)
        out.append(d)

    for m in _CMD.finditer(s):
        pos = m.start()
        name = m.group(1)
        tok = m.group(0)
        if name is None and tok.startswith("\\begin"):
            opts, mands, end = _args(s, m.end(), opt=1, mand=1)
            if mands:
                add("figure", "overpic", mands[0], pos, end, opts[0] if opts else "")
            continue
        if name is None:
            _addplot(s, m.end(), pos, add)
            continue
        cmd = "\\" + name
        if name == "input":
            j = m.end()
            if j < len(s) and s[j] == "{":
                _o, mands, end = _args(s, j, opt=0)
                if mands and not mands[0].startswith("|"):
                    add("tex", cmd, mands[0], pos, end)
            else:
                b = _BARE_INPUT.match(s, j)
                if b:
                    add("tex", cmd, b.group(1) or b.group(2), pos, b.end())
        elif name in TEX_CMDS:
            opts, mands, end = _args(s, m.end(), opt=1, mand=3 if name == "InputIfFileExists" else 1, star=True)
            if mands:
                add("tex", cmd, mands[0], pos, end, opts[0] if opts else "")
        elif name in IMPORT_CMDS:
            _o, mands, end = _args(s, m.end(), opt=0, mand=2, star=True)
            if len(mands) == 2:
                d = mands[0].strip()
                if d and not d.endswith("/"):
                    d += "/"
                add("tex", cmd, d + mands[1].strip(), pos, end, dir=d, file=mands[1].strip())
        elif name in FIGURE_CMDS:
            opts, mands, end = _args(s, m.end(), opt=2, mand=1, star=True)
            if not mands:
                continue
            raw = mands[0]
            if name in ("epsfig", "psfig"):
                kv = _keyval(raw)
                raw = kv.get("file") or kv.get("figure") or ""
            add("figure", cmd, raw, pos, end, opts[0] if opts else "")
        elif name in LISTING_CMDS:
            opts, mands, end = _args(s, m.end(), opt=1, mand=2 if name == "inputminted" else 1, star=True)
            if mands:
                add("listing", cmd, mands[-1], pos, end, opts[0] if opts else "")
        elif name in DATA_CMDS:
            opts, mands, end = _args(s, m.end(), opt=1, mand=2 if name == "DTLloaddb" else 1, star=True)
            if mands:
                add("data", cmd, mands[-1], pos, end, opts[0] if opts else "")
        elif name in FONT_CMDS:
            j = m.end()
            if name in ("newfontfamily", "newfontface"):
                c = re.match(r"\s*(\\[A-Za-z@]+|\{\\[A-Za-z@]+\})", s[j:j + 200])
                if not c:
                    continue
                j += c.end()
            opts, mands, end = _args(s, j, opt=1, mand=1)
            if not mands:
                continue
            after, _m, end2 = _args(s, end, opt=1, mand=0)
            kv = _keyval(",".join(opts + after))
            fname = kv.get("UprightFont", "*").replace("*", mands[0].strip())
            fname += kv.get("Extension", "")
            if "Path" in kv or _FONT_EXT.search(fname):
                add("font", cmd, kv.get("Path", "") + fname, pos, max(end, end2), ",".join(opts + after))
        elif name in BIB_CMDS:
            opts, mands, end = _args(s, m.end(), opt=1, mand=1)
            if not mands:
                continue
            kv = _keyval(opts[0] if opts else "")
            if kv.get("location") == "remote":
                continue
            items = _split_list(mands[0]) if name in ("bibliography", "nobibliography") else [mands[0]]
            for item in items:
                if "://" not in item:
                    add("bib", cmd, item, pos, end, opts[0] if opts else "")
        elif name == "bibliographystyle":
            _o, mands, end = _args(s, m.end(), opt=0)
            if mands:
                add("bst", cmd, mands[0], pos, end)
        elif name in THEME_CMDS:
            opts, mands, end = _args(s, m.end(), opt=1)
            for item in _split_list(mands[0]) if mands else []:
                add("style", cmd, item, pos, end, opts[0] if opts else "", file=THEME_CMDS[name] + item + ".sty")
        elif name in STYLE_CMDS or name in CLASS_CMDS:
            opts, mands, end = _args(s, m.end(), opt=1)
            if not mands:
                continue
            kind = "class" if name in CLASS_CMDS else "style"
            for item in _split_list(mands[0]):
                add(kind, cmd, item, pos, end, opts[0] if opts else "")
        elif name in ("externaldocument", "externalcitedocument"):
            opts, mands, end = _args(s, m.end(), opt=1)
            if mands:
                add("other", cmd, mands[0], pos, end, opts[0] if opts else "")
    out.sort(key=lambda d: d["pos"])
    return out


def _addplot(s, start, pos, add):
    """`\\addplot … table {file}` and `\\addplot file {file}` in pgfplots (up to the closing `;`)."""
    stop = s.find(";", start, start + 4000)
    m = _ADDPLOT.search(s, start, stop if stop >= 0 else min(len(s), start + 4000))
    if not m:
        return
    g, end = _group(s, m.end() - 1)
    if g and re.match(r"^\s*[^\s\\{}=]+\s*$", g):
        add("data", "\\addplot " + m.group(1), g, pos, end, (m.group(2) or "").strip("[]"))


def deps(text):
    """Every file the text asks for: [{kind, command, raw, line, options}] in order."""
    keep = ("kind", "command", "raw", "line", "options")
    return [{k: d[k] for k in keep} for d in _deps_at(text)]


_GPATH = re.compile(r"\\graphicspath(?![A-Za-z@])")


def graphics_paths(text):
    s = strip_comments(text)
    out = []
    for m in _GPATH.finditer(s):
        _o, mands, _e = _args(s, m.end(), opt=0)
        if not mands:
            continue
        inner = mands[0].strip()
        if "{" not in inner:
            parts = [inner]
        else:
            parts = []
            i = 0
            while True:
                k = inner.find("{", i)
                if k < 0:
                    break
                g, i = _group(inner, k)
                if g is None:
                    break
                parts.append(g.strip())
        for p in parts:
            if p and p not in out:
                out.append(p)
    return out


# ---------------------------------------------------------------------------- engines and extensions

FONTSPEC_PKGS = {"fontspec", "unicode-math", "polyglossia", "xecjk", "xeCJK", "xltxtra", "xunicode", "mathspec",
                 "realscripts", "xgreek", "bidi", "xepersian", "ctex", "xeCJKfntef"}
LUA_PKGS = {"luacode", "luatexbase", "luaotfload", "luatextra", "lua-visual-debug", "luacolor", "lualatex-math",
            "luamplib", "pyluatex", "lua-ul", "luatexja", "luatexja-fontspec", "luapackageloader", "chickenize"}
XE_CLASSES = {"ctexart", "ctexrep", "ctexbook", "ctexbeamer", "awesome-cv", "xepersian"}

PDF_EXTS = [".pdf", ".png", ".jpg", ".mps", ".jpeg", ".jbig2", ".jb2", ".PDF", ".PNG", ".JPG", ".JPEG", ".JBIG2", ".JB2", ".eps"]
XE_EXTS = [".pdf", ".PDF", ".eps", ".EPS", ".ps", ".PS", ".png", ".PNG", ".jpg", ".JPG", ".jpeg", ".JPEG", ".bmp", ".BMP", ".mps"]
IMAGE_EXTS = {".pdf", ".png", ".jpg", ".jpeg", ".eps", ".ps", ".svg", ".gif", ".tif", ".tiff", ".bmp", ".webp",
              ".mps", ".jbig2", ".jb2"}
TEXT_KINDS = ("root", "tex", "bib", "class", "style", "bst")
SYSTEM_INPUTS = {"glyphtounicode", "glyphtounicode-cmr", "epsf", "xy", "pictex", "tikz", "pgf", "texinfo", "mfpic",
                 "luatex85", "pdftexcmds", "ifpdf", "ifxetex", "ifluatex", "graphicx", "color", "mathabx", "picins",
                 "xypic", "url", "miniltx", "eplain", "amssym.def", "amssym", "manmac", "fontchart"}


def engine_of(texts, program=None):
    """pdflatex / xelatex / lualatex from the magic comment, else packages and \\directlua."""
    if program in ("pdflatex", "xelatex", "lualatex"):
        return program
    pkgs, classes, lua = set(), set(), False
    for t in texts:
        s = strip_comments(t)
        for d in _deps_at(t):
            if d["kind"] == "style":
                pkgs.add(d["raw"])
            elif d["kind"] == "class":
                classes.add(d["raw"])
        if "\\directlua" in s or "\\luaexec" in s or "\\begin{luacode" in t:
            lua = True
    if lua or pkgs & LUA_PKGS:
        return "lualatex"
    if pkgs & FONTSPEC_PKGS or classes & XE_CLASSES:
        return "xelatex"
    return "pdflatex"


# ---------------------------------------------------------------------------- closure

def _norm(p):
    return posixpath.normpath(p) if p.startswith("/") else os.path.normpath(p)


def closure(root_abs, *, read, exists, listdir, max_files=2000):
    """Every file a root pulls in. read(abs)->str|None, exists(abs)->bool and listdir(abs)->[names] are injected."""
    root_abs = _norm(root_abs)
    base_dir = os.path.dirname(root_abs)
    files = {}
    order = []
    listing = {}

    def names_in(d):
        if d not in listing:
            try:
                listing[d] = set(listdir(d) or ())
            except OSError:
                listing[d] = set()
        return listing[d]

    def present(p):
        d, n = os.path.split(p)
        if n in names_in(d):
            return True
        return bool(exists(p)) if not listing.get(d) else False

    def rel(p):
        return os.path.relpath(p, base_dir).replace(os.sep, "/")

    def record(abs_path, kind, state, by=None, path=None):
        key = abs_path if abs_path is not None else "?" + (path or "")
        f = files.get(key)
        if f is None:
            if len(order) >= max_files:
                return None
            f = {"path": path or rel(abs_path), "abs": abs_path, "kind": kind, "state": state, "used_by": []}
            files[key] = f
            order.append(key)
        if by and by not in f["used_by"]:
            f["used_by"].append(by)
        return f

    record(root_abs, "root", "used")
    texts = {}
    queue = [(root_abs, base_dir)]
    seen = {root_abs}
    figures = []
    gpaths = []
    program = None
    while queue:
        cur, base = queue.pop(0)
        text = read(cur)
        if text is None:
            continue
        texts[cur] = text
        if cur == root_abs:
            program = magic(text)["program"]
        cur_rel = rel(cur)
        is_code = cur.endswith((".sty", ".cls"))
        for g in graphics_paths(text):
            gp = _norm(os.path.join(base, g))
            if gp not in gpaths:
                gpaths.append(gp)
        for d in _deps_at(text):
            raw, kind, cmd = d["raw"], d["kind"], d["command"]
            by = {"path": cur_rel, "line": d["line"], "command": cmd}
            if "\\" in raw:
                if not is_code:
                    record(None, kind, "unresolved", by, path=raw)
                continue
            if kind == "figure":
                figures.append((d, base, by))
                continue
            if kind == "tex":
                new_base = base
                if "dir" in d:
                    top = base_dir if cmd in ("\\import", "\\inputfrom", "\\includefrom") else base
                    new_base = _norm(os.path.join(top, d["dir"]))
                    names = _tex_names(d["file"], cmd)
                    cands = [_norm(os.path.join(new_base, n)) for n in names]
                else:
                    names = _tex_names(raw, cmd)
                    cands = [_norm(os.path.join(b, n)) for b in _uniq([base, os.path.dirname(cur)]) for n in names]
                hit = next((c for c in cands if present(c)), None)
                if hit:
                    record(hit, "tex", "used", by)
                    if hit not in seen and _texty(hit):
                        seen.add(hit)
                        queue.append((hit, new_base))
                elif not is_code and raw not in SYSTEM_INPUTS and os.path.splitext(raw)[0] not in SYSTEM_INPUTS:
                    record(cands[0], "tex", "missing", by)
                continue
            if kind in ("style", "class", "bst"):
                fname = d.get("file") or (raw if raw.endswith(_KIND_EXT[kind]) else raw + _KIND_EXT[kind])
                cands = [_norm(os.path.join(b, fname)) for b in _uniq([base, base_dir])]
                hit = next((c for c in cands if present(c)), None)
                if hit:
                    record(hit, kind, "used", by)
                    if kind != "bst" and hit not in seen:
                        seen.add(hit)
                        queue.append((hit, base))
                continue
            if kind == "bib":
                names = [raw] if raw.endswith(".bib") else [raw + ".bib", raw]
                cands = [_norm(os.path.join(b, n)) for b in _uniq([base, base_dir]) for n in names]
                hit = next((c for c in cands if present(c)), None)
                if hit or not is_code:
                    record(hit or cands[0], "bib", "used" if hit else "missing", by)
                continue
            if kind == "other":
                p = _norm(os.path.join(base, raw if os.path.splitext(raw)[1] else raw + ".tex"))
                record(p, "other", "used" if present(p) else "missing", by)
                continue
            cands = [_norm(os.path.join(b, raw)) for b in _uniq([base, os.path.dirname(cur)])]
            hit = next((c for c in cands if present(c)), None)
            if hit or not is_code:
                record(hit or cands[0], kind, "used" if hit else "missing", by)

    engine = engine_of(texts.values(), program)
    exts = XE_EXTS if engine == "xelatex" else PDF_EXTS
    for d, base, by in figures:
        raw, cmd = d["raw"], d["command"]
        if cmd == "\\includesvg":
            names = [raw] if raw.lower().endswith(".svg") else [raw + ".svg"]
        elif cmd == "\\includepdf":
            names = [raw] if raw.lower().endswith(".pdf") else [raw + ".pdf", raw]
        elif os.path.splitext(raw)[1].lower() in IMAGE_EXTS:
            names = [raw]
        else:
            names = [raw + e for e in exts] + [raw]
        dirs = _uniq([base] + gpaths)
        hit = None
        for n in names:
            for dd in dirs:
                c = _norm(os.path.join(dd, n))
                if present(c):
                    hit = c
                    break
            if hit:
                break
        record(hit or _norm(os.path.join(base, raw)), "figure", "used" if hit else "missing", by)
    return {"dir": base_dir, "root": os.path.basename(root_abs), "files": [files[k] for k in order],
            "engine": engine, "graphics_paths": gpaths}


_KIND_EXT = {"style": ".sty", "class": ".cls", "bst": ".bst"}


def _tex_names(raw, cmd):
    if cmd in ("\\include", "\\includefrom", "\\subincludefrom"):
        return [raw if raw.endswith(".tex") else raw + ".tex"]
    ext = os.path.splitext(raw)[1]
    if ext in (".tex", ".ltx"):
        return [raw]
    return [raw + ".tex", raw]


def _texty(p):
    return os.path.splitext(p)[1].lower() not in IMAGE_EXTS | {".csv", ".dat", ".txt"}


def _uniq(xs):
    out = []
    for x in xs:
        if x not in out:
            out.append(x)
    return out


# ---------------------------------------------------------------------------- reading a document in order

def _resolve_key(texts, raw, d, cur, base):
    """The key in `texts` that an \\input-like dependency points at, or None (keys are paths relative to the root's folder)."""
    if "\\" in raw:
        return None, base
    if "dir" in d:
        top = "" if d["command"] in ("\\import", "\\inputfrom", "\\includefrom") else base
        nb = posixpath.normpath(posixpath.join(top, d["dir"])) if (top or d["dir"]) else ""
        nb = "" if nb == "." else nb
        names = _tex_names(d["file"], d["command"])
        cands = [posixpath.normpath(posixpath.join(nb, n)) for n in names]
        new_base = nb
    else:
        names = _tex_names(raw, d["command"])
        cands = [posixpath.normpath(posixpath.join(b, n)) for b in _uniq([base, posixpath.dirname(cur)]) for n in names]
        new_base = base
    for c in cands:
        if c in texts:
            return c, new_base
    return None, base


_BODY = re.compile(r"\\begin\s*\{document\}(.*?)(?:\\end\s*\{document\}|\Z)", re.S)


def _pieces(texts, root, stripped=True, _seen=None, _base=""):
    """Yield (path, first line, text) in reading order, following \\input, \\include, \\subfile and \\import."""
    seen = _seen if _seen is not None else set()
    if root in seen or root not in texts:
        return
    seen.add(root)
    raw = texts[root]
    s = strip_comments(raw) if stripped else raw
    prev = 0
    for d in _deps_at(raw):
        if d["kind"] != "tex" or d["command"] in ("\\includestandalone", "\\loadglsentries"):
            continue
        key, nb = _resolve_key(texts, d["raw"], d, root, _base)
        if key is None or key in seen:
            continue
        yield root, raw.count("\n", 0, prev) + 1, s[prev:d["pos"]]
        if d["command"] == "\\subfile":
            sub = texts[key]
            m = _BODY.search(strip_comments(sub))
            if m:
                seen.add(key)
                body = (strip_comments(sub) if stripped else sub)[m.start(1):m.end(1)]
                yield key, sub.count("\n", 0, m.start(1)) + 1, body
            else:
                for piece in _pieces(texts, key, stripped, seen, nb):
                    yield piece
        else:
            for piece in _pieces(texts, key, stripped, seen, nb):
                yield piece
        prev = d["end"]
    yield root, raw.count("\n", 0, prev) + 1, s[prev:]


def flatten(texts, root):
    """The document as one text with \\input/\\include/\\subfile/\\import expanded (comments kept), for diffs."""
    return _join(_pieces(texts, root, stripped=False))


def _join(pieces):
    out = []
    for _p, _l, t in pieces:
        if out and not out[-1].endswith("\n") and t and not t.startswith("\n"):
            out.append("\n")
        out.append(t)
    return "".join(out)


# ---------------------------------------------------------------------------- plain text

_ACCENTS = {"'": "\u0301", "`": "\u0300", "^": "\u0302", '"': "\u0308", "~": "\u0303", "=": "\u0304", ".": "\u0307",
            "u": "\u0306", "v": "\u030c", "H": "\u030b", "c": "\u0327", "k": "\u0328", "r": "\u030a", "d": "\u0323", "b": "\u0331"}
_LETTERS = {"ss": "ß", "o": "ø", "O": "Ø", "ae": "æ", "AE": "Æ", "oe": "œ", "OE": "Œ", "aa": "å", "AA": "Å", "l": "ł",
            "L": "Ł", "i": "ı", "j": "ȷ", "LaTeX": "LaTeX", "LaTeXe": "LaTeX2e", "TeX": "TeX", "BibTeX": "BibTeX", "XeLaTeX": "XeLaTeX",
            "LuaLaTeX": "LuaLaTeX", "XeTeX": "XeTeX", "LuaTeX": "LuaTeX", "ldots": "…", "dots": "…", "textellipsis": "…",
            "textendash": "–", "textemdash": "—", "S": "§", "P": "¶", "dag": "†", "ddag": "‡", "copyright": "©",
            "textregistered": "®", "texttrademark": "™", "pounds": "£", "euro": "€", "textbackslash": "\\", "textbar": "|",
            "textless": "<", "textgreater": ">", "textasciitilde": "~", "textasciicircum": "^", "textbullet": "•",
            "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε", "theta": "θ",
            "lambda": "λ", "mu": "μ", "pi": "π", "sigma": "σ", "tau": "τ", "phi": "φ", "varphi": "φ", "omega": "ω",
            "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Pi": "Π", "Sigma": "Σ", "Phi": "Φ", "Omega": "Ω",
            "chi": "χ", "psi": "ψ", "rho": "ρ", "eta": "η", "zeta": "ζ", "kappa": "κ", "nu": "ν", "xi": "ξ",
            "infty": "∞", "times": "×", "pm": "±", "leq": "≤", "geq": "≥", "le": "≤", "ge": "≥", "neq": "≠",
            "approx": "≈", "to": "→", "rightarrow": "→", "leftarrow": "←", "cdot": "·", "sim": "∼", "ell": "ℓ",
            "quad": " ", "qquad": " ", "and": ",", "AND": ",", "newline": " ", "linebreak": " ", "par": " "}
_DROP_ARG = {"thanks", "footnote", "footnotemark", "label", "cite", "citep", "citet", "ref", "eqref", "inst", "IEEEauthorrefmark",
             "orcidlink", "orcid", "corref", "fnref", "tnoteref", "affiliation", "email", "url", "vspace", "hspace",
             "vskip", "hskip", "titlenote", "affil", "address", "authornote", "ead", "thanksref", "pdfbookmark",
             "texorpdfstring@first", "phantom", "hphantom", "vphantom", "index", "nocite", "includegraphics", "rule",
             "color", "fontsize", "setlength", "markboth", "markright", "icon", "faIcon", "ding"}
_SIMPLE_CMD = re.compile(r"\\([A-Za-z@]+)\*?|\\(.)")


def detex(s):
    """A title or heading as readable text."""
    if not s:
        return ""
    s = strip_comments(s)
    s = re.sub(r"\\texorpdfstring\s*\{((?:[^{}]|\{[^{}]*\})*)\}\s*\{((?:[^{}]|\{[^{}]*\})*)\}", r"\2", s)
    s = _drop_args(s)
    s = re.sub(r"\\href\s*\{[^{}]*\}", "", s)
    s = re.sub(r"\\textcolor\s*\{[^{}]*\}", "", s)
    s = re.sub(r"\\(?:\\|newline|linebreak)(?:\[[^\]]*\])?", " ", s)

    def accent(m):
        mark = _ACCENTS[m.group(1)]
        ch = m.group(2) or m.group(3) or ""
        if ch in ("i", "\\i"):
            ch = "i"
        return unicodedata.normalize("NFC", ch.lstrip("\\") + mark) if ch else ""
    s = re.sub(r"\\(['`^\"~=.])\s*(?:\{\\?([A-Za-z])\}|(\\?[A-Za-z]))", accent, s)
    s = re.sub(r"\\([uvHckrdb])\s*(?:\{\\?([A-Za-z])\}|\s+(\\?[A-Za-z]))", accent, s)
    s = re.sub(r"\$\$?(.*?)\$\$?", lambda m: re.sub(r"[_^{}]", "", m.group(1)), s, flags=re.S)
    s = s.replace("\\(", "").replace("\\)", "")
    s = s.replace("---", "—").replace("--", "–").replace("``", "“").replace("''", "”").replace("`", "‘")
    s = re.sub(r"(?<!\\)~", " ", s)

    def cmd(m):
        if m.group(1) is not None:
            return _LETTERS.get(m.group(1), "")
        c = m.group(2)
        return {"&": "&", "%": "%", "$": "$", "#": "#", "_": "_", "{": "{", "}": "}", ",": " ", ";": " ", ":": " ",
                "!": "", " ": " ", "-": "", "/": ""}.get(c, c)
    s = _SIMPLE_CMD.sub(cmd, s)
    s = re.sub(r"(?<!\\)[{}]", "", s)
    return re.sub(r"\s+", " ", s).strip(" ,;")


def _drop_args(s):
    """Remove commands whose arguments aren't readable text (\\thanks{…}, \\label{…}, …) with their arguments."""
    pat = re.compile(r"\\(" + "|".join(sorted(_DROP_ARG, key=len, reverse=True)) + r")(?![A-Za-z@])\*?")
    out, i = [], 0
    for m in pat.finditer(s):
        if m.start() < i:
            continue
        out.append(s[i:m.start()])
        _o, _m, end = _args(s, m.end(), opt=2, mand=1 if m.group(1) not in ("footnotemark",) else 0)
        if m.group(1) == "rule" and end < len(s):
            _o, _m, end = _args(s, end, opt=0, mand=1)
        i = end
    out.append(s[i:])
    return "".join(out)


_MATH_ENVS = ("equation", "align", "gather", "multline", "eqnarray", "displaymath", "math", "flalign", "alignat",
              "dmath", "dgroup", "IEEEeqnarray", "subequations")
_SKIP_ENVS = ("tikzpicture", "pgfpicture", "pspicture", "thebibliography", "picture", "axis", "forest", "circuitikz",
              "filecontents", "lstlisting", "verbatim", "minted", "algorithmic", "algorithm2e")
_NOARG_TEXT = {"textbf", "textit", "emph", "textsc", "texttt", "textsf", "textrm", "underline", "textup", "textsl",
               "mbox", "hbox", "text", "uline", "hl", "textmd", "textnormal", "caption", "section", "subsection",
               "subsubsection", "chapter", "paragraph", "subparagraph", "part", "title", "item", "footnote",
               "frametitle", "framesubtitle", "enquote", "q", "textquote", "small", "large", "Large", "huge"}


def _plain(s):
    s = re.sub(r"\$\$.*?\$\$|\\\[.*?\\\]|\\\(.*?\\\)|(?<!\\)\$(?:[^$\\]|\\.)*\$", " ", s, flags=re.S)
    envs = "|".join(re.escape(e) for e in _MATH_ENVS + _SKIP_ENVS)
    s = re.sub(r"\\begin\s*\{(" + envs + r")\*?\}.*?\\end\s*\{\1\*?\}", " ", s, flags=re.S)
    s = re.sub(r"\\begin\s*\{[^{}]*\}(\s*\[[^\]]*\])?(\s*\{[^{}]*\})?|\\end\s*\{[^{}]*\}", " ", s)
    s = _drop_args(s)
    s = re.sub(r"\\(?:href)\s*\{[^{}]*\}", "", s)
    s = re.sub(r"\\(?:[a-z]*ref|[A-Za-z]*cite[a-z]*|label|input|include|bibliography(?:style)?|usepackage|documentclass|"
               r"newcommand|renewcommand|providecommand|def|setcounter|addtocounter|newenvironment|graphicspath|"
               r"usetikzlibrary|pgfplotsset|hypersetup|lstset|geometry|pagestyle|thispagestyle|newpage|clearpage)"
               r"(?![A-Za-z@])\*?(\s*\[[^\]]*\])*(\s*\{(?:[^{}]|\{[^{}]*\})*\})*", " ", s)
    s = re.sub(r"\\(?:\\|newline|linebreak)(?:\[[^\]]*\])?", "\n", s)
    s = re.sub(r"\\(['`^\"~=.uvHckrdb])\s*\{?\\?([A-Za-z])\}?",
               lambda m: unicodedata.normalize("NFC", m.group(2) + _ACCENTS[m.group(1)]), s)
    s = re.sub(r"\\([A-Za-z@]+)\*?(\s*\[[^\]]*\])?", lambda m: _LETTERS.get(m.group(1), " "), s)
    s = re.sub(r"\\[^A-Za-z@]", " ", s)
    s = s.replace("~", " ").replace("{", "").replace("}", "").replace("&", " ")
    s = s.replace("---", "—").replace("--", "–").replace("``", "“").replace("''", "”")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in s.split("\n")]
    out = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def body_text(texts, root):
    """Plain prose of the document body: commands and maths dropped (for matching and word counts)."""
    s = _join(_pieces(texts, root, stripped=True))
    m = _BODY.search(s)
    return _plain(m.group(1) if m else s)


# ---------------------------------------------------------------------------- what a document is

_SECTIONS = {"part": 0, "chapter": 1, "section": 2, "subsection": 3, "subsubsection": 4, "paragraph": 5, "subparagraph": 6,
             "addpart": 0, "addchap": 1, "addsec": 2, "cvsection": 2, "cvsubsection": 3}
_SECT = re.compile(r"\\(" + "|".join(sorted(_SECTIONS, key=len, reverse=True)) + r")(?![A-Za-z@])(\*?)"
                   r"|\\begin\s*\{frame\}|\\frame(?![A-Za-z@])|\\appendix(?![A-Za-z@])")
_CITE = re.compile(r"\\(?:[A-Za-z]*cite[A-Za-z]*|nocite|citeauthor|citeyear)(?![A-Za-z@])\*?")
_REF = re.compile(r"\\(?:ref|eqref|pageref|autoref|Autoref|cref|Cref|vref|Vref|nameref|cpageref|Cpageref|labelcref|"
                  r"subref|zcref|crefrange|Crefrange)(?![A-Za-z@])\*?")
_LABEL = re.compile(r"\\label(?![A-Za-z@])")
_TODO = re.compile(r"(?<![A-Za-z])(TODO|FIXME|XXX)(?![A-Za-z])|\\(?:todo|missingfigure)(?![A-Za-z@])")
_MACRO = re.compile(r"\\(?:newcommand|renewcommand|providecommand|DeclareMathOperator|NewDocumentCommand|"
                    r"RenewDocumentCommand|DeclareRobustCommand|newenvironment|renewenvironment|def|gdef|edef|xdef|"
                    r"let|DeclarePairedDelimiter|NewDocumentEnvironment)(?![A-Za-z@])")
_FIG_ENV = re.compile(r"\\begin\s*\{(figure\*?|wrapfigure|SCfigure|marginfigure|sidewaysfigure)\}")
_TAB_ENV = re.compile(r"\\begin\s*\{(table\*?|longtable|sidewaystable|wraptable|margintable|longtblr)\}")
_EQ = re.compile(r"\\begin\s*\{(equation|align|gather|multline|eqnarray|flalign|alignat|dmath|IEEEeqnarray)\*?\}"
                 r"|\\\[|(?<!\\)\$\$")

PAPER_CLASSES = re.compile(r"^(IEEEtran|IEEEconf|acmart|sig-alternate.*|acm_proc.*|llncs|elsarticle|revtex.*|svjour\d*|"
                           r"aastex.*|mnras|aa|jfm|imsart|amsart|jmlr|springer.*|sn-jnl|cas-(sc|dc)|wlscirep|pnas.*|"
                           r"achemso|copernicus|iopart|elsart|interact|tandfx?|lipics.*|eptcs|siamart.*|apa\d*)$", re.I)
PAPER_PKGS = re.compile(r"^(neurips.*|nips.*|icml\d*|iclr\d*.*|aaai\d*|cvpr|iccv|eccv|wacv|acl|naacl.*|emnlp.*|coling.*|"
                        r"colm\d*.*|tmlr|jmlr\d*e?|interspeech|spconf|ijcai\d*|kdd|sigconf|usenix.*|corl.*|rss|"
                        r"ieeeconf|ACL\d*)$", re.I)
RESUME_CLASSES = re.compile(r"(moderncv|altacv|awesome-cv|resume|^res$|curve|europecv|friggeri|twentysecondcv|"
                            r"deedy|developercv|simplecv|^cv$|cv$|^cv-|-cv)", re.I)
LETTER_CLASSES = re.compile(r"^(letter|scrlttr2|newlfm|lettre|dinbrief|isodoc|komaletter)$", re.I)
POSTER = re.compile(r"^(tikzposter|a0poster|baposter|sciposter|beamerposter|tcbposter|genericposter|gemini)$", re.I)
SLIDE_CLASSES = re.compile(r"^(beamer|powerdot|prosper|seminar|slides|ltx-talk|foils)$", re.I)
BOOKS = re.compile(r"^(book|memoir|scrbook|kaobook|tufte-book|octavo|amsbook|krantz|svmono|svmult)$", re.I)
REPORTS = re.compile(r"^(report|scrreprt|amsreport)$", re.I)
THESIS = re.compile(r"thesis|dissertation", re.I)
CV_SECTIONS = re.compile(r"^(education|experience|work experience|professional experience|skills|technical skills|"
                         r"projects|publications|awards|honors|employment|internships?|certifications?|languages|"
                         r"references|interests|achievements|activities|summary|profile|contact)$", re.I)


def info(texts, root):
    """Everything the library shows about a document. `texts` maps paths (relative to the root's folder) to text."""
    pieces = list(_pieces(texts, root))
    raw_root = texts.get(root, "")
    s_root = strip_comments(raw_root)
    out = {"title": "", "authors": [], "abstract": None, "document_class": None, "class_options": [], "engine": "pdflatex",
           "bib": "none", "packages": [], "outline": [], "words": 0, "sections": 0, "figures": 0, "tables": 0,
           "equations": 0, "citations": 0, "macros": 0, "cites": [], "labels": [], "refs": [], "todos": [], "icons": [],
           "kind_hint": "other", "boilerplate_hint": False}
    m = re.search(r"\\document(?:class|style)(?![A-Za-z@])", s_root)
    if m:
        opts, mands, _e = _args(s_root, m.end(), opt=1)
        if mands:
            out["document_class"] = mands[0].strip()
            out["class_options"] = _split_list(opts[0]) if opts else []
    used_texts = [texts[p] for p in texts if p.endswith((".tex", ".ltx", ".sty", ".cls")) or p == root]
    out["engine"] = engine_of(used_texts, magic(raw_root)["program"])

    pkgs, pkg_opts = [], {}
    for path, _l, chunk in pieces:
        for d in _deps_at(chunk):
            if d["command"] in ("\\usepackage", "\\RequirePackage") and d["raw"] not in pkgs:
                pkgs.append(d["raw"])
                pkg_opts[d["raw"]] = d["options"]
    out["packages"] = pkgs
    all_pkgs = set(pkgs)
    for t in used_texts:
        for d in _deps_at(t):
            if d["kind"] == "style":
                all_pkgs.add(d["raw"])

    joined = "".join(c for _p, _l, c in pieces)
    if "biblatex" in all_pkgs:
        backend = _keyval(pkg_opts.get("biblatex", "")).get("backend", "biber")
        out["bib"] = "bibtex" if backend.startswith("bibtex") else "biber"
    elif re.search(r"\\(?:no)?bibliography\s*\{", joined):
        out["bib"] = "bibtex"

    out["title"] = _title(joined, out["document_class"])
    out["authors"] = _authors(joined)
    out["abstract"] = _abstract(joined)

    cites, labels, refs, outline = [], [], [], []
    counters = {"part": 0, "chapter": 0, "section": 0, "subsection": 0, "subsubsection": 0}
    has_chapters = any(re.search(r"\\(chapter|addchap)\*?\s*[\[{]", c) for _p, _l, c in pieces)
    appendix = False
    figs = tabs = eqs = 0
    for path, first, chunk in pieces:
        lines = _Lines(chunk)

        def at(pos, first=first, lines=lines):
            return first + lines.line(pos) - 1
        for sm in _SECT.finditer(chunk):
            tok = sm.group(0)
            if tok.startswith("\\appendix"):
                appendix = True
                counters["chapter" if has_chapters else "section"] = 0
                continue
            if sm.group(1) is None:
                title = _frame_title(chunk, sm)
                if title:
                    outline.append({"level": 4, "title": title, "path": path, "line": at(sm.start()), "number": None})
                continue
            name, star = sm.group(1), sm.group(2)
            opts, mands, _e = _args(chunk, sm.end(), opt=1, mand=1)
            if not mands:
                continue
            title = detex(mands[0])
            if not title:
                continue
            level = _SECTIONS[name]
            number = None
            if not star and name in counters:
                number = _number(counters, name, has_chapters, appendix)
            outline.append({"level": level, "title": title, "path": path, "line": at(sm.start()), "number": number})
        for cm in _CITE.finditer(chunk):
            _o, mands, _e = _args(chunk, cm.end(), opt=2, mand=1)
            j = _e
            groups = list(mands)
            if cm.group(0).rstrip("*").endswith("cites"):
                while True:
                    _o2, more, j2 = _args(chunk, j, opt=2, mand=1)
                    if not more:
                        break
                    groups.extend(more)
                    j = j2
            for g in groups:
                for key in _split_list(g):
                    if "\\" not in key and "#" not in key:
                        cites.append({"key": key, "path": path, "line": at(cm.start())})
        for lm in _LABEL.finditer(chunk):
            _o, mands, _e = _args(chunk, lm.end(), opt=1, mand=1)
            if mands and "#" not in mands[0]:
                labels.append({"name": mands[0].strip(), "path": path, "line": at(lm.start())})
        for rm in _REF.finditer(chunk):
            _o, mands, _e = _args(chunk, rm.end(), opt=1, mand=2 if "range" in rm.group(0) else 1)
            for g in mands:
                for name in _split_list(g):
                    if "#" not in name and "\\" not in name:
                        refs.append({"name": name, "path": path, "line": at(rm.start())})
        figs += len(_FIG_ENV.findall(chunk))
        tabs += len(_TAB_ENV.findall(chunk))
        eqs += len(_EQ.findall(chunk))
    out["outline"] = outline
    out["cites"], out["labels"], out["refs"] = cites, labels, refs
    out["citations"] = len({c["key"] for c in cites if c["key"] != "*"})
    out["sections"] = sum(1 for o in outline if o["level"] <= 2)
    if not figs:
        figs = len([1 for _p, _l, c in pieces for d in _deps_at(c) if d["kind"] == "figure"])
    out["figures"], out["tables"], out["equations"] = figs, tabs, eqs
    out["macros"] = sum(len(_MACRO.findall(strip_comments(texts[p]))) for p in texts
                        if p.endswith((".tex", ".ltx")) or p == root)
    out["todos"] = _todos(texts, [p for p, _l, _c in pieces])
    out["icons"] = _icons(pieces, all_pkgs, out["document_class"] or "")
    text = body_text(texts, root)
    out["words"] = len(re.findall(r"[^\W_]+(?:['’-][^\W_]+)*", text))
    out["kind_hint"] = _kind(out, joined, all_pkgs, text)
    out["boilerplate_hint"] = _boilerplate(out, joined, text)
    return out


def _number(counters, name, has_chapters, appendix):
    order = ["chapter", "section", "subsection", "subsubsection"]
    if name == "part":
        counters["part"] += 1
        return _roman(counters["part"])
    if not has_chapters:
        order = order[1:]
    if name not in order:
        return None
    k = order.index(name)
    counters[name] += 1
    for lower in order[k + 1:]:
        counters[lower] = 0
    if k >= 3:
        return None
    parts = []
    for i, n in enumerate(order[:k + 1]):
        v = counters[n]
        parts.append(_alpha(v) if (i == 0 and appendix) else str(v))
    return ".".join(parts)


def _alpha(n):
    out = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out or "0"


def _roman(n):
    vals = [(10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]
    out = ""
    for v, r in vals:
        while n >= v:
            out += r
            n -= v
    return out


def _frame_title(chunk, m):
    tok = m.group(0)
    i = m.end()
    if tok.startswith("\\begin"):
        while True:
            j = _skip(chunk, i)
            if j < len(chunk) and chunk[j] in "<[":
                _o, k = _bracket(chunk, j, ">" if chunk[j] == "<" else "]")
                if _o is None:
                    break
                i = k
            else:
                break
        j = _skip(chunk, i)
        if j < len(chunk) and chunk[j] == "{":
            g, _k = _group(chunk, j)
            t = detex(g or "")
            if t:
                return t
        end = chunk.find("\\end{frame}", i)
        body = chunk[i:end if end >= 0 else i + 3000]
    else:
        j = _skip(chunk, i)
        while j < len(chunk) and chunk[j] in "<[":
            _o, k = _bracket(chunk, j, ">" if chunk[j] == "<" else "]")
            if _o is None:
                break
            j = _skip(chunk, k)
        if j >= len(chunk) or chunk[j] != "{":
            return ""
        body, _k = _group(chunk, j)
        body = body or ""
    ft = re.search(r"\\frametitle\s*(?:<[^>]*>)?\s*(?:\[[^\]]*\])?\s*\{", body)
    if ft:
        g, _k = _group(body, ft.end() - 1)
        return detex(g or "")
    return ""


def _first_cmd(s, name, opt=1):
    m = re.search(r"\\" + name + r"(?![A-Za-z@])\*?", s)
    if not m:
        return None
    _o, mands, _e = _args(s, m.end(), opt=opt, mand=1)
    return mands[0] if mands else None


def _title(s, cls):
    t = _first_cmd(s, "title")
    if t is not None:
        t = re.sub(r"\\(?:\\|newline)(?:\[[^\]]*\])?", " ", t)
        out = detex(t)
        if out:
            return out
    m = re.search(r"\\name\s*\{([^{}]*)\}\s*\{([^{}]*)\}", s)
    if m:
        return detex(m.group(1) + " " + m.group(2))
    n = _first_cmd(s, "name", opt=0)
    if n:
        return detex(n)
    m = _BODY.search(s)
    body = m.group(1) if m else s
    big = re.search(r"\\(?:Huge|huge|LARGE|Large)(?![A-Za-z@])\s*(?:\\(?:bfseries|textbf|scshape|sffamily)\s*)*\{?([^{}\\\n]{3,80})",
                    body[:4000])
    if big:
        t = detex(big.group(1))
        if t.endswith(":"):  # the title goes on after the line break
            more = re.match(r"\s*\\\\(?:\[[^\]]*\])?\s*([^{}\\\n]{3,120})", body[big.end():])
            t = t + " " + detex(more.group(1)) if more else t.rstrip(": ")
        return t
    return ""


_AUTHOR_JUNK = re.compile(r"\\(?:IEEEauthorblockA|affiliation|institute|address|email|affil)\b.*", re.S)


def _authors(s):
    out = []
    for m in re.finditer(r"\\IEEEauthorblockN\s*\{", s):
        g, _e = _group(s, m.end() - 1)
        for a in re.split(r",|\band\b|\\and\b", _drop_args(g or "")):
            a = detex(a)
            if a and a not in out:
                out.append(a)
    if out:
        return out
    for m in re.finditer(r"\\author(?![A-Za-z@])", s):
        _o, mands, _e = _args(s, m.end(), opt=1, mand=1)
        if not mands:
            continue
        g = _AUTHOR_JUNK.sub("", mands[0])
        g = re.sub(r"\\IEEEauthorblockN\s*\{([^{}]*)\}", r"\1", g)
        for block in re.split(r"\\and(?![A-Za-z@])|\\And(?![A-Za-z@])|\\AND(?![A-Za-z@])", g):
            first = re.split(r"\\\\|\\newline(?![A-Za-z@])|\n\s*\n", block.strip())[0]
            name = detex(first)
            name = re.sub(r"[\d*†‡§¶,]+$", "", name).strip()
            parts = [p.strip() for p in re.split(r",\s*(?:and\s+)?|\s+and\s+", name) if p.strip()]
            if len(parts) > 1 and all(1 < len(p.split()) <= 4 and not re.search(r"\d", p) for p in parts):
                names = parts
            else:
                names = [name]
            for n in names:
                if n and n not in out and len(n) < 120:
                    out.append(n)
    if not out:
        m = re.search(r"\\name\s*\{([^{}]*)\}\s*\{([^{}]*)\}", s)
        if m:
            out.append(detex(m.group(1) + " " + m.group(2)))
    return out


def _abstract(s):
    m = re.search(r"\\begin\s*\{abstract\}(.*?)\\end\s*\{abstract\}", s, re.S)
    raw = m.group(1) if m else _first_cmd(s, "abstract", opt=0)
    if not raw:
        return None
    text = _plain(raw)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:3000] or None


def _todos(texts, paths):
    out = []
    for p in _uniq(paths):
        raw = texts.get(p, "")
        for i, line in enumerate(raw.split("\n"), 1):
            if _TODO.search(line):
                t = line.strip().lstrip("%").strip()
                out.append({"path": p, "line": i, "text": t[:200]})
    return out


# ---------------------------------------------------------------------------- icons

FA_BRANDS = set("""github github-alt github-square gitlab bitbucket linkedin linkedin-in twitter twitter-square x-twitter
facebook facebook-f facebook-square instagram youtube google google-plus orcid stack-overflow stack-exchange kaggle
researchgate medium medium-m docker python r-project telegram telegram-plane whatsapp skype discord slack reddit
mastodon dev hackerrank figma dribbble behance apple android windows linux ubuntu aws js js-square java html5 css3
css3-alt react angular vuejs node node-js npm wikipedia-w weixin weibo tiktok spotify soundcloud twitch steam codepen
free-code-camp goodreads quora xing keybase osi creative-commons blogger wordpress tumblr pinterest snapchat vimeo
paypal amazon microsoft chrome firefox safari edge opera git git-alt git-square gitkraken jira confluence trello
unity unsplash product-hunt angellist hacker-news hacker-news-square codiepie mailchimp patreon artstation deviantart
flickr lastfm leanpub mendeley openid stackpath superpowers yarn rust golang swift php laravel sass less markdown
raspberry-pi centos fedora redhat suse freebsd""".split())
BBDING = set("""Checkmark CheckmarkBold XSolid XSolidBold XSolidBrush Cross CrossBold CrossOpenShadow Envelope Phone
PhoneHandset Pencil PencilRight PencilLeft Writinghand ScissorRight ScissorLeft Asterisk Peace Flower Snowflake SixStar
FiveStar FiveStarOpen FourStar HandRight HandLeft HandRightUp Plane Sparkle Square SquareShadowBottomRight Ellipse
ClockLogo Rectangle Cube Tape Lightning Ksnowflake Star StarOpen SnowflakeChevron""".split())
MARVOSYM = set("""Email EmailCT Letter Mobilefone Telefon Fax FAX Faxmachine Mundus Lightning Pickup Info Clocklogo Cooley
Bicycle Checkedbox Crossedbox Writinghand Football Pointinghand Smiley Frowny Coffeecup Industry Hospital Bus Car
Shipping Yinyang Euro EUR Pfund Yen MVAt ComputerMouse Keyboard Printer Telephone Mobilephone Wheelchair Heart""".split())
_FA_SKIP = {"faIcon", "faicon", "faStyle", "faDefineIcon", "faDefineMapping", "faIconSolid", "faicon*"}
_ICON = re.compile(r"\\(fa[A-Z][A-Za-z0-9]*|faIcon|faicon|ai[A-Z][A-Za-z0-9]*|aiicon|ding|[A-Z][A-Za-z]+)(?![A-Za-z@])(\*?)")


def _kebab(name):
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "-", name)
    return s.lower()


def _icons(pieces, pkgs, cls):
    fa = next((p for p in ("fontawesome6", "fontawesome5", "fontawesome") if p in pkgs), "fontawesome5")
    want_ai = "academicons" in pkgs or bool(RESUME_CLASSES.search(cls))
    found = {}
    for path, first, chunk in pieces:
        if "\\" not in chunk:
            continue
        lines = None
        for m in _ICON.finditer(chunk):
            name, star = m.group(1), m.group(2)
            item = None
            if name in ("faIcon", "faicon"):
                opts, mands, _e = _args(chunk, m.end(), opt=1, mand=1)
                if mands and re.match(r"^[a-z0-9-]+$", mands[0].strip()):
                    style = opts[0].strip() if opts else ("regular" if star else None)
                    glyph = mands[0].strip()
                    if fa == "fontawesome":
                        style = None
                    elif style is None:
                        style = "brands" if glyph in FA_BRANDS else "solid"
                    cmd = "\\%s%s%s{%s}" % (name, star, "[%s]" % opts[0].strip() if opts else "", glyph)
                    item = (cmd, glyph, style, fa)
            elif name.startswith("fa") and name not in _FA_SKIP:
                glyph = _kebab(name[2:])
                style = None if fa == "fontawesome" else ("regular" if star else ("brands" if glyph in FA_BRANDS else "solid"))
                item = ("\\" + name + star, glyph, style, fa)
            elif name == "aiicon" and want_ai:
                _o, mands, _e = _args(chunk, m.end(), opt=1, mand=1)
                if mands:
                    item = ("\\aiicon{%s}" % mands[0].strip(), mands[0].strip(), None, "academicons")
            elif name.startswith("ai") and name[2:3].isupper() and want_ai:
                item = ("\\" + name, _kebab(name[2:]), None, "academicons")
            elif name == "ding" and "pifont" in pkgs:
                _o, mands, _e = _args(chunk, m.end(), opt=0, mand=1)
                if mands and mands[0].strip().isdigit():
                    item = ("\\ding{%s}" % mands[0].strip(), mands[0].strip(), None, "pifont")
            elif name in BBDING and "bbding" in pkgs:
                item = ("\\" + name, name, None, "bbding")
            elif name in MARVOSYM and "marvosym" in pkgs:
                item = ("\\" + name, name, None, "marvosym")
            if not item:
                continue
            if lines is None:
                lines = _Lines(chunk)
            line = first + lines.line(m.start()) - 1
            rec = found.get(item[0])
            if rec is None:
                rec = found[item[0]] = {"command": item[0], "name": item[1], "style": item[2], "package": item[3],
                                        "used_by": [], "count": 0}
            rec["count"] += 1
            if len(rec["used_by"]) < 50:
                rec["used_by"].append({"path": path, "line": line})
    return sorted(found.values(), key=lambda r: (-r["count"], r["command"]))


# ---------------------------------------------------------------------------- kind

def _kind(inf, s, pkgs, text):
    cls = (inf["document_class"] or "").strip()
    title = (inf["title"] or "").lower()
    opts = [o.lower() for o in inf["class_options"]]
    if cls == "standalone":
        return "figure"
    if POSTER.match(cls) or any(POSTER.match(p) for p in pkgs):
        return "poster"
    if SLIDE_CLASSES.match(cls) or (cls == "beamer"):
        return "slides"
    if LETTER_CLASSES.match(cls) or re.search(r"\\begin\s*\{letter\}|\\makelettertitle|\\opening\s*\{", s):
        return "letter"
    if RESUME_CLASSES.search(cls) or {"moderncvstyle", "moderntimeline"} & pkgs:
        return "resume"
    if re.search(r"\b(cheat ?sheet|reference card|refcard|quick ?reference)\b", title):
        return "cheatsheet"
    cols = [int(n) for n in re.findall(r"\\begin\s*\{multicols\*?\}\s*\{(\d+)\}", s)]
    if (cols and max(cols) >= 3) and (_tiny_margins(s) or "landscape" in opts):
        return "cheatsheet"
    if "template" in title or "template" in cls.lower():
        return "template"
    if BOOKS.match(cls) or REPORTS.match(cls) or THESIS.search(cls) or "classicthesis" in pkgs:
        if THESIS.search(cls) or THESIS.search(title) or "classicthesis" in pkgs or \
                re.search(r"\b(thesis|dissertation)\b", text[:4000], re.I):
            return "thesis"
        return "book" if BOOKS.match(cls) else "report"
    if re.search(r"\bproposal\b|\bresearch statement\b|\bgrant\b", title):
        return "proposal"
    if PAPER_CLASSES.match(cls) or any(PAPER_PKGS.match(p) for p in pkgs):
        return "paper"
    cv_heads = sum(1 for o in inf["outline"] if CV_SECTIONS.match(o["title"].strip()))
    if cv_heads >= 2 and inf["words"] < 2500 and not inf["abstract"]:
        return "resume"
    if re.search(r"\b(thesis|dissertation)\b", title):
        return "thesis"
    if re.search(r"\b(lecture|notes|homework|assignment|problem set|exercises?|tutorial|solutions?|worksheet)\b", title):
        return "notes"
    if re.search(r"\breport\b", title):
        return "report"
    if inf["abstract"] and (inf["citations"] or inf["bib"] != "none" or inf["sections"] >= 3):
        return "paper"
    if inf["citations"] >= 5 and inf["sections"] >= 3:
        return "paper"
    if inf["words"] > 0 and inf["sections"] == 0 and inf["words"] < 400 and not inf["title"]:
        return "notes" if inf["words"] > 50 else "other"
    return "notes" if inf["sections"] and not inf["citations"] else "other"


def _tiny_margins(s):
    for m in re.finditer(r"(?:margin|left|right|top|bottom|hmargin|vmargin)\s*=\s*\{?([\d.]+)\s*(cm|mm|in|pt)", s):
        v, u = float(m.group(1)), m.group(2)
        cm = {"cm": v, "mm": v / 10, "in": v * 2.54, "pt": v / 28.45}[u]
        if cm <= 1.3:
            return True
    return False


_PLACEHOLDER = re.compile(r"^(paper title|title of (the )?(paper|article|document|thesis)|your (paper )?title( here)?|"
                          r"insert title( here)?|title|sample (paper|document|article|title)|untitled|"
                          r"(an? )?(\w+ )?template|lorem ipsum.*|document title)$", re.I)


def _boilerplate(inf, s, text):
    if _PLACEHOLDER.match((inf["title"] or "").strip()):
        return True
    filler = len(re.findall(r"\\(?:lipsum|blindtext|Blindtext|blinddocument|Blinddocument|kant)(?![A-Za-z@])", s))
    lorem = text.lower().count("lorem ipsum")
    if filler + lorem and inf["words"] < 400 + 300 * (filler + lorem):
        return True
    authors = " ".join(inf["authors"]).lower()
    return bool(re.search(r"\b(your name|author name|first author|anonymous author|john doe|jane doe)\b", authors))
