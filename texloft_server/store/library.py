"""One account's view of the server. Every lookup of a project, version, build, computer, shelf, trash entry,
suggestion, link or activity row goes through `Library(core, user_id)`, which answers 404 for anything that isn't
the account's own (or shared with it, for projects). Admins get no special view here.

It also turns rows into the API's objects (Project, Version, File, Computer, Build).
"""

from __future__ import annotations

import mimetypes
import time
from collections import defaultdict
from typing import TYPE_CHECKING, Any, Iterable
from urllib.parse import quote

from ..db import Forbidden, NotFound, iso, jload, marks
from ..timewords import within
from .paths import stem

if TYPE_CHECKING:
    from ..core import Core

TEXT_KINDS = {"root", "tex", "bib", "class", "style", "bst", "listing", "data"}
TEXT_EXTS = {"tex", "ltx", "bib", "cls", "sty", "bst", "bbx", "cbx", "lbx", "dtx", "ins", "def", "clo", "cfg", "txt",
             "md", "csv", "tsv", "dat", "py", "m", "r", "c", "h", "cpp", "java", "js", "json", "yaml", "yml", "xml",
             "lua", "sh", "tikz", "pgf", "ist", "bbl", "mk", "toml", "ini", "sql", "hs", "rs", "go", "jl", "svg"}
NEED = {"view": 0, "edit": 1, "own": 2}
RANK = {"viewer": 0, "editor": 1, "owner": 2}
ACTIVE = ("queued", "running")
OPEN_FOLDERS = ("~", "/", "~/Desktop", "~/Documents", "~/Downloads")


def lies_loose(dir_: str, roots: list[str]) -> bool:
    """A document straight in a folder that holds everything else too: nobody but the owner may edit it there."""
    return dir_ in OPEN_FOLDERS or dir_ in roots


def is_text(f: dict[str, Any]) -> bool:
    ext = f.get("path", "").rsplit(".", 1)[-1].lower() if "." in f.get("path", "") else ""
    return f.get("kind") in TEXT_KINDS or ext in TEXT_EXTS


def mime_of(path: str) -> str:
    ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
    if ext in ("tex", "ltx", "cls", "sty", "bib", "bst", "dtx", "ins", "def", "clo", "cfg", "bbl"):
        return "text/x-tex"
    return mimetypes.guess_type(path)[0] or ("text/plain" if ext in TEXT_EXTS else "application/octet-stream")


class Library:
    def __init__(self, core: "Core", user_id: int):
        self.core, self.db, self.uid = core, core.db, user_id

    # ------------------------------------------------------------------ access

    def role(self, project: dict[str, Any]) -> str | None:
        if project["user_id"] == self.uid:
            return "owner"
        return self.db.val("SELECT role FROM shares WHERE project_id=? AND user_id=?", (project["id"], self.uid))

    def _need(self, role: str | None, need: str, what: str) -> None:
        if role is None:
            raise NotFound(f"No such {what}.")
        if RANK[role] < NEED[need]:
            raise Forbidden("You can only read this project." if role == "viewer" else "Only the owner can do that.")

    def project(self, pid: Any, need: str = "view") -> dict[str, Any]:
        row = self.db.one("SELECT * FROM projects WHERE id=?", (_int(pid),))
        if not row:
            raise NotFound("No such project.")
        r = self.role(row)
        self._need(r, need, "project")
        row["role"] = r
        return row

    def version(self, vid: Any, need: str = "view") -> dict[str, Any]:
        row = self.db.one("SELECT * FROM versions WHERE id=?", (_int(vid),))
        if not row:
            raise NotFound("No such version.")
        if row["user_id"] == self.uid:
            r = "owner"
        elif row["project_id"] is not None:
            r = self.db.val("SELECT role FROM shares WHERE project_id=? AND user_id=?", (row["project_id"], self.uid))
        else:
            r = None
        self._need(r, need, "version")
        if r == "editor" and NEED[need] and lies_loose(row["dir"], jload(self.db.val(
                "SELECT roots FROM computers WHERE id=?", (row["computer_id"],)), [])):
            raise Forbidden("This version lies loose among the owner's other files, so only the owner can edit it.")
        row["role"] = r
        return row

    def build(self, bid: Any, need: str = "view") -> dict[str, Any]:
        row = self.db.one("SELECT * FROM builds WHERE id=?", (_int(bid),))
        if not row:
            raise NotFound("No such build.")
        self.version(row["version_id"], need)
        return row

    def computer(self, cid: Any, lent_ok: bool = False) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM computers WHERE id=?", (_int(cid),))
        if not row:
            raise NotFound("No such computer.")
        if row["user_id"] == self.uid:
            return row
        if lent_ok and row["lent"]:
            return row
        raise NotFound("No such computer.")

    def own(self, table: str, rid: Any, what: str) -> dict[str, Any]:
        row = self.db.one(f"SELECT * FROM {table} WHERE id=? AND user_id=?", (_int(rid), self.uid))
        if not row:
            raise NotFound(f"No such {what}.")
        return row

    def shared_ids(self) -> list[int]:
        return self.db.col("SELECT project_id FROM shares WHERE user_id=?", (self.uid,))

    def visible_project_ids(self) -> list[int]:
        return self.db.col("SELECT id FROM projects WHERE user_id=?", (self.uid,)) + self.shared_ids()

    def projects_within(self, pids: list[int], start: str | None, end: str | None, by: str = "") -> list[int]:
        """Those of `pids` made or changed in a time range: `updated` is the newest change of a source, as the lists show it."""
        where, args = within(start, end, by, self.core.changes.tz, "p.created_at",
                             "COALESCE((SELECT MAX(mtime) FROM versions WHERE project_id=p.id), p.updated_at)")
        if not where or not pids:
            return pids
        return self.db.col(f"SELECT p.id FROM projects p WHERE p.id IN ({marks(len(pids))}) AND {' AND '.join(where)}", [*pids, *args])

    def computers(self, start: str | None = None, end: str | None = None, by: str = "") -> list[dict[str, Any]]:
        where, args = within(start, end, by, self.core.changes.tz, updated="COALESCE(updated_at, created_at)")
        only = " AND ".join(["", *where])
        mine = self.db.q(f"SELECT * FROM computers WHERE user_id=?{only} ORDER BY id", (self.uid, *args))
        lent = self.db.q(f"SELECT * FROM computers WHERE lent=1 AND user_id!=?{only} ORDER BY id", (self.uid, *args))
        return mine + lent

    # ------------------------------------------------------------------ links

    def url(self, resource: str, v: Any, owner_id: int) -> str:
        return self.core.auth.signed(resource, v, owner_id)

    def pdf_url(self, v: dict[str, Any]) -> str | None:
        return self.url(f"/api/v1/versions/{v['id']}/pdf", v["pdf_sha"][:12], v["user_id"]) if v.get("pdf_sha") else None

    def cover_url(self, v: dict[str, Any] | None) -> str | None:
        if not v or not v.get("pdf_sha") or not self.core.blobs.has_thumbs([v["pdf_sha"]], "cover"):
            return None
        return self.url(f"/api/v1/versions/{v['id']}/cover", v["pdf_sha"][:12], v["user_id"])

    def thumb_url(self, v: dict[str, Any], path: str, sha: str) -> str:
        return self.url(f"/api/v1/versions/{v['id']}/thumb?path={quote(path, safe='/')}", sha[:12], v["user_id"])

    # ------------------------------------------------------------------ builds

    def last_builds(self, version_ids: Iterable[int]) -> dict[int, dict[str, Any]]:
        ids = list(version_ids)
        if not ids:
            return {}
        rows = self.db.q(f"SELECT * FROM builds WHERE id IN (SELECT MAX(id) FROM builds WHERE trigger!='compare' "
                         f"AND version_id IN ({marks(len(ids))}) GROUP BY version_id)", ids)
        return {r["version_id"]: r for r in rows}

    def build_out(self, b: dict[str, Any], problems: bool = False) -> dict[str, Any]:
        out = {"id": b["id"], "version_id": b["version_id"], "project_id": b["project_id"], "status": b["status"],
               "trigger": b["trigger"], "engine": b["engine"], "requested_by": b["requested_by"],
               "queued_at": iso(b["queued_at"]), "started_at": iso(b["started_at"]), "seconds": b["seconds"],
               "pages": b["pages"], "pdf_url": None, "pdf_sha": b["pdf_sha"], "sandboxed": bool(b["sandboxed"]),
               "errors": b["errors"], "warnings": b["warnings"], "badboxes": b["badboxes"],
               "leftovers_removed": b["leftovers_removed"], "created_at": iso(b["queued_at"]),
               "updated_at": iso(b["finished_at"] or b["started_at"] or b["queued_at"])}
        if b["pdf_sha"] and self.core.blobs.has(b["pdf_sha"]):
            out["pdf_url"] = self.url(f"/api/v1/builds/{b['id']}/pdf", b["pdf_sha"][:12], b["user_id"])
        if problems:
            out["problems"] = jload(b["problems"], [])
        return out

    # ------------------------------------------------------------------ versions

    @staticmethod
    def pdf_state(v: dict[str, Any], last: dict[str, Any] | None) -> str:
        if last and last["status"] in ACTIVE:
            return "building"
        if last and last["status"] in ("failed", "timeout") and last["queued_at"] > (v["pdf_at"] or 0):
            return "failed"
        if not v["pdf_sha"]:
            return "missing"
        return "stale" if (v["pdf_at"] or 0) + 1 < (v["mtime"] or 0) else "fresh"

    def visible_files(self, v: dict[str, Any]) -> list[dict[str, Any]]:
        return visible_files(v)

    def stack(self, p: dict[str, Any]) -> list[dict[str, Any]]:
        """A project's versions as they lie on its shelf: the main one on top, then newest to oldest. The grouping's own
        order decides, because files that came through git or an unzip all carry one date. Variants (the same thing in
        another design) have no such order, so there the dates do."""
        rows = self.db.q("SELECT * FROM versions WHERE project_id=? AND copy_of IS NULL "
                         "ORDER BY id=? DESC, CASE relation WHEN 'variant' THEN 0 ELSE ordinal END DESC, "
                         "COALESCE(edited, mtime) DESC, ordinal DESC, id DESC", (p["id"], p["main_version_id"] or 0))
        for v in rows:
            v["role"] = p["role"]
        return rows

    def versions_out(self, rows: list[dict[str, Any]], detail: bool = False) -> list[dict[str, Any]]:
        if not rows:
            return []
        ids = [r["id"] for r in rows]
        last = self.last_builds(ids)
        cids = sorted({r["computer_id"] for r in rows})
        comps = {c["id"]: c for c in self.db.q(
            f"SELECT id, name, user_id FROM computers WHERE id IN ({marks(len(cids))})", cids or [0])}
        copies: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for c in self.db.q(f"SELECT copy_of, computer_id, path, mtime, edited FROM versions WHERE copy_of IN ({marks(len(ids))})", ids):
            copies[c["copy_of"]].append(c)
        pids_v = sorted({r["project_id"] for r in rows if r["project_id"] is not None})
        projects = {p["id"]: p for p in self.db.q(
            f"SELECT id, engine, user_id FROM projects WHERE id IN ({marks(len(pids_v))})", pids_v or [0])}
        out = []
        for v in rows:
            v.setdefault("role", "owner" if v["user_id"] == self.uid else self.role_of_version(v))
            info = jload(v["info"], {}) or {}
            files = self.visible_files(v)
            lb = last.get(v["id"])
            p = projects.get(v["project_id"]) or {}
            comp = comps.get(v["computer_id"]) or {}
            o = {"id": v["id"], "project_id": v["project_id"], "computer_id": v["computer_id"],
                 "computer": comp.get("name"), "dir": v["dir"], "root": v["root"], "path": v["path"],
                 "title": info.get("title") or stem(v["root"]), "authors": info.get("authors") or [],
                 "label": v["label"] or stem(v["root"]), "label_by": v["label_by"], "relation": v["relation"],
                 "ordinal": v["ordinal"], "document_class": info.get("document_class"),
                 "class_options": info.get("class_options") or [],
                 "engine": info.get("engine") or "pdflatex", "bib": info.get("bib") or "none",
                 "words": info.get("words") or 0, "sections": info.get("sections") or 0,
                 "figures": info.get("figures") or 0, "tables": info.get("tables") or 0,
                 "equations": info.get("equations") or 0, "citations": info.get("citations") or 0,
                 "pages": v["pdf_pages"], "files": len(files),
                 "missing": sum(1 for f in files if f.get("state") == "missing"),
                 "size": sum(f.get("size") or 0 for f in files if f.get("state") != "missing"),
                 "modified_at": iso(v["edited"] or v["mtime"]), "pdf": self.pdf_state(v, lb), "pdf_url": self.pdf_url(v),
                 "pdf_sha": v["pdf_sha"], "pdf_at": iso(v["pdf_at"]), "cover_url": self.cover_url(v),
                 "last_build": self.build_out(lb) if lb else None, "change_note": v["change_note"],
                 "copies": [{"computer_id": c["computer_id"], "computer": (comps.get(c["computer_id"]) or {}).get("name")
                             or self.db.val("SELECT name FROM computers WHERE id=?", (c["computer_id"],)),
                             "path": c["path"], "modified_at": iso(c["edited"] or c["mtime"])} for c in copies.get(v["id"], [])],
                 "git": _git(v), "online": self.core.hub.online(v["computer_id"]), "removed": bool(v["removed"]),
                 "created_at": iso(v["created_at"]), "updated_at": iso(v["updated_at"])}
            if p.get("engine") and p["engine"] != "auto":
                o["engine"] = p["engine"]
            if v["role"] != "owner":
                o["copies"] = []
            if detail:
                outline = info.get("outline") or []
                todos = info.get("todos") or []
                if v["role"] != "owner":
                    outline = [x for x in outline if not str(x.get("path", "")).startswith("../")]
                    todos = [x for x in todos if not str(x.get("path", "")).startswith("../")]
                o.update({"outline": outline, "abstract": info.get("abstract") or None,
                          "packages": info.get("packages") or [], "macros": info.get("macros") or 0, "todos": todos})
            out.append(o)
        return out

    def role_of_version(self, v: dict[str, Any]) -> str | None:
        if v["user_id"] == self.uid:
            return "owner"
        return self.db.val("SELECT role FROM shares WHERE project_id=? AND user_id=?", (v["project_id"], self.uid))

    def version_out(self, v: dict[str, Any], detail: bool = False) -> dict[str, Any]:
        return self.versions_out([v], detail)[0]

    def files_out(self, v: dict[str, Any], state: str | None = None) -> dict[str, Any]:
        files = self.visible_files(v)
        can_edit = RANK.get(v.get("role") or "viewer", 0) >= 1
        shas = [f.get("sha") for f in files if f.get("sha")]
        stored = set(shas) - set(self.core.blobs.missing(shas))
        thumbs = self.core.blobs.has_thumbs(shas, "figure")
        out = []
        totals = {"used": 0, "missing": 0, "unresolved": 0, "unused": 0, "bytes": 0}
        for f in files:
            st = f.get("state") or "used"
            totals[st] = totals.get(st, 0) + 1
            if st != "missing":
                totals["bytes"] += f.get("size") or 0
            if state and st != state:
                continue
            sha = f.get("sha")
            out.append({"path": f["path"], "kind": f.get("kind") or "other", "size": f.get("size"), "sha": sha,
                        "modified_at": iso(f.get("mtime")), "mime": mime_of(f["path"]), "state": st,
                        "editable": can_edit and is_text(f) and st in ("used", "unused") and not v["removed"],
                        "stored": bool(sha and sha in stored), "used_by": f.get("used_by") or [],
                        "meta": f.get("meta") or {},
                        "thumb_url": self.thumb_url(v, f["path"], sha) if sha and sha in thumbs else None,
                        "found": (f.get("found") or []) if (v.get("role") or "owner") == "owner" else []})
        info = jload(v["info"], {}) or {}
        icons = []
        for ic in info.get("icons") or []:
            key = self.core.icon_key(ic)
            has = self.core.blobs.has_thumbs([key], "icon")
            icons.append({"command": ic.get("command"), "name": ic.get("name"), "style": ic.get("style"),
                          "package": ic.get("package"), "used_by": ic.get("used_by") or [], "count": ic.get("count") or 0,
                          "svg_url": self.url(f"/api/v1/versions/{v['id']}/icon?command={quote(ic.get('command') or '')}",
                                              key[:12], v["user_id"]) if has else None})
        return {"files": out, "icons": icons, "totals": totals}

    # ------------------------------------------------------------------ projects

    def projects_out(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not rows:
            return []
        pids = [p["id"] for p in rows]
        vs = self.db.q(f"SELECT * FROM versions WHERE project_id IN ({marks(len(pids))})", pids)
        by_p: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for v in vs:
            by_p[v["project_id"]].append(v)
        mains = [p["main_version_id"] for p in rows if p["main_version_id"]]
        last = self.last_builds(mains)
        comp_ids = sorted({v["computer_id"] for v in vs})
        comps = {c["id"]: c for c in self.db.q(f"SELECT id, name FROM computers WHERE id IN ({marks(len(comp_ids))})", comp_ids or [0])}
        shelves: dict[int, list[int]] = defaultdict(list)
        for r in self.db.q(f"SELECT sp.project_id, sp.shelf_id FROM shelf_projects sp JOIN shelves s ON s.id=sp.shelf_id "
                           f"WHERE s.user_id=? AND sp.project_id IN ({marks(len(pids))})", [self.uid] + pids):
            shelves[r["project_id"]].append(r["shelf_id"])
        shares = {r["project_id"]: r["n"] for r in self.db.q(
            f"SELECT project_id, COUNT(*) AS n FROM shares WHERE project_id IN ({marks(len(pids))}) GROUP BY project_id", pids)}
        my_roles = {r["project_id"]: r["role"] for r in self.db.q(
            f"SELECT project_id, role FROM shares WHERE user_id=? AND project_id IN ({marks(len(pids))})", [self.uid] + pids)}
        uids_p = sorted({p["user_id"] for p in rows})
        owners = {r["id"]: r for r in self.db.q(
            f"SELECT id, name, email FROM users WHERE id IN ({marks(len(uids_p))})", uids_p or [0])}
        sugg = self.suggestion_counts()
        up = sorted({p["part_of"] for p in rows if p["part_of"]})
        parents = {r["id"]: {"project_id": r["id"], "title": r["title"]} for r in self.db.q(
            f"SELECT id, title FROM projects WHERE id IN ({marks(len(up))}) AND user_id=?", (up or [0]) + [self.uid])}
        out = []
        for p in rows:
            role = "owner" if p["user_id"] == self.uid else my_roles.get(p["id"])
            if role is None:
                continue
            versions = by_p.get(p["id"], [])
            main = next((v for v in versions if v["id"] == p["main_version_id"]), None)
            if main is None and versions:
                main = max(versions, key=lambda v: v["edited"] or v["mtime"] or 0)
            info = jload(main["info"], {}) if main else {}
            info = info or {}
            lb = last.get(main["id"]) if main else None
            seen_c: dict[int, dict[str, Any]] = {}
            for v in versions:
                c = comps.get(v["computer_id"])
                if c and c["id"] not in seen_c:
                    seen_c[c["id"]] = {"id": c["id"], "name": c["name"], "online": self.core.hub.online(c["id"])}
            owner = owners.get(p["user_id"]) or {}
            files = jload(main["files"], []) if main else []
            if main:
                main = dict(main, role=role)
            out.append({
                "id": p["id"], "title": p["title"] or (stem(main["root"]) if main else "Untitled"), "kind": p["kind"],
                "kind_by": p["kind_by"], "summary": p["summary"], "role": role,
                "owner_name": None if role == "owner" else (owner.get("name") or (owner.get("email") or "").split("@")[0]),
                "shared_with": shares.get(p["id"], 0), "status": p["status"], "deadline": p["deadline"],
                "venue": p["venue"], "page_limit": p["page_limit"], "blind": bool(p["blind"]), "engine": p["engine"],
                "shell_escape": bool(p["shell_escape"]), "auto_build": bool(p["auto_build"]), "note": p["note"],
                "tags": jload(p["tags"], []), "shelf_ids": sorted(shelves.get(p["id"], [])),
                "starred": bool(p["starred"]), "hidden": bool(p["hidden"]), "part_of": parents.get(p["part_of"]),
                "main_version_id": main["id"] if main else None, "main_pinned": bool(p["main_pinned"]),
                "versions_count": sum(1 for v in versions if v["copy_of"] is None),
                "copies_count": sum(1 for v in versions if v["copy_of"] is not None),
                "computers": list(seen_c.values()), "path": main["path"] if main else None,
                "authors": info.get("authors") or [], "pages": main["pdf_pages"] if main else None,
                "words": info.get("words") if main else None, "figures": info.get("figures") or 0,
                "missing": sum(1 for f in files if f.get("state") == "missing"
                               and (role == "owner" or not f.get("path", "").startswith("../"))),
                "errors": lb["errors"] if lb else 0, "warnings": lb["warnings"] if lb else 0,
                "pdf": self.pdf_state(main, lb) if main else "missing", "cover_url": self.cover_url(main),
                "updated_at": iso(max((v["mtime"] or 0) for v in versions) if versions else p["updated_at"]),
                "built_at": iso(lb["finished_at"]) if lb and lb["status"] == "ok" else None,
                "created_at": iso(p["created_at"]),
                "suggestions": sugg.get(p["id"], 0) if role == "owner" else 0,
            })
        return out

    def project_out(self, p: dict[str, Any]) -> dict[str, Any]:
        got = self.projects_out([p])
        if not got:
            raise NotFound("No such project.")
        return got[0]

    def suggestion_rows(self, start: str | None = None, end: str | None = None) -> list[dict[str, Any]]:
        where, args = within(start, end, tz=self.core.changes.tz, created="s.created_at")
        rows = self.db.q("SELECT s.*, va.project_id AS pa, vb.project_id AS pb FROM suggestions s "
                         "JOIN versions va ON va.id=s.a JOIN versions vb ON vb.id=s.b "
                         f"WHERE {' AND '.join(['s.user_id=?', *where])} ORDER BY s.score DESC", (self.uid, *args))
        return [r for r in rows if r["pa"] and r["pb"] and r["pa"] != r["pb"]]

    def suggestion_counts(self) -> dict[int, int]:
        out: dict[int, int] = defaultdict(int)
        for r in self.suggestion_rows():
            out[r["pa"]] += 1
            out[r["pb"]] += 1
        return out

    def suggestions_out(self, project_id: int | None = None, start: str | None = None, end: str | None = None) -> list[dict[str, Any]]:
        rows = self.suggestion_rows(start, end)
        if project_id is not None:
            rows = [r for r in rows if project_id in (r["pa"], r["pb"])]
        if not rows:
            return []
        pids = sorted({r["pa"] for r in rows} | {r["pb"] for r in rows})
        ps = {p["id"]: p for p in self.db.q(f"SELECT * FROM projects WHERE id IN ({marks(len(pids))})", pids)}
        mains = {v["id"]: v for v in self.db.q(
            f"SELECT * FROM versions WHERE id IN ({marks(len(pids))})", [ps[p]["main_version_id"] or 0 for p in pids])}
        out = []
        for r in rows:
            items = []
            for pid in (r["pa"], r["pb"]):
                p = ps[pid]
                m = mains.get(p["main_version_id"] or 0)
                items.append({"id": pid, "title": p["title"], "path": m["path"] if m else None, "cover_url": self.cover_url(m)})
            out.append({"id": r["id"], "kind": r["kind"], "projects": items, "versions": [r["a"], r["b"]],
                        "score": round(r["score"], 3), "reason": r["reason"], "by": r["by"], "created_at": iso(r["created_at"])})
        return out

    # ------------------------------------------------------------------ computers

    def computer_out(self, c: dict[str, Any]) -> dict[str, Any]:
        mine = c["user_id"] == self.uid
        online = self.core.hub.online(c["id"])
        scan = self.db.one("SELECT * FROM scans WHERE computer_id=? ORDER BY id DESC LIMIT 1", (c["id"],))
        vq = "SELECT files FROM versions WHERE computer_id=? AND user_id=? AND removed=0"
        vs = self.db.q(vq, (c["id"], self.uid))
        lo = self.db.one("SELECT COUNT(*) AS n, COALESCE(SUM(size),0) AS b FROM leftovers WHERE computer_id=?", (c["id"],))
        tb = self.db.val("SELECT COALESCE(SUM(bytes),0) FROM trash WHERE computer_id=? AND user_id=? AND gone=0",
                         (c["id"], self.uid), default=0)
        tex = jload(c["tex"])
        owner = None
        if not mine:
            u = self.db.one("SELECT name, email FROM users WHERE id=?", (c["user_id"],)) or {}
            owner = u.get("name") or (u.get("email") or "").split("@")[0]
        return {
            "id": c["id"], "name": c["name"], "os": c["os"], "mine": mine, "owner": owner,
            "roots": jload(c["roots"], []) if mine else [], "ignore": jload(c["ignore"], []) if mine else [],
            "enabled": bool(c["enabled"]), "online": online, "last_seen": iso(c["last_seen"]),
            "press_version": c["press_version"], "tex": tex, "auto_scan_hours": c["auto_scan_hours"],
            "watch": bool(c["watch"]), "auto_clean": c["auto_clean"], "pdf_beside": bool(c["pdf_beside"]),
            "lent": bool(c["lent"]), "scanning": bool(scan and scan["status"] == "running" and online),
            "last_scan": scan_out(scan) if scan and mine else None,
            "counts": {"projects": self.db.val("SELECT COUNT(DISTINCT project_id) FROM versions WHERE computer_id=? AND user_id=? "
                                               "AND removed=0 AND project_id IS NOT NULL", (c["id"], self.uid), default=0),
                       "versions": sum(1 for _ in vs),
                       "files": sum(len(jload(v["files"], [])) for v in vs),
                       "leftovers": lo["n"] if mine else 0, "leftover_bytes": lo["b"] if mine else 0,
                       "trash_bytes": tb},
            "key_prefix": self.db.val("SELECT prefix FROM tokens WHERE computer_id=? AND scope='press' ORDER BY id DESC",
                                      (c["id"],)) if mine else None,
            "created_at": iso(c["created_at"]), "updated_at": iso(c["updated_at"] or c["created_at"]),
        }

    def touch_project(self, pid: int | None) -> None:
        if pid:
            self.db.x("UPDATE projects SET updated_at=? WHERE id=?", (time.time(), pid))


def visible_files(v: dict[str, Any]) -> list[dict[str, Any]]:
    """A version's files; people it is shared with don't see files outside its folder."""
    files = jload(v["files"], [])
    if v.get("role", "owner") != "owner":
        files = [f for f in files if not f.get("path", "").startswith("../")]
    return files


def scan_out(s: dict[str, Any]) -> dict[str, Any]:
    return {"id": s["id"], "computer_id": s["computer_id"], "trigger": s["trigger"], "status": s["status"],
            "started_at": iso(s["started_at"]), "finished_at": iso(s["finished_at"]),
            "counts": jload(s["counts"], {}), "error": s["error"], "created_at": iso(s["started_at"]),
            "updated_at": iso(s["finished_at"] or s["started_at"])}


def _git(v: dict[str, Any]) -> dict[str, Any] | None:
    g = jload(v.get("git"))
    if not g:
        return None
    return {"repo": g.get("repo"), "branch": g.get("branch")}


def _int(x: Any) -> int:
    try:
        return int(x)
    except (TypeError, ValueError):
        raise NotFound("Not found.") from None


def watchers(core: "Core", project_id: int | None, owner_id: int) -> list[int]:
    """Accounts that may hear about a project: its owner and the people it is shared with."""
    if not project_id:
        return [owner_id]
    return [owner_id] + core.db.col("SELECT user_id FROM shares WHERE project_id=?", (project_id,))

