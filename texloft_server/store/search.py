"""Full-text search over the stored sources (SQLite FTS5), with line hits and marks. Only the account's own
projects and the ones shared with it; main versions first; copies are never repeated."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from ..db import Invalid, marks
from .library import Library

if TYPE_CHECKING:
    from ..core import Core

WORD = re.compile(r"[\w\\@]+", re.UNICODE)
LINE_MAX = 240
PER_FILE = 5


def fts_query(q: str) -> tuple[str, list[str]]:
    words = [w.strip("\\") for w in WORD.findall(q or "")]
    words = [w for w in words if w][:8]
    if not words:
        raise Invalid("Type a word to search for.")
    return " AND ".join('"' + w.replace('"', "") + '"*' for w in words), [w.lower() for w in words]


def line_hits(text: str, words: list[str]) -> list[tuple[int, str, list[list[int]]]]:
    out = []
    pat = re.compile("|".join(re.escape(w) for w in sorted(words, key=len, reverse=True)), re.IGNORECASE)
    for n, line in enumerate(text.split("\n"), 1):
        found = [[m.start(), m.end()] for m in pat.finditer(line)]
        if not found:
            continue
        start = 0
        if len(line) > LINE_MAX:
            start = max(0, min(found[0][0] - 60, len(line) - LINE_MAX))
            line = line[start:start + LINE_MAX]
            found = [[a - start, b - start] for a, b in found if a >= start and b <= start + LINE_MAX]
        out.append((n, line, found))
        if len(out) >= PER_FILE:
            break
    return out


class Search:
    def __init__(self, core: "Core"):
        self.core, self.db = core, core.db

    def run(self, lib: Library, q: str, project_id: Any = None, kind: str | None = None, limit: int = 40,
            start: str | None = None, end: str | None = None, by: str = "") -> dict[str, Any]:
        limit = max(1, min(200, int(limit or 40)))
        match, words = fts_query(q)
        if kind not in (None, "", "tex", "bib"):
            raise Invalid("kind must be tex or bib.")
        pids = lib.visible_project_ids()
        if project_id not in (None, ""):
            pids = [lib.project(project_id)["id"]]
        pids = lib.projects_within(pids, start, end, by)
        if not pids:
            return {"projects": [], "hits": [], "total": 0}
        vrows = self.db.q(f"SELECT v.id, v.project_id, v.user_id, p.main_version_id FROM versions v JOIN projects p ON p.id=v.project_id "
                          f"WHERE v.project_id IN ({marks(len(pids))}) AND v.copy_of IS NULL", pids)
        allowed = {r["id"]: r for r in vrows}
        rows = self.db.q("SELECT rowid, vid, path, kind, bm25(fts) AS rank FROM fts WHERE fts MATCH ? "
                         "AND (? IS NULL OR kind=?) ORDER BY rank LIMIT 2000", (match, kind or None, kind or None))
        rows = [r for r in rows if r["vid"] in allowed]
        owner_only = {r["id"] for r in vrows if r["user_id"] == lib.uid}
        rows = [r for r in rows if r["vid"] in owner_only or not str(r["path"]).startswith("../")]
        rows.sort(key=lambda r: (allowed[r["vid"]]["main_version_id"] != r["vid"], r["rank"]))
        hits: list[dict[str, Any]] = []
        total = 0
        titles: dict[int, str] = {}
        for r in rows:
            text = self.db.val("SELECT text FROM fts WHERE rowid=?", (r["rowid"],)) or ""
            found = line_hits(text, words)
            total += len(found)
            pid = allowed[r["vid"]]["project_id"]
            if pid not in titles:
                titles[pid] = self.db.val("SELECT title FROM projects WHERE id=?", (pid,)) or ""
            for n, line, mk in found:
                if len(hits) < limit:
                    hits.append({"project_id": pid, "project": titles[pid], "version_id": r["vid"], "path": r["path"],
                                 "line": n, "text": line, "marks": mk})
        like = f"%{q.strip()}%"
        prows = self.db.q(f"SELECT * FROM projects WHERE id IN ({marks(len(pids))}) AND title LIKE ? ORDER BY updated_at DESC LIMIT 6",
                          pids + [like])
        seen = {p["id"] for p in prows}
        for h in hits:
            if len(prows) >= 6:
                break
            if h["project_id"] not in seen:
                seen.add(h["project_id"])
                p = self.db.one("SELECT * FROM projects WHERE id=?", (h["project_id"],))
                if p:
                    prows.append(p)
        return {"projects": lib.projects_out(prows), "hits": hits, "total": total}

    def retrieve(self, project_id: int, question: str, limit: int = 12, owner: bool = True) -> list[dict[str, Any]]:
        """Passages for questions about one project (any version of it): lines around the best FTS hits.
        People it is shared with get nothing from files outside its folder."""
        words = [w.lower() for w in WORD.findall(question or "") if len(w) > 2][:12]
        if not words:
            return []
        match = " OR ".join('"' + w.replace('"', "") + '"*' for w in words)
        vids = self.db.col("SELECT id FROM versions WHERE project_id=? AND copy_of IS NULL", (project_id,))
        main = self.db.val("SELECT main_version_id FROM projects WHERE id=?", (project_id,))
        if not vids:
            return []
        rows = self.db.q(f"SELECT rowid, vid, path, bm25(fts) AS rank FROM fts WHERE fts MATCH ? AND vid IN ({marks(len(vids))}) "
                         "ORDER BY rank LIMIT 40", [match] + vids)
        rows = [r for r in rows if owner or not str(r["path"]).startswith(("../", "/"))]
        rows.sort(key=lambda r: (r["vid"] != main, r["rank"]))
        out: list[dict[str, Any]] = []
        seen_files: set[tuple[int, str]] = set()
        for r in rows:
            if (r["vid"], r["path"]) in seen_files and r["vid"] != main:
                continue
            seen_files.add((r["vid"], r["path"]))
            text = self.db.val("SELECT text FROM fts WHERE rowid=?", (r["rowid"],)) or ""
            lines = text.split("\n")
            scored = []
            for i, line in enumerate(lines):
                low = line.lower()
                score = sum(1 for w in words if w in low)
                if score and not line.lstrip().startswith("%"):
                    scored.append((score, i))
            scored.sort(key=lambda x: (-x[0], x[1]))
            for _s, i in scored[:4]:
                a, b = max(0, i - 2), min(len(lines), i + 3)
                out.append({"version_id": r["vid"], "path": r["path"], "line": i + 1,
                            "text": "\n".join(lines[a:b])[:900], "start": a + 1})
                if len(out) >= limit:
                    return out
        return out
