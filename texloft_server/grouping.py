"""Deterministic + optional-AI version grouping for LaTeX documents."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
import math
import re
from typing import Any, Callable
import zlib

# --- Public data structures ---


@dataclass
class Doc:
    id: int
    computer_id: int
    path: str
    closure_sha: str
    modified_at: float
    title: str = ""
    authors: list[str] = field(default_factory=list)
    kind: str = "other"
    document_class: str = ""
    abstract: str = ""
    sections: list[str] = field(default_factory=list)
    text: str = ""
    words: int = 0
    git_repo: str | None = None
    project_id: int | None = None
    used_as_figure: bool = False
    label: str = ""                 # the name the person gave this version, if they did


@dataclass
class Rules:
    together: list[tuple[int, int]] = field(default_factory=list)
    apart: list[tuple[int, int]] = field(default_factory=list)
    pinned_main: dict[int, int] = field(default_factory=dict)


@dataclass
class Pair:
    a: Doc
    b: Doc
    score: float
    reason: str
    diff_snippets: list[str] = field(default_factory=list)


@dataclass
class Verdict:
    same: bool
    confidence: float
    relation: str | None = None
    reason: str = ""


@dataclass
class Result:
    clusters: list[dict[str, Any]]
    suggestions: list[dict[str, Any]]
    parts: list[dict[str, Any]] = field(default_factory=list)


# --- Constants & parameters ---

_NUM_PERMS = 128
_LSH_BANDS = 32
_LSH_ROWS = 4  # 32 * 4 = 128
_MAX_BUCKET_DOCS = 48
_SMALL_SHINGLE_SET = 400
_MAX_JUDGE_PAIRS = 40

_MERGE_THRESHOLD = 0.72
_SUGGEST_THRESHOLD = 0.38
_LOW_SIM_FLOOR = 0.45
_JUDGE_CONFIDENT = 0.75

_MONTHS = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)


def _make_minhash_params(n: int) -> tuple[tuple[int, int], ...]:
    params: list[tuple[int, int]] = []
    state = 0x9E3779B97F4A7C15
    for _ in range(n):
        state = (state * 6364136223846793005 + 1442695040888963407) & 0xFFFFFFFFFFFFFFFF
        a = ((state >> 32) | 1) & 0xFFFFFFFF
        state = (state * 6364136223846793005 + 1442695040888963407) & 0xFFFFFFFFFFFFFFFF
        b = (state >> 32) & 0xFFFFFFFF
        params.append((a, b))
    return tuple(params)


_MINHASH_PARAMS = _make_minhash_params(_NUM_PERMS)

_GENERIC_CORES = frozenset(
    {
        "main",
        "paper",
        "document",
        "doc",
        "manuscript",
        "article",
        "thesis",
        "dissertation",
        "report",
        "slides",
        "beamer",
        "presentation",
        "deck",
        "cv",
        "resume",
        "letter",
        "notes",
        "template",
        "root",
        "index",
        "draft",
        "untitled",
        "sample",
        "example",
        "test",
    }
)

_CONTAINER_DIRS = frozenset(
    {
        "",
        "~",
        "home",
        "users",
        "desktop",
        "documents",
        "docs",
        "papers",
        "projects",
        "files",
        "src",
        "tex",
        "latex",
        "source",
        "sources",
        "build",
        "output",
        "drafts",
        "backup",
        "backups",
        "bak",
        "old",
        "older",
        "archive",
        "archives",
        "prev",
        "previous",
        "final",
        "submitted",
        "camera-ready",
    }
)

_FIGURE_SUBDIRS = frozenset({"fig", "figs", "figure", "figures", "drawings", "drawing", "tikz", "img", "images", "diagrams"})

_ISOLATED_KINDS = frozenset({"slides", "resume", "letter", "poster", "figure", "cheatsheet"})

_SLIDES_CLASSES = frozenset({"beamer", "powerdot", "prosper", "foiltex", "seminar"})
_LETTER_CLASSES = frozenset({"letter", "scrlttr2", "dinbrief"})
_RESUME_CLASSES = frozenset({"moderncv", "altacv", "awesome-cv", "res", "deedy-resume"})
_POSTER_CLASSES = frozenset({"beamerposter", "tikzposter", "a0poster", "sciposter"})

_GENERIC_SECTIONS = frozenset(
    {
        "abstract",
        "introduction",
        "background",
        "related work",
        "prior work",
        "motivation",
        "methods",
        "methodology",
        "method",
        "approach",
        "experiments",
        "experimental setup",
        "evaluation",
        "results",
        "discussion",
        "conclusion",
        "conclusions",
        "future work",
        "acknowledgments",
        "acknowledgements",
        "references",
        "bibliography",
        "appendix",
        "appendices",
        "overview",
        "summary",
    }
)

_STOP_WORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "into",
        "over",
        "under",
        "about",
        "using",
        "based",
        "study",
        "analysis",
        "toward",
        "towards",
        "via",
    }
)

# --- Template detection & human naming (`looks_like_template`, `title_for`) ---

_TEMPLATE_DIR_RE = re.compile(r"(?:^|[-_\s])templates?(?:$|[-_\s])", re.I)

_PLACEHOLDER_TITLE_RE = re.compile(
    r"^(?:"
    r"(?:my|your|sample|example|a|the)?\s*(?:paper|article|document|thesis|dissertation|report|presentation|beamer|resume|cv|book|lecture)\s*(?:title|template)"
    r"|title\s+(?:here|of\s+(?:the\s+)?(?:paper|document|thesis|presentation))"
    r"|insert\s+(?:your\s+)?title(?:\s+here)?"
    r"|untitled(?:\s+document)?"
    r"|template"
    r")$",
    re.I,
)

_PLACEHOLDER_AUTHOR_RE = re.compile(
    r"\b(?:john\s+doe|jane\s+doe|first\s+author|second\s+author|your\s+name(?:\s+here)?|"
    r"author\s+name|max\s+mustermann|name\s+surname|first\s+last)\b",
    re.I,
)

_PLACEHOLDER_BODY_RE = re.compile(
    r"\b(?:"
    r"lorem\s+ipsum|dolor\s+sit\s+amet|consectetur\s+adipiscing|"
    r"insert\s+(?:your\s+)?abstract|write\s+your\s+abstract|"
    r"this\s+is\s+a\s+template|replace\s+this\s+text|"
    r"put\s+your\s+text\s+here|enter\s+your\s+text|type\s+your\s+text|"
    r"placeholder\s+text|your\s+institution|university\s+of\s+somewhere|"
    r"john\s+doe|jane\s+doe|your\s+name\s+here"
    r")\b",
    re.I,
)


def looks_like_template(doc: Doc) -> bool:
    """Return True if doc lives in a templates folder or contains placeholder wording."""
    if (doc.kind or "").strip().lower() == "template":
        return True

    norm = doc.path.replace("\\", "/").strip("/")
    dir_parts = norm.split("/")[:-1] if "/" in norm else []
    for part in dir_parts:
        if _TEMPLATE_DIR_RE.search(part):
            return True

    title = (doc.title or "").strip()
    if title and _PLACEHOLDER_TITLE_RE.match(title):
        return True

    authors_str = " ".join(doc.authors or [])
    if authors_str and _PLACEHOLDER_AUTHOR_RE.search(authors_str):
        return True

    sample = "\n".join(p for p in (title, doc.abstract or "", (doc.text or "")[:2000]) if p)
    if sample and _PLACEHOLDER_BODY_RE.search(sample):
        return True

    return False


def _humanize_phrase(raw: str, *, title_case: bool = False) -> str:
    """Convert a filename or folder token into readable text while preserving acronyms."""
    s = re.sub(r"[-_]+", " ", raw.strip())
    s = re.sub(r"\s+", " ", s).strip()
    if not s:
        return ""
    words = s.split(" ")
    if title_case:
        out: list[str] = []
        for w in words:
            if len(w) >= 2 and (w.isupper() or any(c.isupper() for c in w[1:])):
                out.append(w)
            else:
                out.append(w[0].upper() + w[1:].lower() if w else w)
        return " ".join(out)
    # Preserve existing mixed case (e.g. "Presentation-templates" -> "Presentation templates")
    if any(c.isupper() for c in s):
        if words[0] and words[0][0].islower():
            words[0] = words[0][0].upper() + words[0][1:]
        return " ".join(words)
    # All lowercase: capitalize first word
    return s[0].upper() + s[1:]


def title_for(doc: Doc) -> str:
    """Return doc.title, or a readable name derived from its file or folder."""
    raw_title = (doc.title or "").strip()
    if raw_title:
        return raw_title

    core, meta = core_name(doc.path)
    orig_stem = meta["orig_stem"]
    dir_parts = meta["dir_parts"]

    if not meta["generic"] and core:
        # Preserve original stem casing when no version tags were stripped (e.g. FIG1)
        source = orig_stem if not meta["has_version_tag"] else core
        return _humanize_phrase(source, title_case=False)

    # Generic filename (main.tex, paper.tex, ...): walk up to first meaningful folder
    for part in reversed(dir_parts):
        low = part.lower()
        if low in _CONTAINER_DIRS:
            continue
        if _VERSION_FOLDER_VBACKUP_RE.match(part) or _VERSION_FOLDER_VER_RE.match(part) or _VERSION_FOLDER_PURE_RE.match(part):
            continue
        return _humanize_phrase(part, title_case=False)

    return _humanize_phrase(orig_stem or core or "Untitled", title_case=False)


# --- Step 2: Filename & folder parsing (`core_name`) ---

_BEFORE_AFTER_RE = re.compile(
    r"(?:^|[-_.\s])((?:before|after)[-_.\s]+[A-Za-z0-9][A-Za-z0-9_\-\s]*)$", re.I
)
_COPY_PAREN_RE = re.compile(r"(?:^|[\s_-])\((\d+)\)$")
_COPY_WORD_RE = re.compile(r"(?:^|[-_.\s])copy(?:[-_.\s]?(\d+))?$", re.I)
_DATE_RE = re.compile(
    r"(?:^|[-_.\s])((?:19|20)\d{2}[-_.]?(?:0[1-9]|1[0-2])(?:[-_.]?(?:0[1-9]|[12]\d|3[01]))?)$"
)
_DATE_ANYWHERE_RE = re.compile(
    r"(?:^|[^0-9])((?:19|20)\d{2})[-_.]?(0[1-9]|1[0-2])(?:[-_.]?(0[1-9]|[12]\d|3[01]))?(?:$|[^0-9])"
)
_DRAFT_NUM_RE = re.compile(r"(?:^|[-_.\s])draft[-_.\s]?(\d+)$", re.I)
_DRAFT_BARE_RE = re.compile(r"(?:^|[-_.\s])draft$", re.I)
_VER_NUM_RE = re.compile(
    r"(?:^|[-_.\s])(?:v|ver|version|rev|r)[-_.\s]?(\d+(?:\.\d+)?)$", re.I
)
_FINAL_RE = re.compile(r"(?:^|[-_.\s])final[-_.\s]?(\d*)$", re.I)
_CAMERA_RE = re.compile(r"(?:^|[-_.\s])camera[-_.\s]?ready$", re.I)
_SUBMITTED_RE = re.compile(r"(?:^|[-_.\s])(?:submitted|submission)$", re.I)
_REVISED_RE = re.compile(r"(?:^|[-_.\s])revised[-_.\s]?(\d*)$", re.I)
_COMMITTED_RE = re.compile(r"(?:^|[-_.\s])committed$", re.I)
_WIP_RE = re.compile(r"(?:^|[-_.\s])wip$", re.I)
_BACKUP_WORD_RE = re.compile(
    r"(?:^|[-_.\s])(?:backup|bak|old|orig|original|archive)[-_.\s]?(\d*)$", re.I
)
_NEW_WORD_RE = re.compile(r"(?:^|[-_.\s])new[-_.\s]?(\d*)$", re.I)

_VERSION_FOLDER_VBACKUP_RE = re.compile(
    r"^(?:v(\d+)[-_.\s]?(?:backup|bak|old)|(?:backup|bak|old)[-_.\s]?v(\d+))$", re.I
)
_VERSION_FOLDER_VER_RE = re.compile(r"^(?:v|ver|version|rev|draft)[-_.\s]?(\d+)$", re.I)
_VERSION_FOLDER_PURE_RE = re.compile(
    r"^(?:backup|backups|bak|old|older|archive|archives|prev|previous|submitted|camera[-_]?ready|final|drafts?)$",
    re.I,
)
_ARCHIVE_ANCESTOR_RE = re.compile(
    r"(?:^|[-_.\s])(?:archive|archives|backup|backups|old|bak|v\d+backup)(?:$|[-_.\s])", re.I
)


def _parse_num(s: str) -> int | float:
    return int(s) if s.isdigit() else float(s)


def _format_date_str(raw: str) -> str:
    """Format '2026-04-19' or '20260419' as '19 Apr 2026'; '2026-04' as 'Apr 2026'."""
    m = _DATE_ANYWHERE_RE.search(raw)
    if not m:
        return raw
    year = int(m.group(1))
    month = int(m.group(2))
    day = int(m.group(3)) if m.group(3) else None
    mon = _MONTHS[month - 1]
    if day is not None:
        return f"{day} {mon} {year}"
    return f"{mon} {year}"


def _format_mtime_short(ts: float) -> str:
    dt = datetime.fromtimestamp(ts, tz=timezone.utc)
    return f"{dt.day} {_MONTHS[dt.month - 1]}"


def core_name(path: str) -> tuple[str, dict[str, Any]]:
    """Extract normalized core name and version/backup metadata from a path."""
    norm = path.replace("\\", "/").strip("/")
    parts = norm.split("/") if norm else [""]
    filename = parts[-1]
    dir_parts = parts[:-1]

    stem = re.sub(r"\.(?:tex|ltx)$", "", filename, flags=re.I)
    orig_stem = stem

    meta: dict[str, Any] = {
        "draft": None,
        "version": None,
        "backup": False,
        "in_archive": False,
        "in_version_folder": False,
        "folder_version": None,
        "folder_date": None,
        "copy_num": None,
        "final": False,
        "final_num": None,
        "camera_ready": False,
        "committed": False,
        "wip": False,
        "revised": False,
        "submitted": False,
        "date": None,
        "note": None,
        "tags": [],
        "dir": "/".join(dir_parts),
        "dir_parts": dir_parts,
        "base_dir": "/".join(dir_parts),
        "orig_stem": orig_stem,
        "has_version_tag": False,
        "generic": False,
    }

    # Inspect immediate parent folder for version/backup/date names
    if dir_parts:
        parent = dir_parts[-1]
        m_vb = _VERSION_FOLDER_VBACKUP_RE.match(parent)
        if m_vb:
            ver = int(m_vb.group(1) or m_vb.group(2))
            meta["backup"] = True
            meta["in_version_folder"] = True
            meta["folder_version"] = ver
            meta["base_dir"] = "/".join(dir_parts[:-1])
            meta["has_version_tag"] = True
        elif _VERSION_FOLDER_PURE_RE.match(parent):
            low_p = parent.lower()
            meta["in_version_folder"] = True
            meta["base_dir"] = "/".join(dir_parts[:-1])
            meta["has_version_tag"] = True
            if low_p in {"backup", "backups", "bak", "old", "older", "archive", "archives", "prev", "previous"}:
                meta["backup"] = True
            elif low_p in {"camera-ready", "camera_ready"}:
                meta["camera_ready"] = True
                meta["final"] = True
            elif low_p == "submitted":
                meta["submitted"] = True
                meta["final"] = True
            elif low_p == "final":
                meta["final"] = True
        else:
            m_vf = _VERSION_FOLDER_VER_RE.match(parent)
            if m_vf:
                meta["in_version_folder"] = True
                meta["folder_version"] = int(m_vf.group(1))
                meta["base_dir"] = "/".join(dir_parts[:-1])
                meta["has_version_tag"] = True
            else:
                m_fd = _DATE_ANYWHERE_RE.search(parent)
                if m_fd:
                    y, mo, dy = m_fd.group(1), m_fd.group(2), m_fd.group(3)
                    meta["folder_date"] = f"{y}-{mo}-{dy}" if dy else f"{y}-{mo}"

        for anc in dir_parts:
            if _ARCHIVE_ANCESTOR_RE.search(anc):
                meta["in_archive"] = True
                break

    # Iteratively strip version tokens from the right of the stem
    cur = stem
    for _ in range(8):
        prev = cur

        m = _BEFORE_AFTER_RE.search(cur)
        if m and m.start() > 0:
            note_raw = m.group(1)
            meta["note"] = re.sub(r"[-_.\s]+", " ", note_raw).strip().lower()
            meta["tags"].append("note")
            cur = cur[: m.start()]
            continue

        m = _COPY_PAREN_RE.search(cur)
        if m and m.start() > 0:
            meta["copy_num"] = int(m.group(1))
            meta["tags"].append("copy")
            cur = cur[: m.start()]
            continue

        m = _COPY_WORD_RE.search(cur)
        if m and m.start() > 0:
            meta["copy_num"] = int(m.group(1)) if m.group(1) else 1
            meta["tags"].append("copy")
            cur = cur[: m.start()]
            continue

        m = _DATE_RE.search(cur)
        if m and m.start() > 0:
            meta["date"] = m.group(1)
            meta["tags"].append("date")
            cur = cur[: m.start()]
            continue

        m = _DRAFT_NUM_RE.search(cur)
        if m and m.start() > 0:
            meta["draft"] = int(m.group(1))
            meta["tags"].append("draft")
            cur = cur[: m.start()]
            continue

        m = _DRAFT_BARE_RE.search(cur)
        if m and m.start() > 0:
            if meta["draft"] is None:
                meta["draft"] = 0
            meta["tags"].append("draft")
            cur = cur[: m.start()]
            continue

        m = _VER_NUM_RE.search(cur)
        if m and m.start() > 0:
            meta["version"] = _parse_num(m.group(1))
            meta["tags"].append("version")
            cur = cur[: m.start()]
            continue

        m = _FINAL_RE.search(cur)
        if m and m.start() > 0:
            meta["final"] = True
            if m.group(1):
                meta["final_num"] = int(m.group(1))
            meta["tags"].append("final")
            cur = cur[: m.start()]
            continue

        m = _CAMERA_RE.search(cur)
        if m and m.start() > 0:
            meta["camera_ready"] = True
            meta["final"] = True
            meta["tags"].append("camera-ready")
            cur = cur[: m.start()]
            continue

        m = _SUBMITTED_RE.search(cur)
        if m and m.start() > 0:
            meta["submitted"] = True
            meta["final"] = True
            meta["tags"].append("submitted")
            cur = cur[: m.start()]
            continue

        m = _REVISED_RE.search(cur)
        if m and m.start() > 0:
            meta["revised"] = True
            meta["tags"].append("revised")
            cur = cur[: m.start()]
            continue

        m = _COMMITTED_RE.search(cur)
        if m and m.start() > 0:
            meta["committed"] = True
            meta["tags"].append("committed")
            cur = cur[: m.start()]
            continue

        m = _WIP_RE.search(cur)
        if m and m.start() > 0:
            meta["wip"] = True
            meta["tags"].append("wip")
            cur = cur[: m.start()]
            continue

        m = _BACKUP_WORD_RE.search(cur)
        if m and m.start() > 0:
            meta["backup"] = True
            meta["tags"].append("backup")
            cur = cur[: m.start()]
            continue

        m = _NEW_WORD_RE.search(cur)
        if m and m.start() > 0:
            meta["tags"].append("new")
            cur = cur[: m.start()]
            continue

        if cur == prev:
            break

    cur = cur.strip("-_. ").lower()
    if not cur:
        cur = orig_stem.strip("-_. ").lower()
    core = re.sub(r"[_\s]+", "-", cur)

    if meta["tags"]:
        meta["has_version_tag"] = True
    meta["generic"] = core in _GENERIC_CORES
    return core, meta


# --- Step 3: Text normalization, boilerplate removal, MinHash + containment ---

_COMMENT_LINE_RE = re.compile(r"(?<!\\)%.*")
_TEX_ENV_RE = re.compile(r"\\(?:begin|end)\{[^}]*\}")
_TEX_CMD_RE = re.compile(r"\\[A-Za-z@]+\*?(?:\[[^\]]*\])?")
_WORD_RE = re.compile(r"[a-z0-9\u00c0-\u024f]{2,}")
_TITLE_TOKEN_RE = re.compile(r"[a-z0-9\u00c0-\u024f]+")


def _clean_text_lines(text: str) -> list[str]:
    """Strip light LaTeX markup and return normalized non-empty lines."""
    if not text:
        return []
    lines: list[str] = []
    for raw in text.splitlines():
        s = _COMMENT_LINE_RE.sub("", raw)
        if "\\" in s:
            s = _TEX_ENV_RE.sub(" ", s)
            s = _TEX_CMD_RE.sub(" ", s)
        s = s.replace("{", " ").replace("}", " ").replace("~", " ")
        s = re.sub(r"\s+", " ", s).strip().lower()
        if s:
            lines.append(s)
    return lines


def _norm_title(title: str) -> str:
    return " ".join(_TITLE_TOKEN_RE.findall(title.lower()))


def _title_words(title: str) -> set[str]:
    return {
        w
        for w in _TITLE_TOKEN_RE.findall(title.lower())
        if (len(w) >= 3 or w.isdigit()) and w not in _STOP_WORDS
    }


def _meaningful_sections(sections: list[str]) -> set[str]:
    out: set[str] = set()
    for sec in sections:
        s = re.sub(r"[^a-z0-9\s]+", " ", sec.lower())
        s = re.sub(r"\s+", " ", s).strip()
        if s and s not in _GENERIC_SECTIONS and len(s) >= 3:
            out.add(s)
    return out


def _all_sections_norm(sections: list[str]) -> set[str]:
    out: set[str] = set()
    for sec in sections:
        s = re.sub(r"[^a-z0-9\s]+", " ", sec.lower())
        s = re.sub(r"\s+", " ", s).strip()
        if s and len(s) >= 2:
            out.add(s)
    return out


def _effective_kind(doc: Doc) -> str:
    cls = (doc.document_class or "").strip().lower()
    if doc.used_as_figure or cls == "standalone":
        return "figure"
    if cls in _SLIDES_CLASSES:
        return "slides"
    if cls in _RESUME_CLASSES:
        return "resume"
    if cls in _POSTER_CLASSES:
        return "poster"
    k = (doc.kind or "other").strip().lower()
    if k == "other" and cls in _LETTER_CLASSES:
        return "letter"
    return k or "other"


def _kinds_compatible(ka: str, kb: str) -> bool:
    if ka == kb:
        return True
    if ka in _ISOLATED_KINDS or kb in _ISOLATED_KINDS:
        return False
    if ka in ("other", "template") or kb in ("other", "template"):
        return True
    prose_compatible = {
        frozenset({"paper", "article"}),
        frozenset({"paper", "report"}),
        frozenset({"paper", "notes"}),
        frozenset({"report", "notes"}),
        frozenset({"thesis", "book"}),
        frozenset({"thesis", "report"}),
        frozenset({"proposal", "paper"}),
        frozenset({"proposal", "report"}),
    }
    return frozenset({ka, kb}) in prose_compatible


def _detect_boilerplate_lines(
    docs: list[Doc],
    clean_lines_by_id: dict[int, list[str]],
    core_by_id: dict[int, tuple[str, dict[str, Any]]],
) -> set[str]:
    """Find normalized lines shared by >= 4 otherwise unrelated document lineages."""
    line_lineages: dict[str, set[tuple[Any, ...]]] = defaultdict(set)
    dir_core_counts: dict[tuple[int, str, str], int] = defaultdict(int)
    for d in docs:
        core, meta = core_by_id[d.id]
        dir_core_counts[(d.computer_id, meta["base_dir"], core)] += 1

    for d in docs:
        core, meta = core_by_id[d.id]
        nt = _norm_title(d.title)
        # Keep docs under the same template tree (e.g. Presentation-templates/{a,b,c})
        # in one lineage so their shared sample text is not wiped out as boilerplate.
        tpl_root = None
        for idx, part in enumerate(meta["dir_parts"]):
            if _TEMPLATE_DIR_RE.search(part):
                tpl_root = "/".join(meta["dir_parts"][: idx + 1])
                break

        if tpl_root is not None:
            lineage: tuple[Any, ...] = ("tpl", d.computer_id, tpl_root)
        elif dir_core_counts[(d.computer_id, meta["base_dir"], core)] > 1 and not meta["generic"]:
            lineage = ("chain", d.computer_id, meta["base_dir"], core)
        elif len(nt) >= 8:
            lineage = ("title", nt)
        else:
            lineage = ("dir", d.computer_id, meta["base_dir"])

        seen_in_doc: set[str] = set()
        for line in clean_lines_by_id[d.id]:
            if len(line) < 15 or line in seen_in_doc:
                continue
            seen_in_doc.add(line)
            line_lineages[line].add(lineage)

    return {line for line, lins in line_lineages.items() if len(lins) >= 4}


def _shingle_hashes(words: list[str], k: int = 5) -> set[int]:
    n = len(words)
    if n == 0:
        return set()
    if n < k:
        width = min(n, 2)
        return {
            zlib.crc32(" ".join(words[i : i + width]).encode("utf-8")) & 0xFFFFFFFF
            for i in range(n - width + 1)
        }
    return {
        zlib.crc32(" ".join(words[i : i + k]).encode("utf-8")) & 0xFFFFFFFF
        for i in range(n - k + 1)
    }


def _minhash_signature(shingles: set[int]) -> tuple[int, ...]:
    if not shingles:
        return ()
    h_list = list(shingles)
    sig: list[int] = []
    mask = 0xFFFFFFFF
    for a, b in _MINHASH_PARAMS:
        m = mask
        for h in h_list:
            v = (a * h + b) & mask
            if v < m:
                m = v
        sig.append(m)
    return tuple(sig)


@dataclass
class _DocFeatures:
    doc: Doc
    core: str
    meta: dict[str, Any]
    kind: str
    is_template: bool
    words: list[str]
    shingles: set[int]
    raw_shingles: set[int]
    signature: tuple[int, ...]
    title_norm: str
    title_words: set[str]
    sections: set[str]
    all_sections: set[str]
    embedding: tuple[float, ...] | None = None


def _build_features(
    doc: Doc,
    core: str,
    meta: dict[str, Any],
    clean_lines: list[str],
    boilerplate: set[str],
    embedding: tuple[float, ...] | None = None,
) -> _DocFeatures:
    raw_words = _WORD_RE.findall(" ".join(clean_lines))
    filtered_lines = [ln for ln in clean_lines if ln not in boilerplate]
    words = _WORD_RE.findall(" ".join(filtered_lines))
    shingles = _shingle_hashes(words, 5)
    raw_shingles = _shingle_hashes(raw_words, 5) if boilerplate else shingles
    sig = _minhash_signature(shingles)
    return _DocFeatures(
        doc=doc,
        core=core,
        meta=meta,
        kind=_effective_kind(doc),
        is_template=looks_like_template(doc),
        words=words,
        shingles=shingles,
        raw_shingles=raw_shingles,
        signature=sig,
        title_norm=_norm_title(doc.title),
        title_words=_title_words(doc.title),
        sections=_meaningful_sections(doc.sections),
        all_sections=_all_sections_norm(doc.sections),
        embedding=embedding,
    )


def _jaccard_and_containment(
    sa: set[int],
    sb: set[int],
    sig_a: tuple[int, ...],
    sig_b: tuple[int, ...],
) -> tuple[float, float]:
    if not sa or not sb:
        return 0.0, 0.0
    min_len = min(len(sa), len(sb))
    if min_len <= _SMALL_SHINGLE_SET:
        small, big = (sa, sb) if len(sa) <= len(sb) else (sb, sa)
        inter = sum(1 for x in small if x in big)
        union = len(sa) + len(sb) - inter
        jacc = inter / union if union else 0.0
        cont = inter / min_len if min_len else 0.0
        return jacc, cont

    if sig_a and sig_b:
        matches = sum(1 for x, y in zip(sig_a, sig_b) if x == y)
        jacc = matches / _NUM_PERMS
        est_inter = (jacc / (1.0 + jacc)) * (len(sa) + len(sb)) if jacc > 0 else 0.0
        cont = min(1.0, est_inter / min_len) if min_len else 0.0
        return jacc, cont

    return 0.0, 0.0


def _cosine(va: tuple[float, ...] | None, vb: tuple[float, ...] | None) -> float | None:
    if not va or not vb or len(va) != len(vb):
        return None
    dot = sum(x * y for x, y in zip(va, vb))
    return max(-1.0, min(1.0, dot))


def _score_features(fa: _DocFeatures, fb: _DocFeatures) -> tuple[float, str]:
    """Compute (score in [0, 1], plain human reason) from precomputed document features."""
    if fa.doc.used_as_figure or fb.doc.used_as_figure or fa.kind == "figure" or fb.kind == "figure":
        if not (fa.kind == "figure" and fb.kind == "figure"):
            return 0.0, "Standalone figure"
    if not _kinds_compatible(fa.kind, fb.kind):
        return 0.0, "Different document kinds"

    same_dir = (
        fa.doc.computer_id == fb.doc.computer_id
        and fa.meta["base_dir"] == fb.meta["base_dir"]
    )
    same_core = bool(fa.core) and fa.core == fb.core
    if fa.kind == "figure" and not same_dir and not same_core:
        return 0.0, "Drawings in different folders"      # short TikZ files all look alike
    generic_core = fa.meta["generic"]

    jacc, cont = _jaccard_and_containment(fa.shingles, fb.shingles, fa.signature, fb.signature)

    min_words = min(len(fa.words), len(fb.words))
    if min_words < 15:
        eff_cont = cont * (min_words / 15.0)
    else:
        eff_cont = cont

    if fa.title_norm and fb.title_norm:
        if fa.title_norm == fb.title_norm:
            title_sim = 1.0
        elif fa.title_words and fb.title_words:
            inter_t = len(fa.title_words & fb.title_words)
            union_t = len(fa.title_words | fb.title_words)
            title_sim = inter_t / union_t if union_t else 0.0
        else:
            title_sim = 0.0
    else:
        title_sim = 0.0

    if same_core or title_sim >= 0.5:
        text_sim = max(jacc, 0.92 * eff_cont)
    else:
        text_sim = max(jacc, 0.35 * eff_cont + 0.65 * jacc)
    text_pct = int(round(max(jacc, eff_cont) * 100))

    if fa.sections and fb.sections:
        sec_inter = len(fa.sections & fb.sections)
        sec_min = min(len(fa.sections), len(fb.sections))
        section_sim = sec_inter / sec_min if sec_min >= 2 else 0.0
    else:
        section_sim = 0.0

    embed_sim = _cosine(fa.embedding, fb.embedding)

    # Case 1: Same folder (or version/backup subfolder) AND same core name
    if same_dir and same_core:
        if text_sim >= 0.12 or title_sim >= 0.4 or min_words < 60 or (embed_sim is not None and embed_sim >= 0.72):
            score = min(0.99, 0.74 + 0.25 * max(text_sim, title_sim))
            if text_pct >= 15:
                return score, f"Same name and {text_pct} % of the text"
            if title_sim >= 0.7:
                return score, "Same name and title"
            return score, "Same name in the same folder"
        return 0.55, "Same name in the same folder, different text"

    # Case 2: Different folders, same non-generic core name
    if not same_dir and same_core and not generic_core:
        if text_sim >= 0.30 or (title_sim >= 0.70 and (text_sim >= 0.10 or min_words < 30)):
            score = min(0.99, 0.55 + 0.44 * max(text_sim, 0.85 * title_sim))
            if text_pct >= 20:
                return score, f"Same name and {text_pct} % of the text"
            return score, "Same name and title"
        if text_sim >= 0.15 or (embed_sim is not None and embed_sim >= 0.75):
            return 0.48, f"Same name and {text_pct} % of the text"

    # Case 3: Different core names (or generic name in different folders)
    if text_sim >= 0.70:
        score = min(0.99, 0.75 + 0.24 * text_sim)
        if same_dir:
            return score, f"Same folder and {text_pct} % of the text"
        if title_sim >= 0.7:
            return score, f"Same title and {text_pct} % of the text"
        return score, f"Shares {text_pct} % of the text"

    content = max(text_sim, 0.60 * title_sim + 0.40 * text_sim)
    if section_sim > 0:
        content = min(0.95, content + 0.14 * section_sim)

    if embed_sim is not None and embed_sim >= 0.75:
        emb_score = 0.45 + 0.40 * ((embed_sim - 0.75) / 0.25)
        content = max(content, min(0.88, emb_score))

    same_dir_bonus = 0.0
    if same_dir and (
        text_sim >= 0.18
        or title_sim >= 0.40
        or section_sim >= 0.50
        or (embed_sim is not None and embed_sim >= 0.75)
    ):
        same_dir_bonus = 0.08

    score = min(0.99, content + same_dir_bonus)

    if text_pct >= 20 and same_dir:
        reason = f"Same folder and {text_pct} % of the text"
    elif text_pct >= 20 and title_sim >= 0.7:
        reason = f"Same title and {text_pct} % of the text"
    elif text_pct >= 20:
        reason = f"Shares {text_pct} % of the text"
    elif title_sim >= 0.7:
        reason = "Same title"
    elif embed_sim is not None and embed_sim >= 0.75:
        reason = f"Similar topic ({int(round(embed_sim * 100))} % semantic match)"
    elif section_sim >= 0.5:
        reason = "Similar section structure"
    else:
        reason = "Low similarity"

    return score, reason


def pair_score(
    a: Doc,
    b: Doc,
    *,
    boilerplate: set[str] | None = None,
    embed_a: tuple[float, ...] | None = None,
    embed_b: tuple[float, ...] | None = None,
) -> tuple[float, str]:
    """Score similarity between two Docs in [0, 1] with a plain-English reason."""
    bp = boilerplate or set()
    ca, ma = core_name(a.path)
    cb, mb = core_name(b.path)
    fa = _build_features(a, ca, ma, _clean_text_lines(a.text), bp, embed_a)
    fb = _build_features(b, cb, mb, _clean_text_lines(b.text), bp, embed_b)
    return _score_features(fa, fb)


# --- Union-Find with hard `apart` constraints ---


class _ConstrainedUF:
    def __init__(self, ids: list[int], apart_pairs: list[tuple[int, int]]) -> None:
        self.parent: dict[int, int] = {i: i for i in ids}
        self.members: dict[int, set[int]] = {i: {i} for i in ids}
        self.apart: dict[int, set[int]] = defaultdict(set)
        valid = set(ids)
        for u, v in apart_pairs:
            if u in valid and v in valid and u != v:
                self.apart[u].add(v)
                self.apart[v].add(u)

    def find(self, x: int) -> int:
        root = x
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[x] != root:
            nxt = self.parent[x]
            self.parent[x] = root
            x = nxt
        return root

    def can_union(self, x: int, y: int) -> bool:
        rx, ry = self.find(x), self.find(y)
        if rx == ry:
            return True
        mx, my = self.members[rx], self.members[ry]
        small, big = (mx, my) if len(mx) <= len(my) else (my, mx)
        for member in small:
            forbidden = self.apart.get(member)
            if forbidden and not forbidden.isdisjoint(big):
                return False
        return True

    def union(self, x: int, y: int) -> bool:
        rx, ry = self.find(x), self.find(y)
        if rx == ry:
            return True
        if not self.can_union(rx, ry):
            return False
        if len(self.members[rx]) < len(self.members[ry]):
            rx, ry = ry, rx
        self.parent[ry] = rx
        self.members[rx].update(self.members[ry])
        del self.members[ry]
        return True

    def groups(self) -> list[list[int]]:
        return [sorted(m) for m in self.members.values()]


# --- Candidate generation (LSH + name/folder/title indexes) ---


def _generate_candidates(
    feats: dict[int, _DocFeatures],
) -> set[tuple[int, int]]:
    """Index docs by folder, core name, title, and LSH bands to avoid all-pairs."""
    by_dir_core: dict[tuple[int, str, str], list[int]] = defaultdict(list)
    by_dir: dict[tuple[int, str], list[int]] = defaultdict(list)
    by_core: dict[str, list[int]] = defaultdict(list)
    by_title: dict[str, list[int]] = defaultdict(list)
    by_lsh: dict[tuple[int, tuple[int, ...]], list[int]] = defaultdict(list)

    for doc_id, f in feats.items():
        by_dir_core[(f.doc.computer_id, f.meta["base_dir"], f.core)].append(doc_id)
        by_dir[(f.doc.computer_id, f.meta["base_dir"])].append(doc_id)
        if f.core and not f.meta["generic"]:
            by_core[f.core].append(doc_id)
        if len(f.title_norm) >= 6:
            by_title[f.title_norm].append(doc_id)
        if f.signature:
            for band in range(_LSH_BANDS):
                start = band * _LSH_ROWS
                band_key = (band, f.signature[start : start + _LSH_ROWS])
                by_lsh[band_key].append(doc_id)

    candidates: set[tuple[int, int]] = set()
    for mapping in (by_dir_core, by_dir, by_core, by_title, by_lsh):
        for group_ids in mapping.values():
            n = len(group_ids)
            if n < 2:
                continue
            if n <= _MAX_BUCKET_DOCS:
                for i in range(n):
                    u = group_ids[i]
                    for j in range(i + 1, n):
                        v = group_ids[j]
                        candidates.add((u, v) if u < v else (v, u))
            elif n <= 250:
                # Star-connect large buckets in O(n) so 50+ theme variants still link cleanly
                anchor = group_ids[0]
                for v in group_ids[1:]:
                    candidates.add((anchor, v) if anchor < v else (v, anchor))

    emb_ids = [did for did, f in feats.items() if f.embedding is not None]
    if 2 <= len(emb_ids) <= 400:
        for i in range(len(emb_ids)):
            u = emb_ids[i]
            eu = feats[u].embedding
            for j in range(i + 1, len(emb_ids)):
                v = emb_ids[j]
                ev = feats[v].embedding
                cos = _cosine(eu, ev)
                if cos is not None and cos >= 0.75:
                    candidates.add((u, v) if u < v else (v, u))

    return candidates


# --- Embeddings helper ---


def _compute_embeddings(
    docs: list[Doc],
    embed: Callable[[list[str]], list[list[float]]] | None,
) -> dict[int, tuple[float, ...]]:
    if embed is None or not docs:
        return {}
    prompts: list[str] = []
    doc_ids: list[int] = []
    for d in docs:
        parts = [d.title.strip(), d.abstract.strip(), " | ".join(d.sections[:12])]
        summary = "\n".join(p for p in parts if p)
        if not summary:
            summary = d.text[:400].strip()
        prompts.append(summary)
        doc_ids.append(d.id)

    try:
        raw_vecs = embed(prompts)
    except Exception:
        return {}

    if not isinstance(raw_vecs, (list, tuple)) or len(raw_vecs) != len(doc_ids):
        return {}

    out: dict[int, tuple[float, ...]] = {}
    dim: int | None = None
    for did, vec in zip(doc_ids, raw_vecs):
        if not isinstance(vec, (list, tuple)) or not vec:
            continue
        try:
            floats = [float(x) for x in vec]
        except (TypeError, ValueError):
            continue
        if any(math.isnan(x) or math.isinf(x) for x in floats):
            continue
        if dim is None:
            dim = len(floats)
        elif len(floats) != dim:
            continue
        norm = math.sqrt(sum(x * x for x in floats))
        if norm <= 0.0:
            continue
        out[did] = tuple(x / norm for x in floats)
    return out


# --- Judge helper ---


def _diff_snippets(a: Doc, b: Doc, limit: int = 3) -> list[str]:
    lines_a = [ln.strip() for ln in a.text.splitlines() if len(ln.strip()) >= 20]
    lines_b = [ln.strip() for ln in b.text.splitlines() if len(ln.strip()) >= 20]
    set_b = set(lines_b)
    set_a = set(lines_a)
    only_a = [ln for ln in lines_a if ln not in set_b][:limit]
    only_b = [ln for ln in lines_b if ln not in set_a][:limit]
    snippets: list[str] = []
    for ln in only_a:
        snippets.append(f"- {ln[:160]}")
    for ln in only_b:
        snippets.append(f"+ {ln[:160]}")
    return snippets


def _parse_verdict(raw: Any) -> Verdict | None:
    if isinstance(raw, Verdict):
        same = raw.same
        conf = raw.confidence
        relation = raw.relation
        reason = raw.reason
    elif isinstance(raw, dict):
        if "same" not in raw or "confidence" not in raw:
            return None
        same = raw["same"]
        conf = raw["confidence"]
        relation = raw.get("relation")
        reason = raw.get("reason", "")
    else:
        return None

    if not isinstance(same, bool):
        return None
    if isinstance(conf, bool) or not isinstance(conf, (int, float)):
        return None
    conf_f = float(conf)
    if math.isnan(conf_f) or math.isinf(conf_f) or not (0.0 <= conf_f <= 1.0):
        return None
    if relation is not None and not isinstance(relation, str):
        relation = None
    if not isinstance(reason, str):
        reason = ""
    return Verdict(same=same, confidence=conf_f, relation=relation, reason=reason)


def _cache_get(cache: Any, h1: str, h2: str) -> Verdict | None:
    if cache is None:
        return None
    lo, hi = (h1, h2) if h1 <= h2 else (h2, h1)
    for key in ((lo, hi), (hi, lo), f"{lo}:{hi}"):
        try:
            if key in cache:
                return _parse_verdict(cache[key])
        except Exception:
            continue
    return None


def _cache_set(cache: Any, h1: str, h2: str, verdict: Verdict) -> None:
    if cache is None:
        return
    lo, hi = (h1, h2) if h1 <= h2 else (h2, h1)
    try:
        cache[(lo, hi)] = {
            "same": verdict.same,
            "confidence": verdict.confidence,
            "relation": verdict.relation,
            "reason": verdict.reason,
        }
    except Exception:
        pass


# --- Step 7: Variants & loose standalone drawings detection ---


def _common_dir_prefix(dir_lists: list[list[str]]) -> list[str]:
    if not dir_lists:
        return []
    min_len = min(len(d) for d in dir_lists)
    shared: list[str] = []
    for idx in range(min_len):
        tok = dir_lists[0][idx]
        if all(d[idx] == tok for d in dir_lists):
            shared.append(tok)
        else:
            break
    return shared


def _common_stem_prefix(cores: list[str]) -> str:
    """Find a shared non-numeric hyphen-prefix among variant cores (e.g. 'cheat-sheet-', 'comp-', 'resume-')."""
    if not cores:
        return ""
    split_parts = [c.split("-") for c in cores]
    min_len = min(len(p) for p in split_parts)
    shared: list[str] = []
    for idx in range(min_len - 1):
        tok = split_parts[0][idx]
        if idx == 0 and tok.isdigit():
            return ""
        if all(p[idx] == tok for p in split_parts):
            shared.append(tok)
        else:
            break
    return "-".join(shared) + "-" if shared else ""


def _own_subjects(ids: list[int], feats: dict[int, _DocFeatures]) -> bool:
    """Proposals or papers kept in one folder that share a word or two, or the usual section names, but whose
    titles each name a subject of their own: separate documents, not styles of one."""
    if all(feats[d].is_template for d in ids):
        return False
    df = Counter(w for d in ids for w in feats[d].title_words)
    common = {w for w, c in df.items() if c >= math.ceil(0.6 * len(ids))}
    return sum(1 for d in ids if len(feats[d].title_words - common) >= 3) >= math.ceil(0.5 * len(ids))


def _prefix_group_agrees(ids: list[int], feats: dict[int, _DocFeatures]) -> bool:
    """Check if a shared-prefix folder group agrees on skeleton + title/structure/template/text."""
    if len(ids) < 3:
        return False

    # Require compatible document classes (majority same class or empty)
    classes = [feats[d].doc.document_class.lower().strip() for d in ids]
    non_empty_cls = [c for c in classes if c]
    if non_empty_cls:
        most_cls, cnt = Counter(non_empty_cls).most_common(1)[0]
        if cnt < math.ceil(0.7 * len(non_empty_cls)):
            return False

    # 1. Text similarity with anchor
    anchor = feats[ids[0]]
    text_hits = 1
    for did in ids[1:]:
        f = feats[did]
        jacc, cont = _jaccard_and_containment(
            anchor.raw_shingles, f.raw_shingles, anchor.signature, f.signature
        )
        if max(jacc, cont) >= 0.25:
            text_hits += 1
    if text_hits >= math.ceil(0.7 * len(ids)):
        return True

    # 2. All look like templates (e.g., inside Templates/ or Notes-Templates/)
    if all(feats[d].is_template for d in ids):
        return True

    # 3. Partly shared title across >= 60% of the group
    titled = [d for d in ids if feats[d].title_words]
    if not titled:
        return False  # nothing but a file-name prefix in common
    else:
        word_df: Counter[str] = Counter()
        for did in titled:
            for w in feats[did].title_words:
                if not w.isdigit():
                    word_df[w] += 1
        if _own_subjects(ids, feats):
            return False
        if word_df and word_df.most_common(1)[0][1] >= math.ceil(0.6 * len(ids)):
            return True

    # 4. Shared section structure across >= 60% of the group (>= 2 common section headings)
    with_secs = [d for d in ids if feats[d].all_sections]
    if len(with_secs) >= math.ceil(0.6 * len(ids)):
        sec_df: Counter[str] = Counter()
        for did in with_secs:
            for s in feats[did].all_sections:
                sec_df[s] += 1
        shared_secs = sum(1 for _s, c in sec_df.items() if c >= math.ceil(0.6 * len(with_secs)))
        if shared_secs >= 2:
            return True

    return False


def _detect_and_merge_variants(
    feats: dict[int, _DocFeatures],
    uf: _ConstrainedUF,
) -> tuple[set[int], set[int]]:
    """Detect and merge variant groups and loose drawing groups; return (variant_docs, figure_group_docs)."""
    by_exact_dir: dict[tuple[int, str, str], list[int]] = defaultdict(list)
    for did, f in feats.items():
        if f.meta["backup"] or f.meta["in_version_folder"]:
            continue
        by_exact_dir[(f.doc.computer_id, f.meta["dir"], f.kind)].append(did)

    variant_docs: set[int] = set()
    figure_group_docs: set[int] = set()

    for (_cid, _dir, kind), ids in by_exact_dir.items():
        # Item 4: Loose standalone drawings in one folder (>= 2) -> one project of figure variants
        if kind == "figure" and len(ids) >= 2:
            base = ids[0]
            merged_figs = [base]
            for did in ids[1:]:
                if uf.union(base, did):
                    merged_figs.append(did)
            if len(merged_figs) >= 2:
                variant_docs.update(merged_figs)
                figure_group_docs.update(merged_figs)
            continue

        if len(ids) < 3:
            continue

        unnumbered = [
            did
            for did in ids
            if feats[did].meta["draft"] is None
            and feats[did].meta["version"] is None
            and not feats[did].meta["backup"]
            and not feats[did].meta["committed"]
        ]
        if len(unnumbered) < 3:
            continue

        # Item 3: Group by non-numeric leading prefix (poster-1-dark, letter-header, theme-*)
        prefix_groups: dict[str, list[int]] = defaultdict(list)
        for did in unnumbered:
            core = feats[did].core
            parts = core.split("-")
            if len(parts) >= 2 and not parts[0].isdigit():
                prefix_groups[parts[0]].append(did)
                if len(parts) >= 3 and not parts[1].isdigit():
                    prefix_groups["-".join(parts[:2])].append(did)

        used: set[int] = set()
        for pref, gids in sorted(prefix_groups.items(), key=lambda kv: (-len(kv[0]), -len(kv[1]))):
            rem = [d for d in gids if d not in used]
            distinct_cores = {feats[d].core for d in rem}
            if len(rem) >= 3 and len(distinct_cores) >= 3 and _prefix_group_agrees(rem, feats):
                base = rem[0]
                merged_members = [base]
                for did in rem[1:]:
                    if uf.union(base, did):
                        merged_members.append(did)
                if len(merged_members) >= 3:
                    variant_docs.update(merged_members)
                    used.update(merged_members)

        # Unprefixed same-folder skeleton variants (>= 4 files)
        remaining = [d for d in unnumbered if d not in used]
        if len(remaining) >= 4 and len({feats[d].core for d in remaining}) >= 4:
            separate = _own_subjects(remaining, feats)
            anchor = feats[remaining[0]]
            matching = [remaining[0]]
            for did in remaining[1:]:
                f = feats[did]
                jacc, cont = _jaccard_and_containment(
                    anchor.raw_shingles, f.raw_shingles, anchor.signature, f.signature
                )
                same_cls = bool(anchor.doc.document_class) and (
                    anchor.doc.document_class.lower() == f.doc.document_class.lower()
                )
                sec_overlap = (
                    len(anchor.all_sections & f.all_sections)
                    / min(len(anchor.all_sections), len(f.all_sections))
                    if anchor.all_sections and f.all_sections
                    else 0.0
                )
                if max(jacc, cont) >= 0.30 or (same_cls and sec_overlap >= 0.50 and not separate):
                    matching.append(did)

            if len(matching) >= 4:
                base = matching[0]
                merged_members = [base]
                for did in matching[1:]:
                    if uf.union(base, did):
                        merged_members.append(did)
                if len(merged_members) >= 4:
                    variant_docs.update(merged_members)

    return variant_docs, figure_group_docs


# --- Ordering, main selection, labels, titles, relations ---


def _natural_sort_key(s: str) -> list[Any]:
    return [int(tok) if tok.isdigit() else tok.lower() for tok in re.split(r"(\d+)", s)]


def _distinguishing_variant_token(
    did: int,
    feats: dict[int, _DocFeatures],
    variant_prefix: str,
    common_dir: list[str],
) -> str:
    """Return the raw distinguishing token for a variant (stem without prefix, or subfolder if stem is generic)."""
    f = feats[did]
    if f.kind == "figure":
        return f.meta["orig_stem"]
    if not f.meta["generic"]:
        name = f.core
        if variant_prefix and name.startswith(variant_prefix):
            name = name[len(variant_prefix) :]
        # Strip leading index number like "1-dark" -> "dark"
        name = re.sub(r"^\d+[-_]+", "", name)
        return name or f.core
    # Generic stem (e.g. Presentation-templates/burnt-orange/main.tex) -> distinguishing subfolder
    rel_dirs = f.meta["dir_parts"][len(common_dir) :]
    if rel_dirs:
        return rel_dirs[-1]
    return f.meta["orig_stem"]


def _is_variant_cluster(
    doc_ids: list[int],
    feats: dict[int, _DocFeatures],
    variant_docs: set[int],
) -> bool:
    if len(doc_ids) < 2:
        return False
    if all(did in variant_docs for did in doc_ids):
        return True
    if len(doc_ids) < 3:
        return False

    has_version_nums = any(
        feats[d].meta["draft"] is not None
        or feats[d].meta["version"] is not None
        or feats[d].meta["backup"]
        or feats[d].meta["committed"]
        for d in doc_ids
    )
    if has_version_nums:
        return False

    # Same computer, all inside one folder OR sibling subfolders under a shared ancestor (depth <= 2)
    cids = {feats[d].doc.computer_id for d in doc_ids}
    if len(cids) != 1:
        return False

    dir_lists = [feats[d].meta["dir_parts"] for d in doc_ids]
    common = _common_dir_prefix(dir_lists)
    max_rel_depth = max(len(dl) - len(common) for dl in dir_lists)
    if max_rel_depth > 2:
        return False

    # If spanning sibling subfolders, require a meaningful shared ancestor folder (not filesystem root)
    if max_rel_depth > 0 and not common:
        return False

    # Check that distinguishing names (stems, or leaf folders if generic) are distinct
    names = []
    for d in doc_ids:
        f = feats[d]
        if not f.meta["generic"]:
            names.append(f.core)
        else:
            rel = f.meta["dir_parts"][len(common) :]
            names.append(rel[-1].lower() if rel else f.core)
    distinct = len(set(names))
    return distinct >= max(3, int(math.ceil(0.75 * len(doc_ids))))


_OWN_VERSION_RE = re.compile(r"^\s*(?:v|ver\.?|version|rev\.?|revision)\s*(\d+(?:\.\d+)?)\b", re.I)
_OWN_DRAFT_RE = re.compile(r"^\s*draft\s*(\d+)\b", re.I)


def _heed_own_label(f: _DocFeatures) -> None:
    """A version the person named "v1" or "Draft 3" takes that place, whatever its file is called."""
    label = f.doc.label
    if not label:
        return
    draft, version = _OWN_DRAFT_RE.match(label), _OWN_VERSION_RE.match(label)
    if draft:
        f.meta.update(draft=int(draft.group(1)), version=None, has_version_tag=True)
    elif version:
        f.meta.update(version=_parse_num(version.group(1)), draft=None, has_version_tag=True)


def _order_cluster(
    doc_ids: list[int],
    feats: dict[int, _DocFeatures],
    *,
    is_variant: bool = False,
    is_figure_group: bool = False,
) -> list[int]:
    """Order doc_ids oldest-first (or natural name order for loose figure/variant collections)."""
    if len(doc_ids) <= 1:
        return list(doc_ids)

    if is_figure_group:
        return sorted(doc_ids, key=lambda d: (_natural_sort_key(feats[d].meta["orig_stem"]), d))

    if is_variant:
        return sorted(doc_ids, key=lambda d: (_natural_sort_key(feats[d].doc.path), d))

    numbered_mtimes = [
        feats[d].doc.modified_at
        for d in doc_ids
        if feats[d].meta["draft"] is not None or feats[d].meta["version"] is not None
    ]
    has_drafts = any(feats[d].meta["draft"] is not None for d in doc_ids)
    has_versions = any(feats[d].meta["version"] is not None for d in doc_ids)
    draft_mtimes = [feats[d].doc.modified_at for d in doc_ids if feats[d].meta["draft"] is not None]
    v_mtimes = [feats[d].doc.modified_at for d in doc_ids if feats[d].meta["draft"] is None and feats[d].meta["version"] is not None]
    # "paper-v5.tex" beside draft1..draft15: two numberings, so the dates say which came first
    v_rank = 0.5 if draft_mtimes and v_mtimes and max(v_mtimes) < min(draft_mtimes) else 2
    min_num_mtime = min(numbered_mtimes) if numbered_mtimes else 0.0
    max_num_mtime = max(numbered_mtimes) if numbered_mtimes else 0.0

    def _sort_key(did: int) -> tuple[Any, ...]:
        f = feats[did]
        m = f.meta
        mtime = f.doc.modified_at
        note = m["note"] or ""
        sub = -1 if note.startswith("before") else (1 if note.startswith("after") else 0)

        if m["draft"] is not None:
            return (1, float(m["draft"]), sub, 0 if not m["backup"] else -0.5, mtime, f.doc.path)

        if m["version"] is not None:
            return (v_rank, float(m["version"]), sub, 0 if not m["backup"] else -0.5, mtime, f.doc.path)

        if m["backup"]:
            fv = m["folder_version"]
            if fv is not None:
                if has_drafts and not has_versions:     # "v3backup" beside draft3.tex, draft4.tex: kept after draft 3
                    return (1, float(fv), 0.5, 0, mtime, f.doc.path)
                return (2, float(fv), -0.5, -1, mtime, f.doc.path)
            return (0, mtime, 0, 0, mtime, f.doc.path)

        if m["committed"] or m["wip"] or m["copy_num"] is not None:
            return (2.5, mtime, 0, 0, mtime, f.doc.path)

        if m["final"]:
            fnum = float(m["final_num"]) if m["final_num"] is not None else 0.0
            return (4, fnum, 0, 0, mtime, f.doc.path)

        if has_versions and not has_drafts and numbered_mtimes and mtime < min_num_mtime:
            return (2, 1.0, 0, 0, mtime, f.doc.path)
        if numbered_mtimes and mtime >= max_num_mtime:
            return (3.5, mtime, 0, 0, mtime, f.doc.path)
        if has_drafts and not has_versions:
            return (3.5, mtime, 0, 0, mtime, f.doc.path)
        return (3, mtime, 0, 0, mtime, f.doc.path)

    return sorted(doc_ids, key=_sort_key)


def _choose_main(
    ordered: list[int],
    feats: dict[int, _DocFeatures],
    pinned_doc_id: int | None,
    *,
    is_figure_group: bool = False,
) -> int:
    if pinned_doc_id is not None and pinned_doc_id in ordered:
        return pinned_doc_id
    if len(ordered) == 1:
        return ordered[0]
    if is_figure_group:
        return ordered[0]

    non_backup = [
        did
        for did in ordered
        if not feats[did].meta["backup"]
        and not feats[did].meta["in_archive"]
        and not feats[did].meta["committed"]
    ]
    pool = non_backup or ordered

    max_mtime = max(feats[d].doc.modified_at for d in pool)
    clean_candidates = [d for d in pool if not feats[d].meta["has_version_tag"]]
    if clean_candidates:
        newest_clean = max(clean_candidates, key=lambda d: (ordered.index(d), feats[d].doc.modified_at))
        if newest_clean == pool[-1] or feats[newest_clean].doc.modified_at >= max_mtime - 60.0:
            return newest_clean

    return pool[-1]


def _distinguishing_non_variant_part(
    did: int,
    main_id: int,
    feats: dict[int, _DocFeatures],
) -> str | None:
    """Find the part of stem or folder that distinguishes `did` from `main_id`."""
    f = feats[did]
    fm = feats[main_id]

    # 1. Distinguishing folder component (when in a different folder than main)
    if f.meta["dir"] != fm.meta["dir"]:
        parts_f = f.meta["dir_parts"]
        parts_m = fm.meta["dir_parts"]
        common = _common_dir_prefix([parts_f, parts_m])
        extra_dirs = parts_f[len(common) :]
        if extra_dirs:
            leaf = extra_dirs[-1]
            # Check if the distinguishing folder carries a date (e.g. report-2026-04-19)
            m_d = _DATE_ANYWHERE_RE.search(leaf)
            if m_d:
                return _format_date_str(leaf)
            return _humanize_phrase(leaf, title_case=False)

    # 2. Distinguishing stem suffix/tokens (when stems differ)
    if f.core != fm.core:
        tokens_f = [t for t in re.split(r"[-_.\s]+", f.meta["orig_stem"]) if t]
        tokens_m_low = {t.lower() for t in re.split(r"[-_.\s]+", fm.meta["orig_stem"]) if t}
        shared = [t for t in tokens_f if t.lower() in tokens_m_low]
        extra = [t for t in tokens_f if t.lower() not in tokens_m_low]
        if extra:
            joined = " ".join(extra)
            if shared or joined.lower() not in _GENERIC_CORES:
                return _humanize_phrase(joined, title_case=False)

    return None


def _make_label(
    did: int,
    main_id: int,
    feats: dict[int, _DocFeatures],
    *,
    is_main: bool,
    is_variant: bool,
    variant_prefix: str,
    common_dir: list[str],
) -> str:
    f = feats[did]
    m = f.meta

    if is_variant:
        raw_tok = _distinguishing_variant_token(did, feats, variant_prefix, common_dir)
        if f.kind == "figure":
            return raw_tok
        return _humanize_phrase(raw_tok, title_case=True) or _humanize_phrase(f.core, title_case=True)

    # 1. Explicit words in the file's own stem take precedence (even inside v4backup/)
    if m["draft"] is not None:
        base = f"Draft {m['draft']}" if m["draft"] > 0 else "Draft"
        return f"{base}, {m['note']}" if m["note"] else base

    if m["version"] is not None:
        base = f"v{m['version']}"
        return f"{base}, {m['note']}" if m["note"] else base

    if m["copy_num"] is not None:
        return f"Copy ({m['copy_num']})"

    if m["committed"]:
        return "Committed"

    if m["camera_ready"]:
        return "Camera-ready"

    if m["submitted"]:
        return "Submitted"

    if m["final"]:
        if m["final_num"] is not None:
            return f"Final {m['final_num']}"
        return "Final"

    if m["wip"]:
        return "WIP"

    if m["revised"]:
        return "Revised"

    if m["date"]:
        return _format_date_str(m["date"])

    if m["note"]:
        return _humanize_phrase(m["note"], title_case=False)

    # 2. Explicit version/date from the immediate folder (when stem had no version words)
    if m["folder_date"]:
        return _format_date_str(m["folder_date"])

    if m["backup"] and m["folder_version"] is not None:
        return f"Backup of v{m['folder_version']}"

    if m["folder_version"] is not None:
        return f"v{m['folder_version']}"

    # 3. No version words anywhere: main -> "Current"; others -> distinguishing part, else mtime date
    if is_main:
        return "Current"

    dist = _distinguishing_non_variant_part(did, main_id, feats)
    if dist:
        return dist

    if m["backup"]:
        return "Backup"

    return _format_mtime_short(f.doc.modified_at)


def _cluster_title_and_kind(
    ordered: list[int],
    main_id: int,
    feats: dict[int, _DocFeatures],
    *,
    is_variant: bool,
    is_figure_group: bool,
    variant_prefix: str,
    common_dir: list[str],
) -> tuple[str, str]:
    """Choose project title and kind for a cluster."""
    main_f = feats[main_id]

    if is_figure_group or all(feats[d].kind == "figure" for d in ordered):
        if len(ordered) == 1:
            return title_for(main_f.doc), "figure"
        # "Patent filing drawings": the folder, with its parent when it is just called "drawings"
        named = [x for x in (common_dir or main_f.meta["dir_parts"])
                 if x.lower() not in _CONTAINER_DIRS and not _VERSION_FOLDER_VBACKUP_RE.match(x)
                 and not _VERSION_FOLDER_VER_RE.match(x) and not _VERSION_FOLDER_PURE_RE.match(x)]
        if named and named[-1].lower() in _FIGURE_SUBDIRS and len(named) > 1:
            return _humanize_phrase(f"{named[-2]} {named[-1].lower()}", title_case=False), "figure"
        return (_humanize_phrase(named[-1], title_case=False) if named else title_for(main_f.doc)), "figure"

    # Determine kind: template if majority/main looks like a template
    tpl_count = sum(1 for d in ordered if feats[d].is_template)
    if tpl_count >= math.ceil(0.5 * len(ordered)):
        kind = "template"
    else:
        kind = main_f.kind

    if not is_variant:
        return title_for(main_f.doc), kind

    titles = [(feats[d].doc.title or "").strip() for d in ordered]
    non_empty_titles = [t for t in titles if t]
    unique_titles = {t.lower() for t in non_empty_titles}

    # Every variant has the same real title: that is the document's name, whatever folder it is in
    if len(unique_titles) == 1 and len(non_empty_titles) == len(ordered):
        if not _PLACEHOLDER_TITLE_RE.match(non_empty_titles[0]):
            return non_empty_titles[0], kind

    # Variant cluster title: don't let one theme's title win when variants differ by theme name
    dir_lists = [feats[d].meta["dir_parts"] for d in ordered]
    spans_subfolders = any(len(dl) > len(common_dir) for dl in dir_lists)
    if spans_subfolders and common_dir:
        return _humanize_phrase(common_dir[-1], title_case=False), kind

    # Otherwise prefer shared folder name (when not a generic container) or shared stem prefix
    if common_dir and common_dir[-1].lower() not in _CONTAINER_DIRS:
        # If there's a distinct stem prefix and the folder is a broad templates folder with multiple groups,
        # prefer the stem prefix (e.g. "Resume" for resume-*.tex in Templates/)
        folder_leaf = common_dir[-1]
        if variant_prefix and _TEMPLATE_DIR_RE.search(folder_leaf):
            return _humanize_phrase(variant_prefix.rstrip("-"), title_case=False), kind
        return _humanize_phrase(folder_leaf, title_case=False), kind

    if variant_prefix:
        return _humanize_phrase(variant_prefix.rstrip("-"), title_case=False), kind

    return title_for(main_f.doc), kind


# --- Parts parent inference ---


def _infer_parent_doc_id(
    part: Doc,
    clusters: list[dict[str, Any]],
    doc_by_id: dict[int, Doc],
    core_by_id: dict[int, tuple[str, dict[str, Any]]],
) -> int | None:
    explicit = getattr(part, "parent_doc_id", None)
    if explicit is not None:
        return int(explicit)

    _pc, pmeta = core_by_id[part.id]
    p_dirs = pmeta["dir_parts"]

    # Check candidate parent folders from closest to furthest (exact dir, parent, grandparent)
    search_dirs: list[str] = []
    if p_dirs:
        search_dirs.append("/".join(p_dirs))
        search_dirs.append("/".join(p_dirs[:-1]))
        if len(p_dirs) >= 2:
            search_dirs.append("/".join(p_dirs[:-2]))
    else:
        search_dirs.append("")

    for rank_dir in search_dirs:
        matches: list[int] = []
        for cl in clusters:
            if cl.get("kind") == "figure":
                continue
            main_doc = doc_by_id[cl["main"]]
            if main_doc.computer_id != part.computer_id:
                continue
            for did in cl["doc_ids"]:
                d = doc_by_id[did]
                d_dir = core_by_id[d.id][1]["base_dir"]
                if d_dir == rank_dir:
                    matches.append(cl["main"])
                    break
        if matches:
            return min(matches)
    return None


# --- Main entry point ---


def group(
    docs: list[Doc],
    rules: Rules | None = None,
    *,
    judge: Callable[[list[Pair]], list[Any]] | None = None,
    embed: Callable[[list[str]], list[list[float]]] | None = None,
    cache: Any = None,
) -> Result:
    """Group LaTeX root documents into projects, versions, copies, parts, and merge suggestions."""
    if not docs:
        return Result(clusters=[], suggestions=[], parts=[])

    rules = rules or Rules()
    doc_by_id: dict[int, Doc] = {d.id: d for d in docs}
    core_by_id: dict[int, tuple[str, dict[str, Any]]] = {d.id: core_name(d.path) for d in docs}

    # Item 4: Separate used_as_figure documents into Result.parts (never form projects)
    part_docs = sorted((d for d in docs if d.used_as_figure), key=lambda d: d.id)
    library_docs = [d for d in docs if not d.used_as_figure]

    if not library_docs:
        return Result(
            clusters=[],
            suggestions=[],
            parts=[{"doc_id": d.id, "parent_doc_id": getattr(d, "parent_doc_id", None)} for d in part_docs],
        )

    apart_set: set[tuple[int, int]] = set()
    for u, v in rules.apart:
        if u != v:
            apart_set.add((u, v) if u < v else (v, u))

    pinned_doc_ids = set(rules.pinned_main.values())

    # Item 6: Latest modification time per project root folder for choosing which copy is shown
    folder_mtime: dict[tuple[int, str], float] = {}
    for d in library_docs:
        _core, meta = core_by_id[d.id]
        fkey = (d.computer_id, meta["base_dir"])
        prev = folder_mtime.get(fkey)
        if prev is None or d.modified_at > prev:
            folder_mtime[fkey] = d.modified_at

    # --- Step 1: Copies (identical closure_sha, unless explicitly apart) ---
    by_sha: dict[str, list[Doc]] = defaultdict(list)
    for d in sorted(library_docs, key=lambda x: x.id):
        if d.closure_sha:
            by_sha[d.closure_sha].append(d)
        else:
            by_sha[f"__no_sha_{d.id}"].append(d)

    copies_map: dict[int, list[int]] = {}
    canon_of: dict[int, int] = {}
    canonical_docs: list[Doc] = []

    def _copy_rank(d: Doc) -> tuple[Any, ...]:
        _core, meta = core_by_id[d.id]
        fm = folder_mtime.get((d.computer_id, meta["base_dir"]), d.modified_at)
        return (
            0 if d.id in pinned_doc_ids else 1,
            -fm,
            1 if (meta["backup"] or meta["in_archive"]) else 0,
            len(d.path),
            d.path,
            d.id,
        )

    for _sha, group_docs in by_sha.items():
        if len(group_docs) == 1:
            d = group_docs[0]
            canonical_docs.append(d)
            canon_of[d.id] = d.id
            continue

        ranked = sorted(group_docs, key=_copy_rank)
        reps: list[Doc] = []
        for d in ranked:
            placed = False
            for rep in reps:
                pair_key = (d.id, rep.id) if d.id < rep.id else (rep.id, d.id)
                if pair_key in apart_set:
                    continue
                conflict = False
                for existing_copy in copies_map.get(rep.id, ()):
                    pk = (d.id, existing_copy) if d.id < existing_copy else (existing_copy, d.id)
                    if pk in apart_set:
                        conflict = True
                        break
                if not conflict:
                    copies_map.setdefault(rep.id, []).append(d.id)
                    canon_of[d.id] = rep.id
                    placed = True
                    break
            if not placed:
                reps.append(d)
                canonical_docs.append(d)
                canon_of[d.id] = d.id

    canonical_docs.sort(key=lambda d: d.id)
    canon_ids = [d.id for d in canonical_docs]

    mapped_apart: list[tuple[int, int]] = []
    for u, v in rules.apart:
        cu = canon_of.get(u)
        cv = canon_of.get(v)
        if cu is not None and cv is not None and cu != cv:
            mapped_apart.append((cu, cv))

    uf = _ConstrainedUF(canon_ids, mapped_apart)

    for u, v in rules.together:
        cu = canon_of.get(u)
        cv = canon_of.get(v)
        if cu is not None and cv is not None and cu != cv:
            uf.union(cu, cv)

    # --- Step 3 & 5: Clean texts, remove boilerplate, build MinHash + features ---
    clean_lines_by_id = {d.id: _clean_text_lines(d.text) for d in canonical_docs}
    boilerplate = _detect_boilerplate_lines(canonical_docs, clean_lines_by_id, core_by_id)

    # --- Step 4: Optional embeddings ---
    embeddings = _compute_embeddings(canonical_docs, embed)

    feats: dict[int, _DocFeatures] = {}
    for d in canonical_docs:
        core, meta = core_by_id[d.id]
        feats[d.id] = _build_features(
            d, core, meta, clean_lines_by_id[d.id], boilerplate, embeddings.get(d.id)
        )

    # --- Candidate generation & scoring ---
    candidates = _generate_candidates(feats)

    strong_merges: list[tuple[float, int, int]] = []
    middle_pairs: list[tuple[float, int, int, str]] = []

    for u, v in candidates:
        if not uf.can_union(u, v):
            continue
        score, reason = _score_features(feats[u], feats[v])
        if score >= _MERGE_THRESHOLD:
            strong_merges.append((score, u, v))
        elif score >= _SUGGEST_THRESHOLD:
            # Item 5: drop noise ("Low similarity" under 0.45) and template-to-template suggestions
            if reason.lower() == "low similarity" and score < _LOW_SIM_FLOOR:
                continue
            if reason.lower() == "low similarity":
                continue
            if feats[u].is_template and feats[v].is_template:
                continue
            middle_pairs.append((score, u, v, reason))

    strong_merges.sort(key=lambda item: (-item[0], item[1], item[2]))
    for _score, u, v in strong_merges:
        uf.union(u, v)

    # --- Step 7: Variants & loose standalone drawings ---
    variant_docs, figure_group_docs = _detect_and_merge_variants(feats, uf)

    # --- Step 6: The middle (unclear cluster pairs -> judge or suggestions) ---
    best_by_cluster_pair: dict[tuple[int, int], tuple[float, int, int, str]] = {}
    for score, u, v, reason in middle_pairs:
        ru, rv = uf.find(u), uf.find(v)
        if ru == rv:
            continue
        if not uf.can_union(ru, rv):
            continue
        ckey = (ru, rv) if ru < rv else (rv, ru)
        prev = best_by_cluster_pair.get(ckey)
        if prev is None or (score, -u, -v) > (prev[0], -prev[1], -prev[2]):
            best_by_cluster_pair[ckey] = (score, u, v, reason)

    unclear = sorted(
        best_by_cluster_pair.values(), key=lambda item: (-item[0], item[1], item[2])
    )

    raw_suggestions: list[dict[str, Any]] = []

    if judge is None:
        for score, u, v, reason in unclear:
            if uf.find(u) == uf.find(v) or not uf.can_union(u, v):
                continue
            raw_suggestions.append(
                {
                    "kind": "merge",
                    "doc_ids": [u, v],
                    "score": round(score, 3),
                    "reason": reason,
                    "by": "rule",
                }
            )
    else:
        resolved: dict[tuple[int, int], Verdict | None] = {}
        to_judge_items: list[tuple[float, int, int, str]] = []
        to_judge_pairs: list[Pair] = []

        for score, u, v, reason in unclear:
            da, db = doc_by_id[u], doc_by_id[v]
            cached = _cache_get(cache, da.closure_sha, db.closure_sha)
            if cached is not None:
                resolved[(u, v)] = cached
            elif len(to_judge_pairs) < _MAX_JUDGE_PAIRS:
                to_judge_items.append((score, u, v, reason))
                to_judge_pairs.append(
                    Pair(
                        a=da,
                        b=db,
                        score=score,
                        reason=reason,
                        diff_snippets=_diff_snippets(da, db),
                    )
                )

        if to_judge_pairs:
            raw_verdicts: Any = None
            try:
                raw_verdicts = judge(to_judge_pairs)
            except Exception:
                raw_verdicts = None

            if isinstance(raw_verdicts, (list, tuple)) and len(raw_verdicts) == len(to_judge_items):
                for (_score, u, v, _reason), raw_v in zip(to_judge_items, raw_verdicts):
                    parsed = _parse_verdict(raw_v)
                    if parsed is not None:
                        resolved[(u, v)] = parsed
                        _cache_set(cache, doc_by_id[u].closure_sha, doc_by_id[v].closure_sha, parsed)

        for score, u, v, reason in unclear:
            if uf.find(u) == uf.find(v) or not uf.can_union(u, v):
                continue
            verdict = resolved.get((u, v))
            if verdict is None:
                raw_suggestions.append(
                    {
                        "kind": "merge",
                        "doc_ids": [u, v],
                        "score": round(score, 3),
                        "reason": reason,
                        "by": "rule",
                    }
                )
            elif verdict.same and verdict.confidence >= _JUDGE_CONFIDENT:
                uf.union(u, v)
            elif verdict.same:
                raw_suggestions.append(
                    {
                        "kind": "merge",
                        "doc_ids": [u, v],
                        "score": round(verdict.confidence, 3),
                        "reason": verdict.reason or reason,
                        "by": "ai",
                    }
                )
            elif verdict.confidence < 0.5:
                raw_suggestions.append(
                    {
                        "kind": "merge",
                        "doc_ids": [u, v],
                        "score": round(score, 3),
                        "reason": verdict.reason or reason,
                        "by": "ai",
                    }
                )

    # Item 5: Final deduplication — at most one (strongest) suggestion per pair of final clusters
    best_final_sugg: dict[tuple[int, int], dict[str, Any]] = {}
    for s in raw_suggestions:
        u, v = s["doc_ids"]
        ru, rv = uf.find(u), uf.find(v)
        if ru == rv:
            continue
        if feats[u].is_template and feats[v].is_template:
            continue
        ckey = (ru, rv) if ru < rv else (rv, ru)
        prev = best_final_sugg.get(ckey)
        if prev is None or s["score"] > prev["score"]:
            best_final_sugg[ckey] = s

    suggestions = sorted(best_final_sugg.values(), key=lambda s: (-s["score"], s["doc_ids"]))

    # --- Assemble clusters with stable project_id, ordering, main, relations, labels, title, kind ---
    raw_groups = uf.groups()

    pid_claims: dict[int, list[tuple[int, int, int, float, int]]] = defaultdict(list)
    for idx, c_ids in enumerate(raw_groups):
        all_d: list[Doc] = []
        for did in c_ids:
            all_d.append(doc_by_id[did])
            for copy_id in copies_map.get(did, ()):
                all_d.append(doc_by_id[copy_id])

        pid_counts: dict[int, int] = defaultdict(int)
        for d in all_d:
            if d.project_id is not None:
                pid_counts[d.project_id] += 1
        max_mtime = max(d.modified_at for d in all_d)
        for pid, cnt in pid_counts.items():
            pinned_id = rules.pinned_main.get(pid)
            has_pinned = 1 if (pinned_id is not None and canon_of.get(pinned_id) in c_ids) else 0
            pid_claims[pid].append((has_pinned, cnt, -min(c_ids), max_mtime, idx))

    cluster_candidates_pid: dict[int, list[tuple[int, int, int]]] = defaultdict(list)
    for pid, claimants in pid_claims.items():
        claimants.sort(reverse=True)
        winner_idx = claimants[0][4]
        cluster_candidates_pid[winner_idx].append((claimants[0][0], claimants[0][1], -pid))

    assigned_pid: dict[int, int | None] = {}
    for idx, _c_ids in enumerate(raw_groups):
        cands = cluster_candidates_pid.get(idx)
        if not cands:
            assigned_pid[idx] = None
            continue
        cands.sort(reverse=True)
        assigned_pid[idx] = -cands[0][2]

    clusters: list[dict[str, Any]] = []
    for idx, c_ids in enumerate(raw_groups):
        pid = assigned_pid[idx]
        is_fig_grp = len(c_ids) >= 2 and all(did in figure_group_docs or feats[did].kind == "figure" for did in c_ids)
        is_var = _is_variant_cluster(c_ids, feats, variant_docs) or is_fig_grp
        if not is_var:
            for did in c_ids:
                _heed_own_label(feats[did])
        ordered = _order_cluster(c_ids, feats, is_variant=is_var, is_figure_group=is_fig_grp)

        pinned_canon: int | None = None
        if pid is not None and pid in rules.pinned_main:
            cand_pin = canon_of.get(rules.pinned_main[pid])
            if cand_pin in c_ids:
                pinned_canon = cand_pin

        main_id = _choose_main(ordered, feats, pinned_canon, is_figure_group=is_fig_grp)
        common_dir = _common_dir_prefix([feats[d].meta["dir_parts"] for d in ordered])
        variant_prefix = (
            _common_stem_prefix([feats[d].core for d in ordered]) if is_var and not is_fig_grp else ""
        )

        relations: dict[int, str] = {}
        labels: dict[int, str] = {}
        for did in ordered:
            m = feats[did].meta
            if is_var:
                relations[did] = "variant"
            elif did == main_id:
                relations[did] = "main"
            elif m["backup"]:
                relations[did] = "backup"
            else:
                relations[did] = "draft"

            labels[did] = _make_label(
                did,
                main_id,
                feats,
                is_main=(did == main_id),
                is_variant=is_var,
                variant_prefix=variant_prefix,
                common_dir=common_dir,
            )

        cluster_copies: dict[int, list[int]] = {}
        for did in ordered:
            if did in copies_map:
                cluster_copies[did] = sorted(copies_map[did])

        cl_title, cl_kind = _cluster_title_and_kind(
            ordered,
            main_id,
            feats,
            is_variant=is_var,
            is_figure_group=is_fig_grp,
            variant_prefix=variant_prefix,
            common_dir=common_dir,
        )

        clusters.append(
            {
                "doc_ids": ordered,
                "main": main_id,
                "order": ordered,
                "relations": relations,
                "labels": labels,
                "copies": cluster_copies,
                "project_id": pid,
                "title": cl_title,
                "kind": cl_kind,
            }
        )

    # A drawing kept beside a document's own sources (a backup folder, say) is part of that document
    doc_dirs = {
        (doc_by_id[d].computer_id, "/".join(core_by_id[d][1]["dir_parts"]))
        for c in clusters if c["kind"] != "figure" for d in c["doc_ids"]
    }
    beside = [
        c for c in clusters
        if c["kind"] == "figure" and c["project_id"] is None
        and all((doc_by_id[d].computer_id, "/".join(core_by_id[d][1]["dir_parts"])) in doc_dirs for d in c["doc_ids"])
    ]
    for c in beside:
        clusters.remove(c)
        part_docs += [doc_by_id[d] for d in c["doc_ids"]] + [doc_by_id[x] for v in c["copies"].values() for x in v]

    clusters.sort(key=lambda c: (c["project_id"] is None, c["project_id"] or 0, min(c["doc_ids"])))

    parts = [
        {
            "doc_id": d.id,
            "parent_doc_id": _infer_parent_doc_id(d, clusters, doc_by_id, core_by_id),
        }
        for d in part_docs
    ]

    return Result(clusters=clusters, suggestions=suggestions, parts=parts)
