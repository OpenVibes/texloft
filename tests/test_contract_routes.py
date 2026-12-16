"""Verify every single endpoint named in CONTRACT.md is actually registered on the FastAPI app."""

from __future__ import annotations

import re
from pathlib import Path

from starlette.routing import Mount, Route

from texloft_server.app import create_app
from texloft_server.config import Settings

CONTRACT = Path(__file__).resolve().parent.parent / "CONTRACT.md"

# Normalize any {param} placeholder to {*} for route comparison.
PARAM_RE = re.compile(r"\{[^}]+\}")
ROUTE_RE = re.compile(r"`(GET|POST|PUT|PATCH|DELETE)\s+(/[^`\s?]+)")


def _norm(path: str) -> str:
    return PARAM_RE.sub("{*}", path.rstrip("/") or "/")


def _all_app_routes(app) -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()

    def walk(routes, prefix: str = "") -> None:
        for r in routes:
            if hasattr(r, "original_router"):
                walk(r.original_router.routes, prefix)
            elif isinstance(r, Mount):
                p = (prefix + r.path) or "/"
                found.add(("GET", _norm(p)))
            elif isinstance(r, Route) or hasattr(r, "methods"):
                methods = getattr(r, "methods", None) or set()
                path = prefix + getattr(r, "path", "")
                for m in methods:
                    if m in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                        found.add((m, _norm(path)))

    walk(app.routes)
    return found


def test_every_contract_endpoint_exists(tmp_path: Path) -> None:
    app = create_app(Settings(data=tmp_path / "data", ai=False, run_background=False))
    have = _all_app_routes(app)
    text = CONTRACT.read_text(encoding="utf-8")

    missing = []
    checked = 0
    for m in ROUTE_RE.finditer(text):
        method, raw_path = m.group(1), m.group(2)
        # Root paths explicitly marked as root in CONTRACT.md
        if raw_path in ("/press.py", "/api/docs", "/", "/app/", "/mcp") or raw_path.startswith("/s/"):
            full = raw_path
        else:
            full = "/api/v1" + raw_path
        checked += 1
        if (method, _norm(full)) not in have:
            missing.append(f"{method} {full}")

    assert checked >= 100, f"Expected at least 100 contract routes, parsed {checked}"
    assert not missing, "Missing contract endpoints:\n  " + "\n  ".join(missing)
