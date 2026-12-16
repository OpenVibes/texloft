"""BibTeX / BibLaTeX parser, preprint detector, and reference analyser."""

from __future__ import annotations

from bisect import bisect_right
import re
import unicodedata
from typing import Any

_MONTH_MACROS: dict[str, str] = {
    "jan": "January",
    "feb": "February",
    "mar": "March",
    "apr": "April",
    "may": "May",
    "jun": "June",
    "jul": "July",
    "aug": "August",
    "sep": "September",
    "oct": "October",
    "nov": "November",
    "dec": "December",
}

_ACCENT_COMBINING: dict[str, str] = {
    '"': "\u0308",
    "'": "\u0301",
    "`": "\u0300",
    "^": "\u0302",
    "~": "\u0303",
    "=": "\u0304",
    ".": "\u0307",
    "u": "\u0306",
    "v": "\u030c",
    "H": "\u030b",
    "c": "\u0327",
    "k": "\u0328",
    "r": "\u030a",
    "d": "\u0323",
    "b": "\u0331",
}

_SPECIAL_CHARS: dict[str, str] = {
    "aa": "\u00e5",
    "AA": "\u00c5",
    "ae": "\u00e6",
    "AE": "\u00c6",
    "oe": "\u0153",
    "OE": "\u0152",
    "o": "\u00f8",
    "O": "\u00d8",
    "l": "\u0142",
    "L": "\u0141",
    "ss": "\u00df",
    "SS": "SS",
    "dj": "\u0111",
    "DJ": "\u0110",
    "dh": "\u00f0",
    "DH": "\u00d0",
    "th": "\u00fe",
    "TH": "\u00de",
    "ng": "\u014b",
    "NG": "\u014a",
    "i": "i",
    "j": "j",
    "textendash": "\u2013",
    "textemdash": "\u2014",
    "textquotedblleft": "\u201c",
    "textquotedblright": "\u201d",
    "textquoteleft": "\u2018",
    "textquoteright": "\u2019",
    "LaTeX": "LaTeX",
    "TeX": "TeX",
}

_NEXT_ENTRY_AT_BOL = re.compile(r"\r?\n[ \t]*@[A-Za-z][A-Za-z0-9_-]*[ \t]*[{(]")
_ENTRY_HEAD = re.compile(r"@([A-Za-z][A-Za-z0-9_-]*)[ \t\r\n]*")
_YEAR_RE = re.compile(r"\b((?:1[5-9]|20|21)\d{2})\b")
_DOI_PREFIX_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.I)
_VALID_DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")

_PREPRINT_VENUE_RE = re.compile(
    r"\b(?:"
    r"arxiv|biorxiv|medrxiv|chemrxiv|engrxiv|eartharxiv|psyarxiv|socarxiv|"
    r"techrxiv|ssrn|corr|computing\s+research\s+repository|"
    r"preprint|preprints|under\s+review|in\s+review|submitted\s+to|"
    r"unpublished|working\s+paper|research\s+square|osf\s+preprints|"
    r"hal-\d+"
    r")\b",
    re.I,
)

_PREPRINT_DOI_RE = re.compile(
    r"^(?:"
    r"10\.48550/arxiv|"
    r"10\.1101/|"
    r"10\.2139/ssrn|"
    r"10\.36227/techrxiv|"
    r"10\.26434/chemrxiv|"
    r"10\.31219/osf\.io|"
    r"10\.31234/osf\.io|"
    r"10\.31235/osf\.io|"
    r"10\.21203/rs\.|"
    r"10\.20944/preprints|"
    r"10\.13140/"
    r")",
    re.I,
)

_BIBITEM_RE = re.compile(
    r"\\bibitem(?:\s*\[(?:[^\[\]]|\{[^}]*\})*\])?\s*\{([^}]+)\}"
)
_BBL_ENTRY_RE = re.compile(r"\\entry\{([^}]+)\}\{([^}]+)\}\{[^}]*\}")


def _line_starts(text: str) -> list[int]:
    starts = [0]
    idx = text.find("\n")
    while idx != -1:
        starts.append(idx + 1)
        idx = text.find("\n", idx + 1)
    return starts


def _offset_to_line(starts: list[int], offset: int) -> int:
    return bisect_right(starts, offset)


def _apply_accent(cmd: str, base: str) -> str:
    comb = _ACCENT_COMBINING.get(cmd)
    if not comb:
        return base
    if base in ("\\i", "i", "\\j", "j") and base.startswith("\\"):
        base = base[1:]
    if not base:
        return ""
    return unicodedata.normalize("NFC", base[0] + comb) + base[1:]


_ACCENT_SYMBOL_RE = re.compile(
    r"""\\(["'`^~=.])(?:\{\\([ij])\}|\{([A-Za-z])\}|\\([ij])|([A-Za-z]))"""
)
_ACCENT_LETTER_RE = re.compile(
    r"""\\([uvHckrdb])(?:\s*\{\\([ij])\}|\s*\{([A-Za-z])\}|\s+([A-Za-z]))"""
)
_SPECIAL_CMD_RE = re.compile(
    r"\\("
    + "|".join(sorted(_SPECIAL_CHARS.keys(), key=len, reverse=True))
    + r")(?![A-Za-z])(?:\{\}|\s+)?"
)
_FORMATTING_CMD_RE = re.compile(
    r"\\(?:emph|textbf|textit|textrm|textsf|texttt|textsc|textsl|underline|mbox|mathrm|mathbf|mathit|mathsf|mathcal)\s*\{([^{}]*)\}"
)
_ESCAPED_PUNCT_RE = re.compile(r"\\([&%_$#{}])")


def clean_latex_text(value: str) -> str:
    """Turn LaTeX accents, symbols, and protective braces into plain Unicode text."""
    if not value:
        return ""
    s = value

    def _sub_sym(m: re.Match[str]) -> str:
        cmd = m.group(1)
        ch = m.group(2) or m.group(3) or m.group(4) or m.group(5) or ""
        return _apply_accent(cmd, ch)

    def _sub_let(m: re.Match[str]) -> str:
        cmd = m.group(1)
        ch = m.group(2) or m.group(3) or m.group(4) or ""
        return _apply_accent(cmd, ch)

    s = _ACCENT_SYMBOL_RE.sub(_sub_sym, s)
    s = _ACCENT_LETTER_RE.sub(_sub_let, s)
    s = _SPECIAL_CMD_RE.sub(lambda m: _SPECIAL_CHARS[m.group(1)], s)

    # Unwrap simple formatting commands (a few passes for nested commands)
    for _ in range(3):
        new_s = _FORMATTING_CMD_RE.sub(r"\1", s)
        if new_s == s:
            break
        s = new_s

    s = _ESCAPED_PUNCT_RE.sub(r"\1", s)
    s = s.replace("---", "\u2014").replace("--", "\u2013").replace("~", " ")
    s = s.replace("{", "").replace("}", "")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _split_top_level_and(raw: str) -> list[str]:
    """Split a BibTeX author field on top-level 'and' (outside braces)."""
    parts: list[str] = []
    depth = 0
    start = 0
    n = len(raw)
    i = 0
    while i < n:
        ch = raw[i]
        if ch == "{":
            depth += 1
            i += 1
            continue
        if ch == "}":
            if depth > 0:
                depth -= 1
            i += 1
            continue
        if depth == 0 and raw[i : i + 3].lower() == "and":
            prev_ok = i > 0 and raw[i - 1].isspace()
            next_ok = i + 3 < n and raw[i + 3].isspace()
            if prev_ok and next_ok:
                parts.append(raw[start:i].strip())
                i += 3
                start = i
                continue
        i += 1
    tail = raw[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def _split_top_level_commas(name: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    start = 0
    for i, ch in enumerate(name):
        if ch == "{":
            depth += 1
        elif ch == "}":
            if depth > 0:
                depth -= 1
        elif ch == "," and depth == 0:
            parts.append(name[start:i].strip())
            start = i + 1
    parts.append(name[start:].strip())
    return parts


def _format_single_author(raw_name: str) -> str:
    cleaned = raw_name.strip()
    if not cleaned:
        return ""
    if cleaned.lower() == "others":
        return "et al."
    comma_parts = _split_top_level_commas(cleaned)
    if len(comma_parts) == 2:
        last, first = comma_parts
        if first and last:
            return clean_latex_text(f"{first} {last}")
    elif len(comma_parts) == 3:
        last, jr, first = comma_parts
        joined = " ".join(p for p in (first, last, jr) if p)
        return clean_latex_text(joined)
    return clean_latex_text(cleaned)


def _format_authors(raw: str) -> str:
    if not raw or not raw.strip():
        return ""
    names = [_format_single_author(part) for part in _split_top_level_and(raw)]
    names = [n for n in names if n]
    return ", ".join(names)


def _clean_doi(raw: str) -> str | None:
    if not raw:
        return None
    s = clean_latex_text(raw).strip()
    s = _DOI_PREFIX_RE.sub("", s).strip()
    return s or None


def _clean_url(raw: str) -> str | None:
    if not raw:
        return None
    s = raw.strip()
    if s.startswith("{") and s.endswith("}"):
        s = s[1:-1].strip()
    s = re.sub(r"\s+", "", s)
    return s or None


def _extract_year(fields: dict[str, str]) -> str:
    for key in ("year", "date"):
        val = fields.get(key, "")
        if val:
            m = _YEAR_RE.search(val)
            if m:
                return m.group(1)
            cleaned = clean_latex_text(val)
            if cleaned and key == "year":
                return cleaned
    return ""


def _extract_venue(fields: dict[str, str]) -> str:
    for key in (
        "journal",
        "journaltitle",
        "booktitle",
        "howpublished",
        "publisher",
        "institution",
        "school",
        "organization",
        "series",
    ):
        val = fields.get(key, "")
        if val and val.strip():
            return clean_latex_text(val)
    return ""


class _UnbalancedError(Exception):
    def __init__(self, resume_at: int) -> None:
        super().__init__("unbalanced bibtex entry")
        self.resume_at = resume_at


def _skip_ws(text: str, i: int) -> int:
    n = len(text)
    while i < n and text[i] in " \t\r\n":
        i += 1
    return i


def _check_bol_entry(text: str, i: int) -> int | None:
    """If text[i] is a newline followed by @type{ or @type(, return the index of '@'."""
    if text[i] not in "\r\n":
        return None
    m = _NEXT_ENTRY_AT_BOL.match(text, i)
    if not m:
        return None
    return text.find("@", m.start(), m.end())


def _read_braced(text: str, i: int) -> tuple[str, int]:
    """Read a {...} value starting at '{'. Raises _UnbalancedError if unclosed."""
    n = len(text)
    assert text[i] == "{"
    start = i + 1
    depth = 1
    i += 1
    while i < n:
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch in "\r\n":
            next_at = _check_bol_entry(text, i)
            if next_at is not None:
                raise _UnbalancedError(next_at)
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:i], i + 1
        i += 1
    raise _UnbalancedError(n)


def _read_quoted(text: str, i: int) -> tuple[str, int]:
    """Read a "..." value starting at '"', respecting nested braces."""
    n = len(text)
    assert text[i] == '"'
    start = i + 1
    depth = 0
    i += 1
    while i < n:
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch in "\r\n":
            next_at = _check_bol_entry(text, i)
            if next_at is not None:
                raise _UnbalancedError(next_at)
        if ch == "{":
            depth += 1
        elif ch == "}":
            if depth > 0:
                depth -= 1
        elif ch == '"' and depth == 0:
            return text[start:i], i + 1
        i += 1
    raise _UnbalancedError(n)


def _read_value(text: str, i: int, strings: dict[str, str]) -> tuple[str, int]:
    """Read a BibTeX value expression, supporting '#' concatenation and macros."""
    n = len(text)
    parts: list[str] = []
    while True:
        i = _skip_ws(text, i)
        if i >= n:
            raise _UnbalancedError(n)
        ch = text[i]
        if ch == "{":
            val, i = _read_braced(text, i)
            parts.append(val)
        elif ch == '"':
            val, i = _read_quoted(text, i)
            parts.append(val)
        else:
            start = i
            while i < n and text[i] not in ",#}) \t\r\n=":
                i += 1
            tok = text[start:i]
            if not tok:
                raise _UnbalancedError(i)
            if tok.isdigit():
                parts.append(tok)
            else:
                parts.append(strings.get(tok.lower(), tok))
        i = _skip_ws(text, i)
        if i < n and text[i] == "#":
            i += 1
            continue
        break
    return "".join(parts), i


def _skip_balanced(text: str, i: int, close_ch: str) -> int:
    """Skip a balanced {...} or (...) block starting right after the opening char."""
    n = len(text)
    open_ch = "{" if close_ch == "}" else "("
    depth = 1
    while i < n:
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch in "\r\n":
            next_at = _check_bol_entry(text, i)
            if next_at is not None:
                raise _UnbalancedError(next_at)
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise _UnbalancedError(n)


def _parse_fields(
    text: str, i: int, close_ch: str, strings: dict[str, str]
) -> tuple[dict[str, str], int]:
    n = len(text)
    fields: dict[str, str] = {}
    while True:
        i = _skip_ws(text, i)
        if i >= n:
            raise _UnbalancedError(n)
        if text[i] == close_ch:
            return fields, i + 1
        if text[i] == ",":
            i += 1
            continue
        # Check if an unbalanced entry ran straight into the next entry
        if text[i] == "@" and (i == 0 or text[i - 1] in "\r\n \t"):
            raise _UnbalancedError(i)
        name_start = i
        while i < n and text[i] not in "=,}) \t\r\n\"{#":
            i += 1
        field_name = text[name_start:i].strip().lower()
        if not field_name:
            raise _UnbalancedError(i)
        i = _skip_ws(text, i)
        if i >= n or text[i] != "=":
            raise _UnbalancedError(i)
        i += 1
        val, i = _read_value(text, i, strings)
        fields[field_name] = val
        i = _skip_ws(text, i)
        if i < n and text[i] == ",":
            i += 1
        elif i < n and text[i] == close_ch:
            return fields, i + 1
        elif i >= n:
            raise _UnbalancedError(n)
        else:
            raise _UnbalancedError(i)


def parse_bib(text: str, path: str) -> list[dict[str, Any]]:
    """Parse a BibTeX/BibLaTeX string into normalized entry dicts."""
    if not text:
        return []
    starts = _line_starts(text)
    strings: dict[str, str] = dict(_MONTH_MACROS)
    raw_entries: list[tuple[str, str, int, dict[str, str]]] = []
    n = len(text)
    i = 0

    while i < n:
        at = text.find("@", i)
        if at == -1:
            break
        m = _ENTRY_HEAD.match(text, at)
        if not m:
            i = at + 1
            continue
        entry_type = m.group(1).lower()
        cur = m.end()

        if entry_type == "comment":
            if cur < n and text[cur] in "{(":
                close_ch = "}" if text[cur] == "{" else ")"
                try:
                    i = _skip_balanced(text, cur + 1, close_ch)
                except _UnbalancedError as err:
                    i = max(err.resume_at, at + 1)
            else:
                nl = text.find("\n", cur)
                i = n if nl == -1 else nl + 1
            continue

        if cur >= n or text[cur] not in "{(":
            i = at + 1
            continue

        close_ch = "}" if text[cur] == "{" else ")"
        cur += 1

        if entry_type == "preamble":
            try:
                i = _skip_balanced(text, cur, close_ch)
            except _UnbalancedError as err:
                i = max(err.resume_at, at + 1)
            continue

        if entry_type == "string":
            try:
                pairs, next_i = _parse_fields(text, cur, close_ch, strings)
                for k, v in pairs.items():
                    strings[k.lower()] = v
                i = next_i
            except _UnbalancedError as err:
                i = max(err.resume_at, at + 1)
            continue

        # Regular entry: read citation key up to ',' or close_ch
        cur = _skip_ws(text, cur)
        key_start = cur
        while cur < n and text[cur] not in f",{close_ch}\r\n":
            cur += 1
        key = text[key_start:cur].strip()
        if not key or cur >= n or text[cur] in "\r\n":
            # Possibly newline before comma: allow whitespace then comma
            if key and cur < n:
                probe = _skip_ws(text, cur)
                if probe < n and text[probe] in f",{close_ch}":
                    cur = probe
                else:
                    i = at + 1
                    continue
            else:
                i = at + 1
                continue

        if text[cur] == close_ch:
            raw_entries.append((entry_type, key, _offset_to_line(starts, at), {}))
            i = cur + 1
            continue

        # text[cur] == ","
        try:
            fields, next_i = _parse_fields(text, cur + 1, close_ch, strings)
        except _UnbalancedError as err:
            i = max(err.resume_at, at + 1)
            continue

        raw_entries.append((entry_type, key, _offset_to_line(starts, at), fields))
        i = next_i

    # Resolve crossref inheritance
    by_key: dict[str, tuple[str, dict[str, str]]] = {}
    for etype, key, _line, fields in raw_entries:
        by_key.setdefault(key.lower(), (etype, fields))

    results: list[dict[str, Any]] = []
    for etype, key, line, fields in raw_entries:
        merged = dict(fields)
        xref = merged.get("crossref", "").strip().lower()
        if xref and xref in by_key:
            parent_type, parent_fields = by_key[xref]
            if (
                "booktitle" not in merged
                and "booktitle" not in parent_fields
                and etype.startswith("in")
                and "title" in parent_fields
            ):
                merged["booktitle"] = parent_fields["title"]
            for pk, pv in parent_fields.items():
                if pk == "title" and parent_type != etype:
                    continue
                merged.setdefault(pk, pv)

        raw_authors = merged.get("author") or merged.get("editor") or ""
        results.append(
            {
                "key": key,
                "type": etype,
                "title": clean_latex_text(merged.get("title", "")),
                "authors": _format_authors(raw_authors),
                "year": _extract_year(merged),
                "venue": _extract_venue(merged),
                "doi": _clean_doi(merged.get("doi", "")),
                "url": _clean_url(merged.get("url", "")),
                "path": path,
                "line": line,
                "fields": merged,
            }
        )
    return results


def is_preprint(entry: dict[str, Any]) -> bool:
    """Return True if an entry looks like a preprint with no real published venue or publisher DOI."""
    fields: dict[str, str] = entry.get("fields") or {}
    etype = str(entry.get("type", "")).lower()

    # Check if there is a real published journal or booktitle
    for venue_key in ("journal", "journaltitle", "booktitle"):
        raw = fields.get(venue_key, "")
        if raw and raw.strip():
            cleaned = clean_latex_text(raw)
            if cleaned and not _PREPRINT_VENUE_RE.search(cleaned):
                return False

    # Fallback: if entry has no fields dict, check top-level venue
    if not fields:
        venue = str(entry.get("venue") or "").strip()
        if venue and not _PREPRINT_VENUE_RE.search(venue) and etype in (
            "article",
            "inproceedings",
            "conference",
            "incollection",
            "inbook",
        ):
            return False

    # A non-preprint publisher DOI means it is published
    doi = entry.get("doi") or _clean_doi(fields.get("doi", ""))
    if doi and _VALID_DOI_RE.match(doi) and not _PREPRINT_DOI_RE.match(doi):
        return False

    # Now look for positive preprint signals
    if etype == "unpublished":
        return True
    if fields.get("archiveprefix") or fields.get("eprint"):
        return True
    if doi and _PREPRINT_DOI_RE.match(doi):
        return True

    haystack_parts = [
        str(entry.get("venue") or ""),
        str(entry.get("url") or ""),
        fields.get("journal", ""),
        fields.get("journaltitle", ""),
        fields.get("booktitle", ""),
        fields.get("howpublished", ""),
        fields.get("note", ""),
        fields.get("pubstate", ""),
        fields.get("series", ""),
        fields.get("publisher", ""),
        fields.get("url", ""),
    ]
    haystack = " ".join(p for p in haystack_parts if p)
    return bool(_PREPRINT_VENUE_RE.search(haystack))


def _parse_bbl_entries(bbl: str) -> list[dict[str, Any]]:
    """Extract citation keys from a .bbl or thebibliography block."""
    starts = _line_starts(bbl)
    found: list[dict[str, Any]] = []
    seen: set[str] = set()

    matches = list(_BIBITEM_RE.finditer(bbl))
    for idx, m in enumerate(matches):
        key = m.group(1).strip()
        if not key or key.lower() in seen:
            continue
        seen.add(key.lower())
        body_start = m.end()
        body_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(bbl)
        end_env = bbl.find(r"\end{thebibliography}", body_start, body_end)
        if end_env != -1:
            body_end = end_env
        snippet = clean_latex_text(bbl[body_start:body_end])
        if len(snippet) > 140:
            snippet = snippet[:137].rstrip() + "..."
        found.append(
            {
                "key": key,
                "type": "bibitem",
                "title": snippet,
                "authors": "",
                "year": "",
                "venue": "",
                "doi": None,
                "url": None,
                "path": "",
                "line": _offset_to_line(starts, m.start()),
                "fields": {},
            }
        )

    for m in _BBL_ENTRY_RE.finditer(bbl):
        key = m.group(1).strip()
        etype = m.group(2).strip().lower()
        if not key or key.lower() in seen:
            continue
        seen.add(key.lower())
        found.append(
            {
                "key": key,
                "type": etype,
                "title": "",
                "authors": "",
                "year": "",
                "venue": "",
                "doi": None,
                "url": None,
                "path": "",
                "line": _offset_to_line(starts, m.start()),
                "fields": {},
            }
        )

    return found


def _norm_title(title: str) -> str:
    s = re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()
    return s


def _author_tokens(authors: str) -> set[str]:
    return {t for t in re.findall(r"[a-z]{3,}", authors.lower()) if t not in {"and", "the"}}


def references(
    entries: list[dict[str, Any]],
    cites: list[dict[str, Any]],
    bbl: str | None = None,
) -> dict[str, Any]:
    """Build the GET /versions/{id}/references response body."""
    combined = list(entries)
    known_keys_lower = {e["key"].lower() for e in combined}

    if bbl:
        for bbl_entry in _parse_bbl_entries(bbl):
            if bbl_entry["key"].lower() not in known_keys_lower:
                combined.append(bbl_entry)
                known_keys_lower.add(bbl_entry["key"].lower())

    cite_counts: dict[str, int] = {}
    cite_all = False
    missing_map: dict[str, list[dict[str, Any]]] = {}
    missing_order: list[str] = []

    for c in cites:
        raw_key = str(c.get("key", "")).strip()
        if not raw_key:
            continue
        if raw_key == "*":
            cite_all = True
            continue
        kl = raw_key.lower()
        if kl in known_keys_lower:
            cite_counts[kl] = cite_counts.get(kl, 0) + 1
        else:
            if raw_key not in missing_map:
                missing_map[raw_key] = []
                missing_order.append(raw_key)
            missing_map[raw_key].append(
                {"path": c.get("path", ""), "line": int(c.get("line", 0))}
            )

    # Duplicate detection
    seen_key: dict[str, str] = {}
    seen_doi: dict[str, str] = {}
    seen_title: dict[str, list[tuple[str, str, set[str]]]] = {}

    out_entries: list[dict[str, Any]] = []
    for e in combined:
        key = e["key"]
        kl = key.lower()
        doi = e.get("doi")
        doi_l = doi.lower() if doi else None
        ntitle = _norm_title(e.get("title", ""))
        year = str(e.get("year") or "").strip()
        atokens = _author_tokens(str(e.get("authors") or ""))

        dup_of: str | None = None
        if kl in seen_key:
            dup_of = seen_key[kl]
        elif doi_l and doi_l in seen_doi:
            dup_of = seen_doi[doi_l]
        elif len(ntitle) >= 12 and ntitle in seen_title:
            for prev_key, prev_year, prev_authors in seen_title[ntitle]:
                year_ok = not year or not prev_year or year == prev_year
                author_ok = (
                    not atokens
                    or not prev_authors
                    or bool(atokens & prev_authors)
                )
                if year_ok and author_ok:
                    dup_of = prev_key
                    break

        if kl not in seen_key:
            seen_key[kl] = key
        if doi_l and doi_l not in seen_doi:
            seen_doi[doi_l] = key
        if len(ntitle) >= 12:
            seen_title.setdefault(ntitle, []).append((key, year, atokens))

        explicit_cites = cite_counts.get(kl, 0)
        cited = max(explicit_cites, 1) if cite_all else explicit_cites
        preprint_flag = is_preprint(e)

        out_entries.append(
            {
                "key": key,
                "type": e.get("type", "misc"),
                "title": e.get("title", ""),
                "authors": e.get("authors", ""),
                "year": e.get("year", ""),
                "venue": e.get("venue", ""),
                "doi": doi,
                "url": e.get("url"),
                "path": e.get("path", ""),
                "line": int(e.get("line", 0)),
                "cited": cited,
                "preprint": preprint_flag,
                "duplicate_of": dup_of,
            }
        )

    missing_list = [
        {"key": k, "used_by": missing_map[k]} for k in missing_order
    ]

    totals = {
        "entries": len(out_entries),
        "cited": sum(1 for e in out_entries if e["cited"] > 0),
        "uncited": sum(1 for e in out_entries if e["cited"] == 0),
        "missing": len(missing_list),
        "preprints": sum(1 for e in out_entries if e["preprint"]),
        "duplicates": sum(1 for e in out_entries if e["duplicate_of"] is not None),
    }

    return {
        "entries": out_entries,
        "missing": missing_list,
        "totals": totals,
    }
