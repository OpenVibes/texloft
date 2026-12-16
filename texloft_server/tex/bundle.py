"""Assemble the single-file, stdlib-only press script served at GET /press.py.

Standard library only, Python 3.9 compatible.
"""

import os
import re

_HERE = os.path.dirname(os.path.abspath(__file__))
_MODULES = ("parse", "logparse", "leftovers")
_IMPORTS_RE = re.compile(r"# bundle: imports\n.*?# bundle: end", re.S)
_VERSION_RE = re.compile(r'^VERSION\s*=\s*"[^"]*"', re.M)


def _server_version():
    try:
        from .. import __version__
        return str(__version__)
    except Exception:
        init_path = os.path.join(os.path.dirname(_HERE), "__init__.py")
        try:
            with open(init_path, encoding="utf-8") as f:
                m = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', f.read(), re.M)
            if m:
                return m.group(1)
        except OSError:
            pass
    return "0.1.0"


def _read(name):
    with open(os.path.join(_HERE, name), encoding="utf-8") as f:
        return f.read()


def _loader_block():
    lines = [
        "# bundle: embedded modules (parse, logparse, leftovers)",
        "import types as _types",
        "",
        "",
        "def _load_embedded(name, source):",
        "    mod = _types.ModuleType(name)",
        '    exec(compile(source, "texloft-press/" + name + ".py", "exec"), mod.__dict__)',
        "    return mod",
        "",
    ]
    for mod in _MODULES:
        src = _read(mod + ".py")
        lines.append("%s = _load_embedded(%r, %r)" % (mod, mod, src))
    lines.append("# bundle: end")
    return "\n".join(lines)


def build(version=None):
    """Return the complete standalone press.py source with embedded tex modules and version."""
    ver = str(version) if version is not None else _server_version()
    press_src = _read("press.py")
    if not _IMPORTS_RE.search(press_src):
        raise RuntimeError("press.py is missing the '# bundle: imports ... # bundle: end' block.")
    out = _IMPORTS_RE.sub(lambda _m: _loader_block(), press_src, count=1)
    if not _VERSION_RE.search(out):
        raise RuntimeError("press.py is missing VERSION = \"...\".")
    out = _VERSION_RE.sub(lambda _m: "VERSION = %r" % ver, out, count=1)
    return out
