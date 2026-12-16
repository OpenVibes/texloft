"""Pre-flight document checks ("Ready to send?") — pure functions."""

from __future__ import annotations

import re
from typing import Any

_TODO_WORD_RE = re.compile(r"\b(TODO|FIXME|XXX)\b")
_TODO_CMD_RE = re.compile(r"\\todo(?:\[[^\]]*\])?\{([^}]*)\}")
_QMARK_RE = re.compile(r"(?<!\?)\?\?(?!\?)")
_OVERFULL_PT_RE = re.compile(r"overfull\s+\\[hv]box\s*\((\d+(?:\.\d+)?)pt", re.I)
_UNDEF_REF_LOG_RE = re.compile(r"Reference\s+[`']([^'`]+)'\s+.*undefined", re.I)
_UNDEF_CITE_LOG_RE = re.compile(r"Citation\s+[`']([^'`]+)'\s+.*undefined", re.I)
_COMMENT_STRIP_RE = re.compile(r"(?<!\\)%.*$")

_BLIND_ACK_RE = re.compile(
    r"\\(?:thanks|funding|acknowledgments?)\b|"
    r"\\(?:sub)?section\*?\{[^}]*acknowledg|"
    r"\\begin\{acknowledg|"
    r"\b(?:acknowledg(?:e)?ments?|funded\s+by|supported\s+by\s+(?:grant|the\s+national))\b",
    re.I,
)
_BLIND_SELF_RE = re.compile(
    r"\b(?:our\s+(?:previous|earlier|prior)\s+(?:work|paper|study|results?)|"
    r"in\s+our\s+(?:previous|earlier|prior)|"
    r"we\s+previously\s+(?:showed|proposed|introduced|demonstrated))\b",
    re.I,
)
_AUTHOR_CMD_RE = re.compile(r"\\author(?:\[[^\]]*\])?\{((?:[^{}]|\{[^{}]*\})*)\}")


def _is_texlive_shipped(path: str) -> bool:
    """Return True for placeholder graphics shipped inside TeX Live (e.g. mwe's example-image*)."""
    name = str(path or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
    stem = name.rsplit(".", 1)[0] if "." in name else name
    return (
        stem == "example-image"
        or stem.startswith("example-image-")
        or stem.startswith("example-grid-")
        or stem == "example-movie"
    )


def _item(
    item_id: str,
    level: str,
    title: str,
    detail: str = "",
    where: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "id": item_id,
        "level": level,
        "title": title,
        "detail": detail,
        "where": where or [],
    }


def _join_sample(names: list[str], limit: int = 5) -> str:
    if len(names) <= limit:
        return ", ".join(names)
    return ", ".join(names[:limit]) + f" (+{len(names) - limit} more)"


def _strip_comment(line: str) -> str:
    return _COMMENT_STRIP_RE.sub("", line)


def _check_missing_files(ctx: dict[str, Any]) -> dict[str, Any]:
    files = ctx.get("files") or []
    missing = [
        f
        for f in files
        if f.get("state") == "missing" and not _is_texlive_shipped(str(f.get("path", "")))
    ]
    if not missing:
        return _item("missing-files", "ok", "All figures and inputs found")
    where: list[dict[str, Any]] = []
    names: list[str] = []
    for f in missing:
        names.append(str(f.get("path", "")))
        used_by = f.get("used_by") or []
        if used_by:
            for u in used_by:
                where.append({"path": str(u.get("path", "")), "line": int(u.get("line", 0))})
        else:
            where.append({"path": str(f.get("path", "")), "line": 0})
    n = len(missing)
    title = "1 missing file" if n == 1 else f"{n} missing files"
    return _item("missing-files", "error", title, _join_sample(names), where)


def _check_undefined_refs(ctx: dict[str, Any]) -> dict[str, Any]:
    info = ctx.get("info") or {}
    labels = {str(lb.get("name", "")) for lb in (info.get("labels") or []) if lb.get("name")}
    refs = info.get("refs") or []
    problems = ctx.get("problems") or []

    names: list[str] = []
    seen_names: set[str] = set()
    where: list[dict[str, Any]] = []
    seen_loc: set[tuple[str, int, str]] = set()

    for r in refs:
        name = str(r.get("name", "")).strip()
        if not name or name in labels:
            continue
        loc = (str(r.get("path", "")), int(r.get("line", 0)), name)
        if loc not in seen_loc:
            seen_loc.add(loc)
            where.append({"path": loc[0], "line": loc[1]})
        if name not in seen_names:
            seen_names.add(name)
            names.append(name)

    for p in problems:
        msg = str(p.get("message", ""))
        m = _UNDEF_REF_LOG_RE.search(msg)
        if m:
            name = m.group(1)
            if name not in seen_names:
                seen_names.add(name)
                names.append(name)
                if p.get("path"):
                    where.append({"path": str(p["path"]), "line": int(p.get("line") or 0)})

    if not names:
        return _item("undefined-refs", "ok", "All cross-references resolve")
    n = len(names)
    title = "1 undefined reference" if n == 1 else f"{n} undefined references"
    return _item("undefined-refs", "warning", title, _join_sample(names), where)


def _check_undefined_cites(ctx: dict[str, Any]) -> dict[str, Any]:
    refs_data = ctx.get("references") or {}
    missing = refs_data.get("missing") or []
    problems = ctx.get("problems") or []

    keys: list[str] = []
    seen: set[str] = set()
    where: list[dict[str, Any]] = []

    for entry in missing:
        key = str(entry.get("key", "")).strip()
        if not key or key in seen:
            continue
        seen.add(key)
        keys.append(key)
        for u in entry.get("used_by") or []:
            where.append({"path": str(u.get("path", "")), "line": int(u.get("line", 0))})

    if not keys:
        for p in problems:
            m = _UNDEF_CITE_LOG_RE.search(str(p.get("message", "")))
            if m:
                key = m.group(1)
                if key not in seen:
                    seen.add(key)
                    keys.append(key)
                    if p.get("path"):
                        where.append({"path": str(p["path"]), "line": int(p.get("line") or 0)})

    if not keys:
        return _item("undefined-cites", "ok", "All citations have bibliography entries")
    n = len(keys)
    title = (
        "1 citation has no entry in the .bib"
        if n == 1
        else f"{n} citations have no entry in the .bib"
    )
    return _item("undefined-cites", "warning", title, _join_sample(keys), where)


def _check_uncited(ctx: dict[str, Any]) -> dict[str, Any]:
    entries = (ctx.get("references") or {}).get("entries") or []
    uncited = [e for e in entries if int(e.get("cited", 0)) == 0]
    if not entries:
        return _item("uncited", "ok", "No bibliography entries")
    if not uncited:
        return _item("uncited", "ok", "Every bibliography entry is cited")
    keys = [str(e.get("key", "")) for e in uncited]
    where = [
        {"path": str(e.get("path", "")), "line": int(e.get("line", 0))}
        for e in uncited
        if e.get("path")
    ]
    n = len(uncited)
    title = (
        "1 bibliography entry is never cited"
        if n == 1
        else f"{n} bibliography entries are never cited"
    )
    return _item("uncited", "info", title, _join_sample(keys), where)


def _check_duplicates(ctx: dict[str, Any]) -> dict[str, Any]:
    entries = (ctx.get("references") or {}).get("entries") or []
    dups = [e for e in entries if e.get("duplicate_of")]
    if not dups:
        return _item("duplicate-entries", "ok", "No duplicate bibliography entries")
    labels = [f"{e['key']} (same as {e['duplicate_of']})" for e in dups]
    where = [
        {"path": str(e.get("path", "")), "line": int(e.get("line", 0))}
        for e in dups
        if e.get("path")
    ]
    n = len(dups)
    title = (
        "1 duplicate bibliography entry"
        if n == 1
        else f"{n} duplicate bibliography entries"
    )
    return _item("duplicate-entries", "warning", title, _join_sample(labels), where)


def _check_preprints(ctx: dict[str, Any]) -> dict[str, Any]:
    entries = (ctx.get("references") or {}).get("entries") or []
    preprints = [e for e in entries if e.get("preprint")]
    if not preprints:
        return _item("preprints", "ok", "No preprints in the bibliography")
    keys = [str(e.get("key", "")) for e in preprints]
    where = [
        {"path": str(e.get("path", "")), "line": int(e.get("line", 0))}
        for e in preprints
        if e.get("path")
    ]
    n = len(preprints)
    title = (
        "1 preprint in the bibliography"
        if n == 1
        else f"{n} preprints in the bibliography"
    )
    detail = f"Check for published versions: {_join_sample(keys)}"
    return _item("preprints", "warning", title, detail, where)


def _check_overfull(ctx: dict[str, Any]) -> dict[str, Any]:
    problems = ctx.get("problems")
    if problems is None:
        return _item("overfull", "info", "Build the PDF to check for overfull boxes")

    hits: list[tuple[float, dict[str, Any]]] = []
    for p in problems:
        over_pt = p.get("over_pt")
        if over_pt is None:
            m = _OVERFULL_PT_RE.search(str(p.get("message", "")))
            if m:
                over_pt = float(m.group(1))
        if over_pt is not None and float(over_pt) > 5.0:
            hits.append((float(over_pt), p))

    if not hits:
        return _item("overfull", "ok", "No overfull boxes over 5 pt")

    worst = max(pt for pt, _ in hits)
    where = [
        {"path": str(p["path"]), "line": int(p.get("line") or 0)}
        for _, p in hits
        if p.get("path")
    ]
    n = len(hits)
    title = (
        "1 overfull box over 5 pt" if n == 1 else f"{n} overfull boxes over 5 pt"
    )
    return _item("overfull", "warning", title, f"Worst is {worst:.1f} pt too wide.", where)


def _check_fonts(ctx: dict[str, Any]) -> dict[str, Any]:
    fonts = ctx.get("fonts")
    if fonts is None:
        return _item(
            "fonts",
            "info",
            "Font embedding not checked yet",
            "Build the PDF to inspect embedded fonts.",
        )
    not_embedded = [f for f in fonts if not f.get("embedded")]
    if not not_embedded:
        count = len(fonts)
        title = f"All {count} fonts embedded" if count else "All fonts embedded"
        return _item("fonts", "ok", title)
    names = [str(f.get("name", "unknown")) for f in not_embedded]
    n = len(not_embedded)
    title = "1 font is not embedded" if n == 1 else f"{n} fonts are not embedded"
    return _item("fonts", "warning", title, _join_sample(names))


def _check_todos(ctx: dict[str, Any]) -> dict[str, Any]:
    info = ctx.get("info") or {}
    texts = ctx.get("texts") or {}

    hits: list[tuple[str, int, str]] = []
    seen: set[tuple[str, int]] = set()

    for t in info.get("todos") or []:
        path = str(t.get("path", ""))
        line = int(t.get("line", 0))
        text = str(t.get("text", "")).strip()
        if (path, line) not in seen:
            seen.add((path, line))
            hits.append((path, line, text or "TODO"))

    for path, content in texts.items():
        if not isinstance(content, str):
            continue
        for lineno, raw_line in enumerate(content.splitlines(), start=1):
            if (path, lineno) in seen:
                continue
            m = _TODO_WORD_RE.search(raw_line)
            if m:
                seen.add((path, lineno))
                hits.append((path, lineno, raw_line.strip()[:80]))
                continue
            code = _strip_comment(raw_line)
            m_cmd = _TODO_CMD_RE.search(code)
            if m_cmd:
                seen.add((path, lineno))
                hits.append((path, lineno, m_cmd.group(1).strip() or r"\todo"))
                continue
            if _QMARK_RE.search(code):
                seen.add((path, lineno))
                hits.append((path, lineno, raw_line.strip()[:80]))

    if not hits:
        return _item("todos", "ok", "No TODOs or placeholders")

    where = [{"path": p, "line": ln} for p, ln, _ in hits]
    snippets = [txt for _, _, txt in hits[:4]]
    n = len(hits)
    title = (
        "1 TODO or placeholder left in source"
        if n == 1
        else f"{n} TODOs or placeholders left in source"
    )
    return _item("todos", "warning", title, "; ".join(snippets), where)


def _check_page_limit(ctx: dict[str, Any]) -> dict[str, Any]:
    pages = ctx.get("pages")
    limit = ctx.get("page_limit")

    if limit is None:
        if pages is not None:
            noun = "page" if pages == 1 else "pages"
            return _item("page-limit", "ok", f"{pages} {noun} (no limit set)")
        return _item("page-limit", "info", "No page limit set")

    if pages is None:
        return _item("page-limit", "info", f"Page limit is {limit} (build to check)")

    if pages > limit:
        over = pages - limit
        return _item(
            "page-limit",
            "error",
            f"{pages} pages — {over} over the {limit}-page limit",
        )
    return _item("page-limit", "ok", f"{pages} of {limit} pages")


def _extract_surnames(authors: list[str]) -> list[str]:
    names: list[str] = []
    for a in authors:
        cleaned = re.sub(r"\\[A-Za-z@]+\*?|[{}$]", " ", str(a)).strip()
        if not cleaned or cleaned.lower() in {"anonymous", "anonymous author", "anonymous authors"}:
            continue
        parts = [p for p in re.findall(r"[A-Za-z\u00C0-\u024F]{4,}", cleaned)]
        if parts:
            names.append(parts[-1])
        if len(cleaned) >= 4 and cleaned not in names:
            names.append(cleaned)
    return names


def _check_blind(ctx: dict[str, Any]) -> dict[str, Any]:
    if not ctx.get("blind"):
        return _item("blind", "ok", "Double-blind check is off")

    info = ctx.get("info") or {}
    texts = ctx.get("texts") or {}
    authors = list(ctx.get("authors") or info.get("authors") or [])
    pdf_info = ctx.get("pdf_info") or {}

    leaks: list[str] = []
    where: list[dict[str, Any]] = []
    seen_loc: set[tuple[str, int, str]] = set()

    def _add(reason: str, path: str | None = None, line: int = 0) -> None:
        key = (path or "", line, reason)
        if key in seen_loc:
            return
        seen_loc.add(key)
        leaks.append(reason)
        if path:
            where.append({"path": path, "line": line})

    # Check PDF metadata
    for meta_key in ("Author", "author", "Creator"):
        val = str(pdf_info.get(meta_key) or "").strip()
        if meta_key == "Creator":
            continue
        if val and "anonymous" not in val.lower():
            _add(f"PDF metadata Author is '{val}'")

    # Build author-name patterns
    author_tokens = _extract_surnames(authors)
    author_patterns = [
        (tok, re.compile(r"\b" + re.escape(tok) + r"\b", re.I))
        for tok in author_tokens
    ]

    for path, content in texts.items():
        if not isinstance(content, str):
            continue
        for lineno, raw_line in enumerate(content.splitlines(), start=1):
            code = _strip_comment(raw_line)
            if not code.strip():
                continue

            m_auth = _AUTHOR_CMD_RE.search(code)
            if m_auth:
                auth_body = m_auth.group(1).strip()
                if auth_body and "anonymous" not in auth_body.lower():
                    _add("Non-anonymous \\author command", path, lineno)

            for tok, pat in author_patterns:
                if pat.search(code):
                    _add(f"Author name '{tok}' appears in text", path, lineno)
                    break

            if _BLIND_ACK_RE.search(code):
                _add("Acknowledgements or funding statement", path, lineno)

            if _BLIND_SELF_RE.search(code):
                _add("Self-identifying phrase ('our previous work')", path, lineno)

    if not leaks:
        return _item("blind", "ok", "No double-blind leaks found")

    n = len(leaks)
    title = "1 double-blind leak found" if n == 1 else f"{n} double-blind leaks found"
    return _item("blind", "error", title, _join_sample(leaks, limit=4), where)


def _norm_paper_kind(value: str) -> str | None:
    low = value.lower()
    if "a4" in low or ("595" in low and "842" in low):
        return "A4"
    if "letter" in low or ("612" in low and "792" in low):
        return "Letter"
    return None


def _check_paper_size(ctx: dict[str, Any]) -> dict[str, Any]:
    page_size = ctx.get("page_size")
    if not page_size:
        return _item(
            "paper-size",
            "info",
            "Paper size not checked yet",
            "Build the PDF to detect paper size.",
        )

    info = ctx.get("info") or {}
    options = [str(o).lower() for o in (info.get("class_options") or [])]
    expected: str | None = None
    if "a4paper" in options:
        expected = "A4"
    elif "letterpaper" in options:
        expected = "Letter"

    actual_kind = _norm_paper_kind(str(page_size))
    if expected and actual_kind and expected != actual_kind:
        return _item(
            "paper-size",
            "warning",
            f"Paper size is {actual_kind} (class option asks for {expected})",
            f"Compiled PDF reports {page_size}.",
        )

    return _item("paper-size", "ok", f"Paper size: {page_size}")


def _check_unused_figures(ctx: dict[str, Any]) -> dict[str, Any]:
    files = ctx.get("files") or []
    unused = [f for f in files if f.get("state") == "unused"]
    if not unused:
        return _item("unused-figures", "ok", "No unused figures")
    names = [str(f.get("path", "")) for f in unused]
    where = [{"path": str(f.get("path", "")), "line": 0} for f in unused]
    n = len(unused)
    title = "1 unused figure in folder" if n == 1 else f"{n} unused figures in folder"
    return _item("unused-figures", "info", title, _join_sample(names), where)


def _check_stale_pdf(ctx: dict[str, Any]) -> dict[str, Any]:
    pdf = str(ctx.get("pdf") or "missing").lower()
    if pdf == "fresh":
        return _item("stale-pdf", "ok", "PDF is up to date")
    if pdf == "stale":
        return _item(
            "stale-pdf",
            "warning",
            "PDF is older than the sources",
            "Rebuild to include your latest edits.",
        )
    if pdf == "failed":
        return _item(
            "stale-pdf",
            "error",
            "Last build failed",
            "Fix the build errors and recompile.",
        )
    if pdf == "building":
        return _item("stale-pdf", "info", "Build is in progress")
    return _item(
        "stale-pdf",
        "info",
        "No PDF built yet",
        "Build the document to generate a PDF.",
    )


def run(ctx: dict[str, Any]) -> dict[str, Any]:
    """Run all pre-flight checks and return {built, items, totals}."""
    built = (
        ctx.get("problems") is not None
        or ctx.get("pages") is not None
        or str(ctx.get("pdf") or "").lower() in ("fresh", "stale")
    )

    items = [
        _check_missing_files(ctx),
        _check_undefined_refs(ctx),
        _check_undefined_cites(ctx),
        _check_uncited(ctx),
        _check_duplicates(ctx),
        _check_preprints(ctx),
        _check_overfull(ctx),
        _check_fonts(ctx),
        _check_todos(ctx),
        _check_page_limit(ctx),
        _check_blind(ctx),
        _check_paper_size(ctx),
        _check_unused_figures(ctx),
        _check_stale_pdf(ctx),
    ]

    totals = {"error": 0, "warning": 0, "info": 0, "ok": 0}
    for it in items:
        lvl = it["level"]
        if lvl in totals:
            totals[lvl] += 1

    return {
        "built": built,
        "items": items,
        "totals": totals,
    }
