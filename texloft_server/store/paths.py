"""Computer paths (written with `~`) and file paths inside a version (relative to its folder, with `/`)."""

from __future__ import annotations

import posixpath
import re

from ..db import Invalid

SLUG_RE = re.compile(r"[^a-z0-9]+")


def join(dir_: str, rel: str) -> str:
    out = posixpath.normpath(posixpath.join(dir_, rel))
    if not (out == "~" or out.startswith(("~/", "/"))):
        raise Invalid("That path leaves the computer's folders.")
    return out


def relative(dir_: str, abs_: str) -> str:
    return posixpath.relpath(abs_, dir_)


def inside(dir_: str, abs_: str) -> bool:
    return abs_ == dir_ or abs_.startswith(dir_.rstrip("/") + "/")


def clean_rel(path: str) -> str:
    """A path the person typed: relative, `/`-separated, no empty or `.` parts."""
    p = (path or "").strip().replace("\\", "/")
    if not p or "\x00" in p or p.startswith(("/", "~")):
        raise Invalid("Give a path inside the document's folder, like sections/intro.tex.")
    p = posixpath.normpath(p)
    if p in (".", ".."):
        raise Invalid("Give a file, not a folder.")
    return p


def slug(title: str) -> str:
    s = SLUG_RE.sub("-", (title or "").lower()).strip("-")
    return s[:48].strip("-") or "document"


def stem(path: str) -> str:
    name = posixpath.basename(path)
    return name.rsplit(".", 1)[0] if "." in name else name
