"""Fast, LaTeX-aware text diffing and change summaries."""

from __future__ import annotations

from bisect import bisect_left
from difflib import SequenceMatcher
import re
from typing import Any

# LaTeX-aware tokenization: commands (\cmd, \cmd*), escaped symbols (\%, \\),
# braces/brackets, Unicode word tokens, whitespace runs, and single punctuation.
_LATEX_TOKEN_RE = re.compile(
    r"\\[A-Za-z@]+\*?|\\.|[{}[\]]|[^\W_]+(?:['\u2019-][^\W_]+)*|\s+|."
)

_WORD_TOKEN_RE = re.compile(r"[^\W_]+(?:['\u2019-][^\W_]+)*")

_SECTION_RE = re.compile(
    r"\\(?:part|chapter|section|subsection|subsubsection|paragraph)\*?"
    r"(?:\s*\[[^\]]*\])?\s*\{((?:[^{}]|\{[^{}]*\})*)\}"
)

_STRIP_CMD_RE = re.compile(r"\\[A-Za-z@]+\*?\s*")
_COMMENT_RE = re.compile(r"(?<!\\)%.*")

# Thresholds to prevent quadratic behavior on very large files
_MAX_SM_LINES = 3000
_MAX_MOD_BLOCK = 160
_MAX_WORD_DIFF_TOKENS = 800


def tokenize_latex(text: str) -> list[str]:
    """Split a line of LaTeX into commands, braces, words, spaces, and punctuation."""
    if not text:
        return []
    return _LATEX_TOKEN_RE.findall(text)


def _count_prose_tokens(tokens: list[str]) -> int:
    count = 0
    for tok in tokens:
        if tok and not tok.startswith("\\") and tok[0].isalnum():
            count += 1
    return count


def _count_prose_words(text: str) -> int:
    return _count_prose_tokens(tokenize_latex(text))


def _patience_anchors(a: list[str], b: list[str]) -> list[tuple[int, int]]:
    """Find Longest Increasing Subsequence of lines unique to both a and b."""
    counts_a: dict[str, int] = {}
    pos_a: dict[str, int] = {}
    for idx, line in enumerate(a):
        c = counts_a.get(line, 0) + 1
        counts_a[line] = c
        if c == 1:
            pos_a[line] = idx

    counts_b: dict[str, int] = {}
    pos_b: dict[str, int] = {}
    for idx, line in enumerate(b):
        c = counts_b.get(line, 0) + 1
        counts_b[line] = c
        if c == 1:
            pos_b[line] = idx

    pairs: list[tuple[int, int]] = []
    for idx_a, line in enumerate(a):
        if counts_a[line] == 1 and counts_b.get(line) == 1:
            pairs.append((idx_a, pos_b[line]))

    if not pairs:
        return []

    # Standard O(K log K) LIS on the b-indices
    tails: list[int] = []
    tail_idx: list[int] = []
    prev = [-1] * len(pairs)
    for k, (_ia, ib) in enumerate(pairs):
        pos = bisect_left(tails, ib)
        if pos == len(tails):
            tails.append(ib)
            tail_idx.append(k)
        else:
            tails[pos] = ib
            tail_idx[pos] = k
        if pos > 0:
            prev[k] = tail_idx[pos - 1]

    lis: list[tuple[int, int]] = []
    cur = tail_idx[-1]
    while cur != -1:
        lis.append(pairs[cur])
        cur = prev[cur]
    lis.reverse()
    return lis


def _diff_opcodes(a: list[str], b: list[str]) -> list[tuple[str, int, int, int, int]]:
    """Compute line-level opcodes in near-linear time even for huge files."""
    len_a = len(a)
    len_b = len(b)

    # Strip common prefix and suffix in O(N)
    prefix = 0
    limit = min(len_a, len_b)
    while prefix < limit and a[prefix] == b[prefix]:
        prefix += 1

    suffix = 0
    while (
        suffix < (len_a - prefix)
        and suffix < (len_b - prefix)
        and a[len_a - 1 - suffix] == b[len_b - 1 - suffix]
    ):
        suffix += 1

    a_end = len_a - suffix
    b_end = len_b - suffix

    ops: list[tuple[str, int, int, int, int]] = []
    if prefix > 0:
        ops.append(("equal", 0, prefix, 0, prefix))

    mid_a = a[prefix:a_end]
    mid_b = b[prefix:b_end]
    if mid_a or mid_b:
        ops.extend(_diff_segment(mid_a, mid_b, prefix, prefix))

    if suffix > 0:
        ops.append(("equal", a_end, len_a, b_end, len_b))

    # Merge adjacent opcodes of the same tag
    merged: list[tuple[str, int, int, int, int]] = []
    for op in ops:
        tag, i1, i2, j1, j2 = op
        if i1 == i2 and j1 == j2:
            continue
        if merged and merged[-1][0] == tag:
            pt, pi1, _pi2, pj1, _pj2 = merged[-1]
            merged[-1] = (pt, pi1, i2, pj1, j2)
        else:
            merged.append(op)
    return merged


def _diff_segment(
    a: list[str], b: list[str], off_a: int, off_b: int
) -> list[tuple[str, int, int, int, int]]:
    na, nb = len(a), len(b)
    if na == 0 and nb == 0:
        return []
    if na == 0:
        return [("insert", off_a, off_a, off_b, off_b + nb)]
    if nb == 0:
        return [("delete", off_a, off_a + na, off_b, off_b)]

    if na <= _MAX_SM_LINES and nb <= _MAX_SM_LINES:
        sm = SequenceMatcher(None, a, b, autojunk=True)
        return [
            (tag, i1 + off_a, i2 + off_a, j1 + off_b, j2 + off_b)
            for tag, i1, i2, j1, j2 in sm.get_opcodes()
        ]

    # Large segment: anchor on unique matching lines first
    anchors = _patience_anchors(a, b)
    if not anchors:
        # No unique lines to anchor on: emit a direct replace block (O(N))
        return [("replace", off_a, off_a + na, off_b, off_b + nb)]

    out: list[tuple[str, int, int, int, int]] = []
    prev_a = 0
    prev_b = 0
    for ia, ib in anchors:
        if ia > prev_a or ib > prev_b:
            gap_a = a[prev_a:ia]
            gap_b = b[prev_b:ib]
            if len(gap_a) <= _MAX_SM_LINES and len(gap_b) <= _MAX_SM_LINES:
                out.extend(_diff_segment(gap_a, gap_b, off_a + prev_a, off_b + prev_b))
            else:
                out.append(
                    (
                        "replace",
                        off_a + prev_a,
                        off_a + ia,
                        off_b + prev_b,
                        off_b + ib,
                    )
                )
        out.append(("equal", off_a + ia, off_a + ia + 1, off_b + ib, off_b + ib + 1))
        prev_a = ia + 1
        prev_b = ib + 1

    if prev_a < na or prev_b < nb:
        tail_a = a[prev_a:]
        tail_b = b[prev_b:]
        if len(tail_a) <= _MAX_SM_LINES and len(tail_b) <= _MAX_SM_LINES:
            out.extend(_diff_segment(tail_a, tail_b, off_a + prev_a, off_b + prev_b))
        else:
            out.append(("replace", off_a + prev_a, off_a + na, off_b + prev_b, off_b + nb))
    return out


def _group_opcodes(
    opcodes: list[tuple[str, int, int, int, int]], context: int
) -> list[list[tuple[str, int, int, int, int]]]:
    """Slice opcodes into context-trimmed hunk groups (like SequenceMatcher.get_grouped_opcodes)."""
    if not opcodes:
        return []
    if len(opcodes) == 1 and opcodes[0][0] == "equal":
        return []

    codes = list(opcodes)
    # Trim leading and trailing equal stretches to at most `context` lines
    tag, i1, i2, j1, j2 = codes[0]
    if tag == "equal":
        codes[0] = (tag, max(i1, i2 - context), i2, max(j1, j2 - context), j2)
    tag, i1, i2, j1, j2 = codes[-1]
    if tag == "equal":
        codes[-1] = (tag, i1, min(i2, i1 + context), j1, min(j2, j1 + context))

    nn = context + context
    groups: list[list[tuple[str, int, int, int, int]]] = []
    group: list[tuple[str, int, int, int, int]] = []
    for tag, i1, i2, j1, j2 in codes:
        if tag == "equal" and (i2 - i1) > nn:
            if context > 0:
                group.append((tag, i1, min(i2, i1 + context), j1, min(j2, j1 + context)))
            if group:
                groups.append(group)
            group = []
            i1, j1 = max(i1, i2 - context), max(j1, j2 - context)
        if i1 < i2 or j1 < j2:
            group.append((tag, i1, i2, j1, j2))
    if group and not (len(group) == 1 and group[0][0] == "equal"):
        groups.append(group)
    return groups


def _word_spans(line_a: str, line_b: str) -> tuple[list[dict[str, str]], int, int]:
    """Return (spans, words_added, words_removed) for a modified line pair."""
    tok_a = tokenize_latex(line_a)
    tok_b = tokenize_latex(line_b)
    if len(tok_a) + len(tok_b) > _MAX_WORD_DIFF_TOKENS:
        spans: list[dict[str, str]] = []
        if line_a:
            spans.append({"t": "del", "s": line_a})
        if line_b:
            spans.append({"t": "add", "s": line_b})
        return spans, _count_prose_tokens(tok_b), _count_prose_tokens(tok_a)

    sm = SequenceMatcher(None, tok_a, tok_b, autojunk=False)
    spans = []
    added = 0
    removed = 0

    def _push(t: str, seg: list[str]) -> None:
        if not seg:
            return
        s = "".join(seg)
        if spans and spans[-1]["t"] == t:
            spans[-1]["s"] += s
        else:
            spans.append({"t": t, "s": s})

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            _push("eq", tok_a[i1:i2])
        elif tag == "delete":
            seg = tok_a[i1:i2]
            removed += _count_prose_tokens(seg)
            _push("del", seg)
        elif tag == "insert":
            seg = tok_b[j1:j2]
            added += _count_prose_tokens(seg)
            _push("add", seg)
        elif tag == "replace":
            seg_a = tok_a[i1:i2]
            seg_b = tok_b[j1:j2]
            removed += _count_prose_tokens(seg_a)
            added += _count_prose_tokens(seg_b)
            _push("del", seg_a)
            _push("add", seg_b)

    return _readable(spans), added, removed


def _readable(spans: list[dict[str, str]]) -> list[dict[str, str]]:
    """A run of changed words as one removal followed by one addition, with the spaces between them inside it,
    instead of a word out, a word in, a word out…"""
    out: list[dict[str, str]] = []
    gone = new = ""

    def flush() -> None:
        nonlocal gone, new
        out.extend(x for x in ({"t": "del", "s": gone}, {"t": "add", "s": new}) if x["s"])
        gone = new = ""

    for i, sp in enumerate(spans):
        if sp["t"] == "del":
            gone += sp["s"]
        elif sp["t"] == "add":
            new += sp["s"]
        elif gone and new and not sp["s"].strip() and i + 1 < len(spans):
            gone += sp["s"]
            new += sp["s"]
        else:
            flush()
            if out and out[-1]["t"] == "eq":
                out[-1] = {"t": "eq", "s": out[-1]["s"] + sp["s"]}
            else:
                out.append(sp)
    flush()
    return out


def compare(a: str, b: str, context: int = 3) -> dict[str, Any]:
    """Compare two LaTeX strings, returning hunks and word counts."""
    if a == b:
        return {"hunks": [], "words_added": 0, "words_removed": 0}

    lines_a = a.splitlines()
    lines_b = b.splitlines()
    opcodes = _diff_opcodes(lines_a, lines_b)
    groups = _group_opcodes(opcodes, max(0, context))

    hunks: list[dict[str, Any]] = []
    words_added = 0
    words_removed = 0

    for group in groups:
        a_start = group[0][1] + 1
        b_start = group[0][3] + 1
        rows: list[dict[str, Any]] = []

        for tag, i1, i2, j1, j2 in group:
            if tag == "equal":
                for ia, ib in zip(range(i1, i2), range(j1, j2)):
                    rows.append({"t": "eq", "a": lines_a[ia], "b": lines_b[ib]})
            elif tag == "delete":
                for ia in range(i1, i2):
                    line = lines_a[ia]
                    words_removed += _count_prose_words(line)
                    rows.append({"t": "del", "a": line})
            elif tag == "insert":
                for ib in range(j1, j2):
                    line = lines_b[ib]
                    words_added += _count_prose_words(line)
                    rows.append({"t": "add", "b": line})
            elif tag == "replace":
                len_a = i2 - i1
                len_b = j2 - j1
                pair_count = min(len_a, len_b)
                if pair_count > _MAX_MOD_BLOCK:
                    for ia in range(i1, i2):
                        line = lines_a[ia]
                        words_removed += _count_prose_words(line)
                        rows.append({"t": "del", "a": line})
                    for ib in range(j1, j2):
                        line = lines_b[ib]
                        words_added += _count_prose_words(line)
                        rows.append({"t": "add", "b": line})
                else:
                    for k in range(pair_count):
                        la = lines_a[i1 + k]
                        lb = lines_b[j1 + k]
                        spans, wa, wr = _word_spans(la, lb)
                        words_added += wa
                        words_removed += wr
                        rows.append({"t": "mod", "a": la, "b": lb, "spans": spans})
                    for ia in range(i1 + pair_count, i2):
                        line = lines_a[ia]
                        words_removed += _count_prose_words(line)
                        rows.append({"t": "del", "a": line})
                    for ib in range(j1 + pair_count, j2):
                        line = lines_b[ib]
                        words_added += _count_prose_words(line)
                        rows.append({"t": "add", "b": line})

        hunks.append({"a_line": a_start, "b_line": b_start, "rows": rows})

    return {
        "hunks": hunks,
        "words_added": words_added,
        "words_removed": words_removed,
    }


def _clean_heading(raw: str) -> str:
    s = _STRIP_CMD_RE.sub("", raw)
    s = s.replace("{", "").replace("}", "").replace("~", " ")
    return re.sub(r"\s+", " ", s).strip()


def _extract_sections(text: str) -> list[tuple[str, str]]:
    """Split a LaTeX source into [(heading_title, normalized_body), ...]."""
    cleaned_lines = [_COMMENT_RE.sub("", line) for line in text.splitlines()]
    stripped = "\n".join(cleaned_lines)

    matches = list(_SECTION_RE.finditer(stripped))
    if not matches:
        return []

    sections: list[tuple[str, str]] = []
    for idx, m in enumerate(matches):
        title = _clean_heading(m.group(1))
        if not title:
            continue
        body_start = m.end()
        body_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(stripped)
        body = re.sub(r"\s+", " ", stripped[body_start:body_end]).strip()
        sections.append((title, body))
    return sections


def sections_changed(a: str, b: str) -> list[str]:
    """Return titles of sections that were added, removed, or edited between a and b."""
    sec_a = _extract_sections(a)
    sec_b = _extract_sections(b)
    if not sec_a and not sec_b:
        return []

    # Map title -> list of bodies (handles duplicate subsection titles gracefully)
    map_a: dict[str, list[str]] = {}
    for title, body in sec_a:
        map_a.setdefault(title, []).append(body)

    map_b: dict[str, list[str]] = {}
    for title, body in sec_b:
        map_b.setdefault(title, []).append(body)

    changed: list[str] = []
    seen: set[str] = set()

    for title, _ in sec_b:
        if title in seen:
            continue
        if title not in map_a or map_a[title] != map_b[title]:
            changed.append(title)
            seen.add(title)

    for title, _ in sec_a:
        if title in seen:
            continue
        if title not in map_b:
            changed.append(title)
            seen.add(title)

    return changed


def _plural(n: int, singular: str) -> str:
    return f"{n} {singular}" if n == 1 else f"{n} {singular}s"


def short_change(a: str, b: str) -> str:
    """Plain one-line fallback summary of what changed from a to b."""
    if a == b:
        return "The text is the same; only markup or comments changed."

    diff = compare(a, b, context=0)
    wa = diff["words_added"]
    wr = diff["words_removed"]

    titles_a = {t for t, _ in _extract_sections(a)}
    titles_b = {t for t, _ in _extract_sections(b)}
    sec_added = len(titles_b - titles_a)
    sec_removed = len(titles_a - titles_b)

    add_parts: list[str] = []
    if sec_added > 0:
        add_parts.append(_plural(sec_added, "section"))
    if wa > 0:
        add_parts.append(_plural(wa, "word"))

    rem_parts: list[str] = []
    if sec_removed > 0:
        rem_parts.append(_plural(sec_removed, "section"))
    if wr > 0:
        # Omit "words" if already stated in the added clause and no sections removed
        if add_parts and wa > 0 and sec_removed == 0:
            rem_parts.append(str(wr))
        else:
            rem_parts.append(_plural(wr, "word"))

    clauses: list[str] = []
    if add_parts:
        clauses.append("Added " + ", ".join(add_parts))
    if rem_parts:
        verb = "cut" if clauses and sec_removed == 0 else (
            "removed" if clauses else ("Removed" if sec_removed > 0 else "Cut")
        )
        clauses.append(f"{verb} " + ", ".join(rem_parts))

    if not clauses:
        changed = sections_changed(a, b)
        if changed:
            return f"Edited {changed[0]}."
        return "Minor formatting edits."

    return "; ".join(clauses) + "."
