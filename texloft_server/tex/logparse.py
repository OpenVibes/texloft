"""Turn a TeX log into plain problems with file and line.

Standard library only, Python 3.9 compatible (this file also ships inside the press).
"""

import os
import re

WRAP = 79

_ERROR = re.compile(r"^! (.*)$")
_FILE_LINE = re.compile(r"^((?:[A-Za-z]:)?[^:\s()]*[^:\s()/]\.[A-Za-z0-9]+|\.{0,2}/[^:]+?):(\d+): (.*)$")
_WARNING = re.compile(r"^(LaTeX|Package ([^\s]+)|Class ([^\s]+)|pdfTeX|LaTeX Font|LaTeX3|Module ([^\s]+)) (Warning|Info): (.*)$")
_BADBOX = re.compile(r"^(Overfull|Underfull) \\([hv])box \((?:([-\d.]+)pt too (?:wide|high)|badness (\d+))\)"
                     r"(?: (?:in paragraph|in alignment|detected|has occurred while \\output is active))?"
                     r"(?: at lines? (\d+)(?:--(\d+))?)?")
_INPUT_LINE = re.compile(r"on input line (\d+)")
_LNUM = re.compile(r"^l\.(\d+) ?(.*)$")
_OUTPUT = re.compile(r"Output written on .*?\((\d+) pages?")
_NOT_FOUND = re.compile(r"File [`']([^`']+)\.(sty|cls)' not found")
_PKG_ERROR = re.compile(r"^(?:Package|Class) ([^\s]+) Error: (.*)$")
_CONT = re.compile(r"^\([A-Za-z0-9_.-]+\)\s+")
_PAREN = re.compile(r'\("([^"]+)"|\(([^\s()]+)|\(|\)')
_FILEISH = re.compile(r"^(?:[A-Za-z]:)?(?:\.{0,2}/|/)?[^\s()]*\.[A-Za-z][A-Za-z0-9_]{0,12}$")
_QUOTED_FILEISH = re.compile(r"^(?:[A-Za-z]:)?(?:\.{0,2}/|/)?[^()]*\.[A-Za-z][A-Za-z0-9_]{0,12}$")

HINTS = [
    (r"Undefined control sequence", "A command isn't defined: check its spelling, or load the package that provides it."),
    (r"Missing \$ inserted", "Maths was used outside maths mode: wrap it in $…$ (often a stray _ or ^)."),
    (r"File [`'][^`']+' not found|I can't find file", "That file isn't there: check the name and the path, or install the package."),
    (r"ended by \\end", "An environment was closed by a different \\end: check the \\begin/\\end pairs."),
    (r"perhaps a missing \\item", "A list needs \\item before its first line of text."),
    (r"Option clash for package", "The package is loaded twice with different options: load it once with all of them."),
    (r"Environment [^ ]+ undefined", "This environment isn't defined: load its package or check the spelling."),
    (r"Extra \}, or forgotten \$|Missing \} inserted|Extra \\right|Missing \\right", "A brace, $ or \\left/\\right doesn't match its partner."),
    (r"Too many \}'s", "There's a } without a matching {."),
    (r"Misplaced alignment tab character", "An & outside a table: write \\& for an ampersand."),
    (r"File ended while scanning|Runaway argument", "A brace was opened and never closed."),
    (r"Paragraph ended before", "A command's argument has a blank line in it, or a closing brace is missing."),
    (r"Unicode character|Invalid UTF-8", "A character this engine can't print: save the file as UTF-8, or build with XeLaTeX or LuaLaTeX."),
    (r"Emergency stop", "TeX stopped early: the first error above is the cause."),
    (r"Can be used only in preamble", "Move this command before \\begin{document}."),
    (r"Double (superscript|subscript)", "Group it: write x^{a^b} or {x^a}^b."),
    (r"Unknown graphics extension", "This image format can't be used with this engine: convert it to PDF or PNG."),
    (r"I can't write on file|Not writing to|Permission denied|Read-only file system",
     "Something tried to write beside the source; builds may only write to their own folder. Point that package's output to the build folder."),
    (r"Citation .* undefined", "Check the key in the .bib file, then build again."),
    (r"Reference .* undefined", "There's no \\label with that name."),
    (r"multiply[- ]defined", "Two \\label commands use the same name."),
    (r"Missing number, treated as zero", "A number or a length was expected here."),
    (r"Illegal unit of measure", "A length needs a unit such as pt, cm or em."),
    (r"Missing \\begin\{document\}", "There's text before \\begin{document}, or the preamble is broken."),
    (r"Command \\[^ ]+ already defined", "That name is taken: use \\renewcommand or pick another name."),
    (r"Dimension too large", "A length is too large, often in a plot or a scaled figure."),
    (r"shell-escape|shell escape", "This package needs shell escape: turn it on for this project."),
    (r"Font .* not found|fontspec error", "That font isn't installed on this computer."),
    (r"Please \(re\)run Biber|Please rerun LaTeX|Rerun to get", "Run the build again to settle references."),
    (r"There's no line here to end", "A \\\\ where no line has started: remove it or use \\par."),
    (r"Infinite glue shrinkage", "A stretchy space sits in a box that breaks over pages (often a tcolorbox). TeX coped; nothing to fix unless the page looks wrong."),
    (r"Lonely \\item", "\\item is only allowed inside itemize, enumerate or description."),
]
_HINTS = [(re.compile(p), h) for p, h in HINTS]


def _hint(msg):
    for rx, h in _HINTS:
        if rx.search(msg):
            return h
    return None


def unwrap(text):
    """Join the lines TeX broke at 79 characters (only when the log is wrapped at all)."""
    lines = text.replace("\r\n", "\n").split("\n")
    if any(len(ln.encode("utf-8", "replace")) > WRAP for ln in lines):
        return lines
    out = []
    buf = ""
    for ln in lines:
        buf += ln
        if len(ln.encode("utf-8", "replace")) == WRAP and not ln.endswith("..."):
            continue
        out.append(buf)
        buf = ""
    if buf:
        out.append(buf)
    return out


def _clean_path(p, root_dir):
    p = p.strip().strip('"')
    if not p:
        return None
    if root_dir and os.path.isabs(p):
        r = root_dir.rstrip("/") + "/"
        if not p.startswith(r):
            return None
        p = p[len(r):]
    elif os.path.isabs(p):
        return None
    if p.startswith("./"):
        p = p[2:]
    return os.path.normpath(p).replace(os.sep, "/")


def parse_log(text, root_dir=""):
    lines = unwrap(text or "")
    problems = []
    seen = set()
    stack = []
    pages = None
    missing = []

    def top():
        for f in reversed(stack):
            if f:
                return f
        return None

    def add(level, message, path=None, line=None, hint=None, excerpt=None, package=None, over_pt=None):
        message = re.sub(r"\s+", " ", message).strip()
        key = (level, path, line, message)
        if key in seen or not message:
            return
        seen.add(key)
        problems.append({"level": level, "path": path, "line": line, "message": message,
                         "hint": hint if hint is not None else _hint(message), "excerpt": excerpt,
                         "package": package, "over_pt": over_pt})

    i, n = 0, len(lines)
    while i < n:
        ln = lines[i]
        fl = _FILE_LINE.match(ln)
        em = _ERROR.match(ln)
        if em or (fl and not ln.startswith("(")):
            if fl:
                path, line, msg = _clean_path(fl.group(1), root_dir), int(fl.group(2)), fl.group(3)
            else:
                path, line, msg = _clean_path(top() or "", root_dir), None, em.group(1)
            excerpt = None
            j = i + 1
            while j < n and _CONT.match(lines[j]):
                msg += " " + _CONT.sub("", lines[j]).strip()
                j += 1
            k = j
            while k < n and k <= i + 12:
                lm = _LNUM.match(lines[k])
                if lm:
                    if line is None:
                        line = int(lm.group(1))
                    after = lines[k + 1].strip() if k + 1 < n else ""
                    excerpt = (lm.group(2).rstrip() + (" " + after if after else "")).strip()[:300] or None
                    j = k + 2
                    break
                if lines[k].startswith("! ") or _FILE_LINE.match(lines[k]) or _WARNING.match(lines[k]):
                    break
                k += 1
            pkg = None
            pm = _PKG_ERROR.match(msg)
            if pm:
                pkg, msg = pm.group(1), pm.group(2)
            msg = re.sub(r"^LaTeX(?:3)? Error: ", "", msg)
            nf = _NOT_FOUND.search(msg)
            if nf and nf.group(1) not in missing:
                missing.append(nf.group(1))
            if path is None and (fl or top()):
                line = None
            if msg.startswith("ignored error: "):       # pdfTeX noticed something and carried on
                add("warning", re.sub(r"\s*(\[\d+|\)\s*\().*$", "", msg[15:]), path, line, package=pkg)
                i = max(j, i + 1)
                continue
            add("error", msg, path, line, excerpt=excerpt, package=pkg)
            i = max(j, i + 1)
            continue
        wm = _WARNING.match(ln)
        if wm:
            msg = wm.group(6)
            pkg = wm.group(2) or wm.group(3) or wm.group(4)
            cont = re.compile(r"^\(%s\)\s+" % re.escape(pkg)) if pkg else re.compile(r"^\s{4,}\S")
            j = i + 1
            while j < n and lines[j].strip() and cont.match(lines[j]):
                msg += " " + cont.sub("", lines[j]).strip()
                j += 1
            if not pkg and wm.group(1) in ("LaTeX", "LaTeX Font"):
                while j < n and lines[j].strip() and not lines[j].startswith(("(", "!", "[", "<", "Package", "LaTeX", ")")) \
                        and j < i + 4 and not msg.rstrip().endswith("."):
                    msg += " " + lines[j].strip()
                    j += 1
            if wm.group(5) == "Info" or wm.group(1) == "LaTeX Font" or \
                    re.search(r"There were (undefined|multiply)|Label\(s\) may have changed|Rerun to get|Please \(re\)run", msg):
                level = "info"
            else:
                level = "warning"
            if wm.group(5) == "Info":
                i = j
                continue
            lm = _INPUT_LINE.search(msg)
            path = _clean_path(top() or "", root_dir)
            add(level, msg, path, int(lm.group(1)) if lm and path else None, package=pkg)
            i = j
            continue
        bm = _BADBOX.match(ln)
        if bm:
            over = float(bm.group(3)) if bm.group(3) and bm.group(1) == "Overfull" else None
            line = int(bm.group(5)) if bm.group(5) else None
            j = i + 1
            excerpt = None
            if j < n and lines[j].strip() and bm.group(2) == "h":
                excerpt = lines[j].strip()[:300]
                j += 1
                while j < n and lines[j].strip() and not lines[j].startswith(("Overfull", "Underfull", "!", "[", "(")):
                    j += 1
            path = _clean_path(top() or "", root_dir)
            add("badbox", ln.strip(), path, line if path else None,
                hint=("A line sticks out %.1f pt into the margin." % over) if over else None,
                excerpt=excerpt, over_pt=over)
            i = j
            continue
        om = _OUTPUT.search(ln)
        if om:
            pages = int(om.group(1))
        elif ln.startswith("No pages of output."):
            pages = 0
        elif "Not writing to" in ln or "I can't write on file" in ln:
            add("error", ln.strip(), _clean_path(top() or "", root_dir), None)
        for pm in _PAREN.finditer(ln):
            tok = pm.group(0)
            if tok == ")":
                if stack:
                    stack.pop()
            else:
                qname, uname = pm.group(1), pm.group(2)
                if qname and _QUOTED_FILEISH.match(qname):
                    stack.append(qname)
                elif uname and _FILEISH.match(uname):
                    stack.append(uname)
                else:
                    stack.append(None)
        i += 1
    errors = sum(1 for p in problems if p["level"] == "error")
    warnings = sum(1 for p in problems if p["level"] == "warning")
    badboxes = sum(1 for p in problems if p["level"] == "badbox")
    return {"problems": problems, "pages": pages, "errors": errors, "warnings": warnings, "badboxes": badboxes,
            "missing_packages": missing}


_BIBTEX_AT = re.compile(r"^(.*?)-{2,3}line (\d+) of file (.+?\.bib)$")
_BIBER_AT = re.compile(r"^(?:\[\d+\] \S+ )?ERROR - BibTeX subsystem: (?:.*/)?([^/]+?\.bib)(?:_\d+\.utf8)?, line (\d+), (.*)$")
_BIBER = re.compile(r"^(?:\[\d+\] \S+ )?ERROR - (.*)$")


def parse_bib(text):
    """What BibTeX and Biber said in a build's output: mistakes in the .bib, with file and line."""
    out, seen = [], set()

    def add(level, message, path=None, line=None):
        key = (message, path, line)
        if message and key not in seen:
            seen.add(key)
            out.append({"level": level, "path": path, "line": line, "message": message,
                        "hint": "BibTeX skips an entry it can't read: fix it there, then build again.", "excerpt": None,
                        "package": None, "over_pt": None})
    for ln in (text or "").splitlines():
        m = _BIBTEX_AT.match(ln)
        if m:
            warn = m.group(1).startswith("Warning--")
            add("warning" if warn else "error", m.group(1)[9:] if warn else m.group(1), _clean_path(m.group(3), ""), int(m.group(2)))
            continue
        m = _BIBER_AT.match(ln)
        if m:
            add("error", m.group(3), m.group(1), int(m.group(2)))
            continue
        m = _BIBER.match(ln)
        if m:
            add("error", m.group(1))
    return out
