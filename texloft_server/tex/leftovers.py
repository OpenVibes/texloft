"""Which files in a folder are LaTeX leftovers (files a build made and nobody needs kept).

Standard library only, Python 3.9 compatible (this file also ships inside the press).
"""

EXTS = ("aux", "log", "out", "toc", "lof", "lot", "lol", "loa", "fls", "fdb_latexmk", "synctex.gz", "synctex",
        "synctex(busy)", "blg", "bcf", "run.xml", "nav", "snm", "vrb", "idx", "ilg", "ind", "glo", "gls", "glg", "acn",
        "acr", "alg", "ist", "xdv", "dvi", "thm", "upa", "upb", "pre", "brf", "auxlock", "loe", "bbl")
_BY_LENGTH = sorted(EXTS, key=len, reverse=True)
MINTED = "_minted"
EPS_CONVERTED = "-eps-converted-to.pdf"


def split(name):
    """(stem, ext) for a leftover-looking name, longest known extension first; (None, None) otherwise."""
    for ext in _BY_LENGTH:
        if name.endswith("." + ext) and len(name) > len(ext) + 1:
            return name[:-len(ext) - 1], ext
    return None, None


def looks_made(ext, head):
    """False when a file with a common extension (.log, .out, .ist…) doesn't read like something a TeX tool wrote:
    `results.log` beside `results.tex` may be someone's measurements. `head` is the first ~1 KB."""
    text = head.lstrip()
    if ext == "log":
        return b"This is " in head[:200] and b"TeX" in head[:400]
    if ext == "ist":
        return b"glossaries package" in head
    if ext in ("dvi", "xdv"):
        return head[:1] == b"\xf7"
    if ext in ("ilg", "glg", "alg"):
        return not text or text[:1] == b"\\" or any(w in head for w in (b"makeindex", b"Makeindex", b"xindy", b"upmendex"))
    if ext in ("aux", "out", "toc", "lof", "lot", "lol", "loa", "loe", "thm", "pre", "brf", "idx", "glo", "acn",
               "ind", "gls", "acr"):
        return not text or text[:1] in (b"\\", b"%") or text[:2] == b"~{"
    return True


def scan_folder(names, root_stems, *, has_bib):
    """The leftovers among `names` (one folder's entries). `root_stems` are the stems of the root .tex files there;
    has_bib(stem) says whether the .bib files that stem's .bbl came from are still there."""
    present = set(names)
    out = []
    for name in names:
        if name.startswith(MINTED + "-"):
            stem = name[len(MINTED) + 1:]
            if stem in root_stems:
                out.append({"name": name, "ext": MINTED, "stem": stem})
            continue
        if name.endswith(EPS_CONVERTED):
            stem = name[:-len(EPS_CONVERTED)]
            if stem + ".eps" in present or stem + ".EPS" in present:
                out.append({"name": name, "ext": EPS_CONVERTED[1:], "stem": stem})
            continue
        stem, ext = split(name)
        if stem is None or stem not in root_stems:
            continue
        if ext == "bbl" and not has_bib(stem):
            continue
        out.append({"name": name, "ext": ext, "stem": stem})
    return out
