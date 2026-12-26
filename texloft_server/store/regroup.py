"""The library update: after a scan, a change or an upload, read each changed version's stored sources
(`tex.parse.info`), index them for search, run `grouping.group` over the whole account in this worker thread, and
apply the clusters while keeping project ids, the person's edits and their rules (merge, split, pin, rename, dismiss).

One update runs at a time; requests arriving meanwhile are merged and run once more afterwards.
"""

from __future__ import annotations

import hashlib
import threading
import time
import traceback
from collections import Counter
from typing import TYPE_CHECKING, Any

from .. import diffing, grouping
from ..db import SYSTEM, jdump, jload, marks
from ..tex import parse
from .library import is_text, watchers
from .paths import stem

if TYPE_CHECKING:
    from ..core import Core

INDEX_KINDS = {"root": "tex", "tex": "tex", "bib": "bib"}


def key(computer_id: int, path: str) -> str:
    return f"{computer_id}:{path}"


class Cache:
    """grouping's verdict cache, kept in the database (keys are pairs of closure hashes)."""

    def __init__(self, core: "Core", prefix: str):
        self.db, self.prefix = core.db, prefix

    def _k(self, k: Any) -> str:
        return self.prefix + (":".join(k) if isinstance(k, tuple) else str(k))

    def __contains__(self, k: Any) -> bool:
        return self.db.val("SELECT 1 FROM ai_cache WHERE key=?", (self._k(k),)) is not None

    def __getitem__(self, k: Any) -> Any:
        row = self.db.val("SELECT value FROM ai_cache WHERE key=?", (self._k(k),))
        if row is None:
            raise KeyError(k)
        return jload(row)

    def __setitem__(self, k: Any, value: Any) -> None:
        self.db.x("INSERT INTO ai_cache(key, value, at) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                  (self._k(k), jdump(value), time.time()))


class Updater:
    def __init__(self, core: "Core"):
        self.core, self.db = core, core.db
        self.cond = threading.Condition()
        self.pending: dict[int, float] = {}
        self.busy = 0
        self.thread: threading.Thread | None = None
        self.stopped = False
        self.last_error: str | None = None

    def request(self, uid: int, delay: float = 1.0) -> None:
        self.db.after(lambda: self._wake(uid, delay))           # never before the change it is about is saved

    def _wake(self, uid: int, delay: float) -> None:
        with self.cond:
            self.pending[uid] = time.time() + delay
            if self.thread is None or not self.thread.is_alive():
                self.thread = threading.Thread(target=self._loop, name="texloft-update", daemon=True)
                self.thread.start()
            self.cond.notify_all()

    def wait(self, timeout: float = 60) -> bool:
        """Until nothing is pending or running (tests, the demo, the CLI)."""
        end = time.time() + timeout
        with self.cond:
            for uid in self.pending:
                self.pending[uid] = 0
            self.cond.notify_all()
            while self.pending or self.busy:
                left = end - time.time()
                if left <= 0:
                    return False
                self.cond.wait(min(left, 0.2))
        return True

    def stop(self) -> None:
        with self.cond:
            self.stopped = True
            self.cond.notify_all()

    def _loop(self) -> None:
        while True:
            with self.cond:
                while not self.stopped and (not self.pending or min(self.pending.values()) > time.time()):
                    soon = min(self.pending.values()) - time.time() if self.pending else 5
                    self.cond.wait(max(0.05, min(soon, 5)))
                if self.stopped:
                    return
                uid = min(self.pending, key=lambda u: self.pending[u])
                self.pending.pop(uid)
                self.busy += 1
            try:
                self.run(uid)
            except Exception:  # noqa: BLE001 - a bad document must not stop the updater
                self.last_error = traceback.format_exc()
                traceback.print_exc()
            finally:
                with self.cond:
                    self.busy -= 1
                    self.cond.notify_all()

    # ------------------------------------------------------------------ one account

    def run(self, uid: int) -> None:
        if not self.db.val("SELECT 1 FROM users WHERE id=?", (uid,)):
            return
        self.refresh_info(uid)
        rows = self.db.q("SELECT * FROM versions WHERE user_id=? ORDER BY id", (uid,))
        if not rows:
            return
        before = {r["id"]: r["project_id"] for r in rows}
        self.refresh_edited(rows)
        docs = self.docs(rows)
        rules = self.rules(uid, rows)
        joined = {i for pair in rules.together for i in pair}
        for d in docs:
            if d.id in joined:                      # merged by hand: never put aside as a drawing
                d.used_as_figure = False
        ai = self.core.ai
        result = grouping.group(docs, rules, judge=ai.judge if ai.can("judge") else None,
                                embed=ai.embed if ai.can("embed") else None, cache=Cache(self.core, "judge:"))
        changed = self.apply(uid, rows, result)
        self.notes(uid)
        after = {r["id"]: r["project_id"] for r in self.db.q("SELECT id, project_id FROM versions WHERE user_id=?", (uid,))}
        moved = {p for vid in after if after[vid] != before.get(vid) for p in (after[vid], before.get(vid)) if p}
        self.core.bus.publish([uid], {"type": "library.changed", "project_ids": sorted(moved | changed) or None})
        self.core.ai.after_update(uid)

    def refresh_info(self, uid: int) -> None:
        rows = self.db.q("SELECT id, user_id, root, files, info_key, copy_of FROM versions WHERE user_id=?", (uid,))
        blobs = self.core.blobs
        all_shas = [f.get("sha") for r in rows for f in jload(r["files"], []) if is_text(f) and f.get("sha")]
        stored = set(all_shas) - set(blobs.missing(all_shas))
        for r in rows:
            files = [f for f in jload(r["files"], []) if is_text(f) and f.get("sha") in stored and f.get("state") != "missing"]
            k = hashlib.sha256(jdump(sorted((f["path"], f["sha"]) for f in files)).encode()).hexdigest()[:32]
            if r["info_key"] == k:
                continue
            texts = {f["path"]: blobs.text(f["sha"]) or "" for f in files}
            if r["root"] not in texts:
                continue
            info = parse.info(texts, r["root"])
            info["body"] = parse.body_text(texts, r["root"])
            self.db.x("UPDATE versions SET info=?, info_key=? WHERE id=?", (jdump(info), k, r["id"]))
            self.index(r["id"], uid, files, texts)

    def refresh_edited(self, rows: list[dict[str, Any]]) -> None:
        """When each version itself was last written. Drafts often share a bibliography and figures: a change there makes
        every draft's PDF stale, but says nothing about which draft is newer."""
        files = {r["id"]: jload(r["files"], []) for r in rows}
        users: dict[tuple[int, str], int] = {}
        for r in rows:
            for path in {f["abs"] for f in files[r["id"]] if f.get("abs")}:
                users[r["computer_id"], path] = users.get((r["computer_id"], path), 0) + 1
        for r in rows:
            own = [f["mtime"] for f in files[r["id"]] if f.get("mtime") and f.get("state") == "used"
                   and (f.get("kind") in ("root", "tex") or users.get((r["computer_id"], f.get("abs") or ""), 0) < 2)]
            edited = max(own) if own else None
            if edited != r["edited"]:
                r["edited"] = edited
                self.db.x("UPDATE versions SET edited=? WHERE id=?", (edited, r["id"]))

    def index(self, vid: int, uid: int, files: list[dict[str, Any]], texts: dict[str, str]) -> None:
        with self.db.tx():
            self.db.x("DELETE FROM fts WHERE vid=?", (vid,))
            for f in files:
                kind = INDEX_KINDS.get(f.get("kind") or "")
                if kind and texts.get(f["path"]):
                    self.db.x("INSERT INTO fts(text, uid, vid, path, kind) VALUES(?,?,?,?,?)",
                              (texts[f["path"]], uid, vid, f["path"], kind))

    def includers(self, rows: list[dict[str, Any]]) -> dict[int, list[int]]:
        """Drawings (standalone documents) whose PDF or source another document includes: version -> those versions."""
        users: dict[tuple[int, str], list[int]] = {}
        for r in rows:
            for f in jload(r["files"], []):
                if f.get("kind") in ("figure", "tex") and f.get("abs") and f.get("state") == "used" and f["abs"] != r["path"]:
                    users.setdefault((r["computer_id"], f["abs"]), []).append(r["id"])
        out = {}
        for r in rows:
            info = jload(r["info"], {}) or {}
            if info.get("kind_hint") != "figure" and (info.get("document_class") or "") not in ("standalone", "subfiles"):
                continue
            by = users.get((r["computer_id"], f"{r['dir']}/{stem(r['root'])}.pdf"), []) + \
                users.get((r["computer_id"], r["path"]), [])
            if by:
                out[r["id"]] = by
        return out

    def docs(self, rows: list[dict[str, Any]]) -> list[grouping.Doc]:
        included = self.includers(rows)
        parts = set(self.db.col("SELECT id FROM projects WHERE part_of IS NOT NULL AND user_id=?", (rows[0]["user_id"],)))
        out = []
        for r in rows:
            info = jload(r["info"], {}) or {}
            out.append(grouping.Doc(
                id=r["id"], computer_id=r["computer_id"], path=r["path"], closure_sha=r["closure_sha"] or f"v{r['id']}",
                modified_at=r["edited"] or r["mtime"] or 0, title=info.get("title") or "", authors=info.get("authors") or [],
                kind=info.get("kind_hint") or "other", document_class=info.get("document_class") or "",
                abstract=info.get("abstract") or "",
                sections=[o.get("title") or "" for o in info.get("outline") or [] if (o.get("level") or 0) <= 2],
                text=info.get("body") or "", words=info.get("words") or 0,
                git_repo=(jload(r["git"]) or {}).get("repo"),
                project_id=None if r["project_id"] in parts else r["project_id"],
                used_as_figure=r["id"] in included,
                label=(r["label"] or "") if r["label_by"] == "you" else ""))
        return out

    def rules(self, uid: int, rows: list[dict[str, Any]]) -> grouping.Rules:
        ids = {key(r["computer_id"], r["path"]): r["id"] for r in rows}
        proj = {r["id"]: r["project_id"] for r in rows}
        out = grouping.Rules()
        for rule in self.db.q("SELECT * FROM rules WHERE user_id=? ORDER BY id", (uid,)):
            a, b = ids.get(rule["a"]), ids.get(rule["b"] or "")
            if rule["kind"] == "together" and a and b:
                out.together.append((a, b))
            elif rule["kind"] == "apart" and a and b:
                out.apart.append((a, b))
            elif rule["kind"] == "main" and a and proj.get(a):
                out.pinned_main[proj[a]] = a
        return out

    def apply(self, uid: int, rows: list[dict[str, Any]], result: grouping.Result) -> set[int]:
        by_id = {r["id"]: r for r in rows}
        projects = {p["id"]: p for p in self.db.q("SELECT * FROM projects WHERE user_id=?", (uid,))}
        rules = self.db.q("SELECT * FROM rules WHERE user_id=? AND kind IN ('title','label','relation','main')", (uid,))
        rule_val = {(r["kind"], r["a"]): r["value"] for r in rules}
        changed: set[int] = set()
        used: set[int] = set()
        now = time.time()
        was, known = {i: r["project_id"] for i, r in by_id.items()}, set(projects)
        clusters = sorted(result.clusters, key=lambda c: (c.get("project_id") is None, min(c["doc_ids"])))
        with self.db.tx():
            for cl in clusters:
                ids = [i for i in cl["doc_ids"] if i in by_id]
                if not ids:
                    continue
                pid = cl.get("project_id")
                if pid not in projects or pid in used:
                    votes = Counter(by_id[i]["project_id"] for i in ids
                                    if by_id[i]["project_id"] in projects and by_id[i]["project_id"] not in used)
                    pid = votes.most_common(1)[0][0] if votes else None
                main_id = cl.get("main") if cl.get("main") in by_id else ids[0]
                pinned = next((i for i in ids if ("main", key(by_id[i]["computer_id"], by_id[i]["path"])) in rule_val), None)
                if pinned:
                    main_id = pinned
                main = by_id[main_id]
                info = jload(main["info"], {}) or {}
                title_rule = next((rule_val[("title", key(by_id[i]["computer_id"], by_id[i]["path"]))] for i in ids
                                   if ("title", key(by_id[i]["computer_id"], by_id[i]["path"])) in rule_val), None)
                auto_title = cl.get("title") or info.get("title") or stem(main["root"])
                kind = cl.get("kind") or info.get("kind_hint") or "other"
                if pid is None:
                    pid = self.db.x("INSERT INTO projects(user_id, title, title_by, kind, created_at, updated_at) "
                                    "VALUES(?,?,?,?,?,?)", (uid, title_rule or auto_title, "you" if title_rule else "rule",
                                                            kind, now, now)).lastrowid
                    projects[pid] = self.db.one("SELECT * FROM projects WHERE id=?", (pid,)) or {}
                    changed.add(pid)
                used.add(pid)
                p = projects[pid]
                sets: dict[str, Any] = {}
                if p["title_by"] == "rule" and p["title"] != (title_rule or auto_title):
                    sets["title"] = title_rule or auto_title
                    if title_rule:
                        sets["title_by"] = "you"
                if p["kind_by"] == "rule" and p["kind"] != kind:
                    sets["kind"] = kind
                elif p["kind_by"] == "ai" and kind in ("template", "figure"):
                    sets.update(kind=kind, kind_by="rule")
                if p["main_version_id"] != main_id:
                    sets["main_version_id"] = main_id
                if bool(p["main_pinned"]) != bool(pinned):
                    sets["main_pinned"] = 1 if pinned else 0
                if p["part_of"] is not None:
                    sets["part_of"] = None
                if sets:
                    self.db.x(f"UPDATE projects SET {', '.join(f'{k}=?' for k in sets)} WHERE id=?", [*sets.values(), pid])
                    changed.add(pid)
                order = [i for i in cl.get("order") or ids if i in by_id]
                order += [i for i in ids if i not in order]
                for n, vid in enumerate(order, 1):
                    self._place(by_id[vid], pid, n, cl, rule_val, None)
                for k, cs in (cl.get("copies") or {}).items():
                    for c in cs:
                        if c in by_id and k in by_id:
                            self._place(by_id[c], pid, by_id[k]["ordinal"], cl, rule_val, k)
            changed |= self._parts(uid, result.parts, by_id, projects, used, rule_val)
            for pid, p in projects.items():
                if pid in used:
                    continue
                if not self.db.val("SELECT 1 FROM versions WHERE project_id=?", (pid,)):
                    self._fold_away(pid)
                    changed.add(pid)
            self._note(uid, by_id, was, known)
            self.suggestions(uid, result.suggestions, by_id)
        return changed

    def _note(self, uid: int, by_id: dict[int, dict[str, Any]], was: dict[int, int | None], known: set[int]) -> None:
        """Quiet lines for the documents this run made and the versions it found for those already there. Drawings
        that belong to another document get none."""
        found: dict[int, list[dict[str, Any]]] = {}
        for i, v in by_id.items():
            if v["project_id"] not in known or was[i] is None:
                found.setdefault(v["project_id"], []).append(v)
        for pid, vs in found.items():
            p = self.db.one("SELECT title, part_of FROM projects WHERE id=?", (pid,))
            if not p or p["part_of"]:
                continue
            computer = self.db.val("SELECT name FROM computers WHERE id=?", (vs[0]["computer_id"],))
            roots, new = [v["root"] for v in vs], all(was[v["id"]] is None for v in vs)
            self.core.activity.log(uid, SYSTEM, "version.found" if pid in known else "project.found",
                                   roots[0] if pid in known else p["title"], pid,
                                   {"computer": computer, "roots": roots[:20], "new": new}, quiet=True)

    def _parts(self, uid: int, parts: list[dict[str, Any]], by_id: dict[int, dict[str, Any]],
               projects: dict[int, dict[str, Any]], used: set[int], rule_val: dict) -> set[int]:
        """Drawings other documents include: each keeps a small project of its own, marked as part of its parent."""
        included = self.includers(list(by_id.values()))
        changed: set[int] = set()
        seen: dict[tuple[int | None, str], int] = {}
        now = time.time()
        for part in sorted(parts, key=lambda x: (by_id[x["doc_id"]]["project_id"] is None, x["doc_id"]) if x["doc_id"] in by_id else (True, 0)):
            v = by_id.get(part["doc_id"])
            if v is None:
                continue
            by = [by_id[i]["project_id"] for i in included.get(v["id"], []) if i in by_id and by_id[i]["project_id"] in used]
            parent = Counter(by).most_common(1)[0][0] if by else None
            if parent is None and part.get("parent_doc_id") in by_id:
                parent = by_id[part["parent_doc_id"]]["project_id"]
            same = seen.get((parent, v["closure_sha"])) if v["closure_sha"] else None
            if same is not None:
                self._place(v, by_id[same]["project_id"], 1, {}, rule_val, same)
                continue
            k = ("title", key(v["computer_id"], v["path"]))
            info = jload(v["info"], {}) or {}
            title = rule_val.get(k) or info.get("title") or stem(v["root"])
            pid = v["project_id"] if v["project_id"] in projects and v["project_id"] not in used else None
            if pid is None:
                pid = self.db.x("INSERT INTO projects(user_id, title, title_by, kind, main_version_id, part_of, created_at, updated_at) "
                                "VALUES(?,?,?,?,?,?,?,?)", (uid, title, "you" if k in rule_val else "rule", "figure", v["id"], parent,
                                                            now, now)).lastrowid
                projects[pid] = self.db.one("SELECT * FROM projects WHERE id=?", (pid,)) or {}
                changed.add(pid)
            else:
                p = projects[pid]
                want = {"part_of": parent, "main_version_id": v["id"]}
                if p["kind_by"] == "rule":
                    want["kind"] = "figure"
                if p["title_by"] == "rule":
                    want["title"] = title
                want = {a: b for a, b in want.items() if p[a] != b}
                if want:
                    self.db.x(f"UPDATE projects SET {', '.join(f'{a}=?' for a in want)} WHERE id=?", [*want.values(), pid])
                    changed.add(pid)
            used.add(pid)
            seen[(parent, v["closure_sha"])] = v["id"]
            self._place(v, pid, 1, {"relations": {v["id"]: "main"}}, rule_val, None)
        return changed

    def _place(self, v: dict[str, Any], pid: int, ordinal: int, cl: dict[str, Any], rule_val: dict, copy_of: int | None) -> None:
        k = key(v["computer_id"], v["path"])
        vid = v["id"]
        rel = rule_val.get(("relation", k)) or (cl.get("relations") or {}).get(vid) or (cl.get("relations") or {}).get(str(vid))
        label = rule_val.get(("label", k))
        auto_label = (cl.get("labels") or {}).get(vid) or (cl.get("labels") or {}).get(str(vid))
        sets = {"project_id": pid, "ordinal": ordinal, "copy_of": copy_of}
        if rel in ("main", "draft", "backup", "variant"):
            sets["relation"] = rel
        if label:
            sets.update(label=label, label_by="you")
        elif v["label_by"] != "you" and auto_label:
            sets.update(label=auto_label, label_by="rule")
        self.db.x(f"UPDATE versions SET {', '.join(f'{k2}=?' for k2 in sets)} WHERE id=?", [*sets.values(), vid])
        v.update(sets)

    def _fold_away(self, pid: int) -> None:
        """A project whose versions all went elsewhere: its tags and shelves go with the versions' new project."""
        p = self.db.one("SELECT * FROM projects WHERE id=?", (pid,))
        heir = None
        if p and p["main_version_id"]:
            heir = self.db.val("SELECT project_id FROM versions WHERE id=?", (p["main_version_id"],))
        if p and heir:
            h = self.db.one("SELECT tags, starred FROM projects WHERE id=?", (heir,)) or {}
            tags = sorted(set(jload(h.get("tags"), [])) | set(jload(p["tags"], [])))
            self.db.x("UPDATE projects SET tags=?, starred=MAX(starred, ?) WHERE id=?", (jdump(tags), p["starred"], heir))
            self.db.x("INSERT OR IGNORE INTO shelf_projects(shelf_id, project_id) SELECT shelf_id, ? FROM shelf_projects "
                      "WHERE project_id=?", (heir, pid))
            self.db.x("UPDATE builds SET project_id=? WHERE project_id=?", (heir, pid))
            self.db.x("UPDATE states SET project_id=? WHERE project_id=?", (heir, pid))
            self.db.x("UPDATE share_links SET project_id=? WHERE project_id=?", (heir, pid))
        if p and not p["part_of"]:
            into = self.db.val("SELECT title FROM projects WHERE id=?", (heir,)) if heir else None
            self.core.activity.log(p["user_id"], SYSTEM, "project.gone", p["title"], pid, {"into": into}, quiet=True)
        self.db.x("DELETE FROM projects WHERE id=?", (pid,))

    def suggestions(self, uid: int, sugg: list[dict[str, Any]], by_id: dict[int, dict[str, Any]]) -> None:
        apart = {(r["a"], r["b"]) for r in self.db.q("SELECT a, b FROM rules WHERE user_id=? AND kind='apart'", (uid,))}
        old = {(r["a"], r["b"]): r for r in self.db.q("SELECT * FROM suggestions WHERE user_id=?", (uid,))}
        keep: set[int] = set()
        new = 0
        for s in sugg:
            ids = [i for i in s.get("doc_ids") or [] if i in by_id]
            if len(ids) != 2:
                continue
            a, b = sorted(ids)
            va, vb = by_id[a], by_id[b]
            ka, kb = key(va["computer_id"], va["path"]), key(vb["computer_id"], vb["path"])
            if (ka, kb) in apart or (kb, ka) in apart or va["project_id"] == vb["project_id"]:
                continue
            if (a, b) in old:
                keep.add(old[(a, b)]["id"])
                self.db.x("UPDATE suggestions SET score=?, reason=?, by=? WHERE id=?",
                          (float(s.get("score") or 0), str(s.get("reason") or ""), s.get("by") or "rule", old[(a, b)]["id"]))
                continue
            sid = self.db.x("INSERT INTO suggestions(user_id, kind, a, b, score, reason, by, created_at) VALUES(?,?,?,?,?,?,?,?)",
                            (uid, s.get("kind") or "merge", a, b, float(s.get("score") or 0), str(s.get("reason") or ""),
                             s.get("by") or "rule", time.time())).lastrowid
            keep.add(sid)
            new += 1
        gone = [r["id"] for r in old.values() if r["id"] not in keep]
        if gone:
            self.db.x(f"DELETE FROM suggestions WHERE id IN ({marks(len(gone))})", gone)
        if new:
            count = self.db.val("SELECT COUNT(*) FROM suggestions WHERE user_id=?", (uid,), default=0)
            self.core.bus.publish([uid], {"type": "suggestion.new", "count": count})

    def notes(self, uid: int) -> None:
        """One plain line per version on what changed since the version before it (the AI may improve it later). Backups get
        one but aren't a step on the way, and variants (the same thing in another design) have no version before them."""
        rows = self.db.q("SELECT id, project_id, ordinal, relation, info, info_key, change_key FROM versions "
                         "WHERE user_id=? AND copy_of IS NULL AND project_id IS NOT NULL ORDER BY project_id, ordinal, id", (uid,))
        prev: dict[str, Any] | None = None
        for r in rows:
            if prev is None or prev["project_id"] != r["project_id"] or r["relation"] == "variant":
                if r["change_key"] is not None:
                    self.db.x("UPDATE versions SET change_note=NULL, change_key=NULL WHERE id=?", (r["id"],))
                prev = r
                continue
            k = f"{prev['info_key']}>{r['info_key']}"
            if r["change_key"] != k and r["info_key"] and prev["info_key"]:
                a = (jload(prev["info"], {}) or {}).get("body") or ""
                b = (jload(r["info"], {}) or {}).get("body") or ""
                self.db.x("UPDATE versions SET change_note=?, change_key=? WHERE id=?", (diffing.short_change(a, b), k, r["id"]))
                self.core.ai.want_note(r["id"], prev["id"], k)
            if r["relation"] != "backup":
                prev = r

    def project_changed(self, pid: int) -> None:
        p = self.db.one("SELECT id, user_id FROM projects WHERE id=?", (pid,))
        if p:
            self.core.bus.publish(watchers(self.core, pid, p["user_id"]), {"type": "project.changed", "project_id": pid})
