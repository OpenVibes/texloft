"""Changing the library by hand: project fields, pinning the main version, merging, splitting, suggestions,
version labels, shelves, shares and public links. Grouping decisions become rules keyed by computer and path so no
later scan undoes them; every change here is in the activity log and the undoable ones say how to undo them."""

from __future__ import annotations

import re
import secrets
import time
from typing import TYPE_CHECKING, Any

from ..auth import _h
from ..db import Actor, Conflict, Forbidden, Invalid, NotFound, iso, jdump, jload, marks
from ..timewords import within
from .library import Library, lies_loose, watchers
from .regroup import key

if TYPE_CHECKING:
    from ..core import Core

KINDS = ("paper", "thesis", "report", "slides", "resume", "notes", "letter", "proposal", "book", "poster", "cheatsheet",
         "figure", "template", "other")
STATUSES = ("none", "drafting", "review", "submitted", "accepted", "published", "rejected", "archived")
EDITOR_FIELDS = {"title", "status", "deadline", "venue", "page_limit", "blind", "note", "tags"}
BOOL_FIELDS = {"blind", "shell_escape", "auto_build", "starred", "hidden"}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


class Projects:
    def __init__(self, core: "Core"):
        self.core, self.db = core, core.db
        for op, fn in (("project.update", self._undo_update), ("project.main", self._undo_main),
                       ("project.merge", self._undo_merge), ("project.split", self._undo_split),
                       ("rules.drop", self._undo_rules), ("version.update", self._undo_version),
                       ("shelf.restore", self._undo_shelf)):
            core.activity.on(op, fn)

    def _changed(self, p: dict[str, Any]) -> None:
        self.core.bus.publish(watchers(self.core, p["id"], p["user_id"]), {"type": "project.changed", "project_id": p["id"]})

    def _rule(self, uid: int, kind: str, a: str, b: str | None = None, value: str | None = None) -> int:
        return self.db.x("INSERT INTO rules(user_id, kind, a, b, value, created_at) VALUES(?,?,?,?,?,?)",
                         (uid, kind, a, b, value, time.time())).lastrowid

    def _vkey(self, v: dict[str, Any]) -> str:
        return key(v["computer_id"], v["path"])

    # ------------------------------------------------------------------ fields

    def clean_fields(self, lib: Library, p: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
        sets: dict[str, Any] = {}
        for k, val in body.items():
            if val is None and k not in ("deadline", "venue", "page_limit"):
                continue
            if p["role"] != "owner" and k not in EDITOR_FIELDS:
                raise Forbidden(f"Only the owner can change {k}.")
            if k == "title":
                t = str(val).strip()[:200]
                if not t:
                    raise Invalid("The title can't be empty.")
                sets["title"] = t
            elif k == "kind":
                if val not in KINDS:
                    raise Invalid("Unknown kind.")
                sets["kind"] = val
            elif k == "status":
                if val not in STATUSES:
                    raise Invalid("Unknown status.")
                sets["status"] = val
            elif k == "deadline":
                if val is not None and not DATE_RE.match(str(val)):
                    raise Invalid("Deadlines look like 2026-12-31.")
                sets["deadline"] = val
            elif k == "venue":
                sets["venue"] = (str(val).strip()[:200] or None) if val is not None else None
            elif k == "page_limit":
                if val is not None and (not isinstance(val, int) or isinstance(val, bool) or not 0 < val < 10000):
                    raise Invalid("page_limit is a whole number of pages.")
                sets["page_limit"] = val
            elif k == "engine":
                if val not in ("auto", "pdflatex", "xelatex", "lualatex"):
                    raise Invalid("engine must be auto, pdflatex, xelatex or lualatex.")
                sets["engine"] = val
            elif k in BOOL_FIELDS:
                sets[k] = 1 if val else 0
            elif k == "note":
                sets["note"] = str(val)[:20000]
            elif k == "tags":
                if not isinstance(val, list):
                    raise Invalid("tags is a list of words.")
                sets["tags"] = jdump(sorted({str(t).strip()[:40] for t in val if str(t).strip()})[:30])
            elif k == "shelf_ids":
                if not isinstance(val, list):
                    raise Invalid("shelf_ids is a list.")
                ids = sorted({int(x) for x in val})
                for sid in ids:
                    lib.own("shelves", sid, "shelf")
                sets["shelf_ids"] = ids
            else:
                raise Invalid(f"{k} can't be changed here.")
        return sets

    def snapshot(self, lib: Library, p: dict[str, Any], keys: list[str]) -> dict[str, Any]:
        out = {}
        for k in keys:
            if k == "shelf_ids":
                out[k] = sorted(self.db.col("SELECT sp.shelf_id FROM shelf_projects sp JOIN shelves s ON s.id=sp.shelf_id "
                                            "WHERE sp.project_id=? AND s.user_id=?", (p["id"], lib.uid)))
            else:
                out[k] = p[k]
        return out

    def update(self, lib: Library, pid: Any, body: dict[str, Any], actor: Actor, log: bool = True) -> dict[str, Any]:
        p = lib.project(pid, "edit")
        sets = self.clean_fields(lib, p, {k: v for k, v in body.items() if k != "force"})
        if not sets:
            return p
        before = self.snapshot(lib, p, list(sets))
        if "title" in sets:
            sets["title_by"] = "you"
        if "kind" in sets:
            sets["kind_by"] = "you"
        with self.db.tx():
            shelves = sets.pop("shelf_ids", None)
            if shelves is not None:
                self.db.x("DELETE FROM shelf_projects WHERE project_id=? AND shelf_id IN (SELECT id FROM shelves WHERE user_id=?)",
                          (p["id"], lib.uid))
                for sid in shelves:
                    self.db.x("INSERT OR IGNORE INTO shelf_projects(shelf_id, project_id) VALUES(?,?)", (sid, p["id"]))
            if sets:
                self.db.x(f"UPDATE projects SET {', '.join(f'{k}=?' for k in sets)}, updated_at=? WHERE id=?",
                          [*sets.values(), time.time(), p["id"]])
            if "title" in sets and p["main_version_id"]:
                v = self.db.one("SELECT * FROM versions WHERE id=?", (p["main_version_id"],))
                if v:
                    self.db.x("DELETE FROM rules WHERE user_id=? AND kind='title' AND a=?", (p["user_id"], self._vkey(v)))
                    self._rule(p["user_id"], "title", self._vkey(v), value=sets["title"])
            after = lib.project(p["id"])
            if log:
                fields = sorted(before)
                self.core.activity.log(p["user_id"], actor, "project.update", after["title"], p["id"],
                                       {"fields": fields},
                                       {"op": "project.update", "project_id": p["id"], "before": before,
                                        "after": self.snapshot(lib, after, fields)})
        self._changed(after)
        return after

    def _undo_update(self, lib: Library, u: dict[str, Any], force: bool, a: Actor) -> dict[str, Any]:
        p = lib.project(u["project_id"], "edit")
        now = self.snapshot(lib, p, list(u["after"]))
        if now != u["after"] and not force:
            raise Conflict("The project changed again since. Undo anyway with force.")
        before = dict(u["before"])
        if "tags" in before and isinstance(before["tags"], str):
            before["tags"] = jload(before["tags"], [])
        for k in BOOL_FIELDS:
            if k in before:
                before[k] = bool(before[k])
        self.update(lib, p["id"], before, a, log=False)
        return {"project_id": p["id"]}

    # ------------------------------------------------------------------ main version

    def pin(self, lib: Library, pid: Any, version_id: Any, actor: Actor) -> dict[str, Any]:
        p = lib.project(pid, "own")
        vs = self.db.q("SELECT * FROM versions WHERE project_id=?", (p["id"],))
        keys = [self._vkey(v) for v in vs]
        old_rules = self.db.q(f"SELECT * FROM rules WHERE user_id=? AND kind='main' AND a IN ({marks(len(keys))})",
                              [lib.uid] + keys)
        before = {"main_version_id": p["main_version_id"], "main_pinned": p["main_pinned"]}
        with self.db.tx():
            self.db.x(f"DELETE FROM rules WHERE user_id=? AND kind='main' AND a IN ({marks(len(keys))})", [lib.uid] + keys)
            if version_id is None:
                self.db.x("UPDATE projects SET main_pinned=0 WHERE id=?", (p["id"],))
                target = "automatic"
            else:
                v = next((x for x in vs if x["id"] == _int(version_id) and x["copy_of"] is None), None)
                if not v:
                    raise NotFound("That version isn't in this project.")
                self._rule(lib.uid, "main", self._vkey(v))
                self.db.x("UPDATE projects SET main_version_id=?, main_pinned=1 WHERE id=?", (v["id"], p["id"]))
                target = v["label"] or v["root"]
            self.core.activity.log(lib.uid, actor, "project.main", f"{p['title']}: {target}", p["id"], {"version_id": version_id},
                                   {"op": "project.main", "project_id": p["id"], "before": before, "rules": old_rules})
        self.core.updater.request(lib.uid, delay=0.2)
        out = lib.project(p["id"])
        self._changed(out)
        return out

    def _undo_main(self, lib: Library, u: dict[str, Any], force: bool, a: Actor) -> dict[str, Any]:
        p = lib.project(u["project_id"], "own")
        vs = self.db.q("SELECT computer_id, path FROM versions WHERE project_id=?", (p["id"],))
        keys = [self._vkey(v) for v in vs]
        with self.db.tx():
            self.db.x(f"DELETE FROM rules WHERE user_id=? AND kind='main' AND a IN ({marks(len(keys))})", [lib.uid] + keys)
            for r in u["rules"]:
                self._rule(lib.uid, "main", r["a"])
            self.db.x("UPDATE projects SET main_version_id=?, main_pinned=? WHERE id=?",
                      (u["before"]["main_version_id"], u["before"]["main_pinned"], p["id"]))
        self.core.updater.request(lib.uid, delay=0.2)
        return {"project_id": p["id"]}

    # ------------------------------------------------------------------ merge and split

    def merge(self, lib: Library, project_ids: list[Any], into: Any, actor: Actor, why: str = "merge") -> dict[str, Any]:
        ids = sorted({_int(x) for x in project_ids or []} | {_int(into)})
        if len(ids) < 2:
            raise Invalid("Pick at least two projects to merge.")
        ps = {i: lib.project(i, "own") for i in ids}
        into_p = ps[_int(into)]
        others = [ps[i] for i in ids if i != into_p["id"]]
        into_vs = self.db.q("SELECT * FROM versions WHERE project_id=? AND copy_of IS NULL", (into_p["id"],))
        anchor = next((v for v in into_vs if v["id"] == into_p["main_version_id"]), into_vs[0] if into_vs else None)
        moved: dict[int, int] = {}
        rules_added: list[int] = []
        apart_removed: list[dict[str, Any]] = []
        with self.db.tx():
            for o in others:
                vs = self.db.q("SELECT * FROM versions WHERE project_id=?", (o["id"],))
                for v in vs:
                    moved[v["id"]] = o["id"]
                    if anchor and v["copy_of"] is None:
                        a, b = self._vkey(anchor), self._vkey(v)
                        for r in self.db.q("SELECT * FROM rules WHERE user_id=? AND kind='apart' AND ((a=? AND b=?) OR (a=? AND b=?))",
                                           (lib.uid, a, b, b, a)):
                            apart_removed.append(r)
                            self.db.x("DELETE FROM rules WHERE id=?", (r["id"],))
                        rules_added.append(self._rule(lib.uid, "together", a, b))
                self.db.x("UPDATE versions SET project_id=? WHERE project_id=?", (into_p["id"], o["id"]))
                self.db.x("UPDATE builds SET project_id=? WHERE project_id=?", (into_p["id"], o["id"]))
                self.db.x("UPDATE states SET project_id=? WHERE project_id=?", (into_p["id"], o["id"]))
                self.db.x("UPDATE share_links SET project_id=? WHERE project_id=?", (into_p["id"], o["id"]))
                self.db.x("INSERT OR IGNORE INTO shelf_projects(shelf_id, project_id) SELECT shelf_id, ? FROM shelf_projects "
                          "WHERE project_id=?", (into_p["id"], o["id"]))
            gone = [dict(o) for o in others]
            for o in gone:
                o.pop("role", None)
                o["shelves"] = self.db.col("SELECT shelf_id FROM shelf_projects WHERE project_id=?", (o["id"],))
                o["shares"] = self.db.q("SELECT user_id, role, created_at FROM shares WHERE project_id=?", (o["id"],))
                self.db.x("DELETE FROM projects WHERE id=?", (o["id"],))
            self.db.x("DELETE FROM suggestions WHERE user_id=? AND a IN (SELECT id FROM versions WHERE project_id=?) "
                      "AND b IN (SELECT id FROM versions WHERE project_id=?)", (lib.uid, into_p["id"], into_p["id"]))
            self.core.activity.log(lib.uid, actor, f"project.{why}", f"{len(ids)} projects into {into_p['title']}", into_p["id"],
                                   {"projects": ids},
                                   {"op": "project.merge", "into": into_p["id"], "moved": moved, "gone": gone,
                                    "rules": rules_added, "apart": apart_removed})
        self.core.updater.request(lib.uid, delay=0.2)
        self.core.bus.publish([lib.uid], {"type": "library.changed", "project_ids": ids})
        return lib.project(into_p["id"])

    def _undo_merge(self, lib: Library, u: dict[str, Any], force: bool, a: Actor) -> dict[str, Any]:
        lib.project(u["into"], "own")
        with self.db.tx():
            for o in u["gone"]:
                shelves, shares = o.pop("shelves", []), o.pop("shares", [])
                cols = list(o)
                self.db.x(f"INSERT INTO projects({', '.join(cols)}) VALUES({marks(len(cols))})", [o[c] for c in cols])
                for sid in shelves:
                    self.db.x("INSERT OR IGNORE INTO shelf_projects(shelf_id, project_id) SELECT id, ? FROM shelves "
                              "WHERE id=? AND user_id=?", (o["id"], sid, lib.uid))
                for s in shares:
                    self.db.x("INSERT OR IGNORE INTO shares(project_id, user_id, role, created_at) SELECT ?, id, ?, ? FROM users "
                              "WHERE id=?", (o["id"], s["role"], s["created_at"], s["user_id"]))
            for vid, pid in u["moved"].items():
                self.db.x("UPDATE versions SET project_id=? WHERE id=? AND user_id=?", (pid, int(vid), lib.uid))
                self.db.x("UPDATE builds SET project_id=? WHERE version_id=?", (pid, int(vid)))
                self.db.x("UPDATE states SET project_id=? WHERE version_id=?", (pid, int(vid)))
                self.db.x("UPDATE share_links SET project_id=? WHERE version_id=?", (pid, int(vid)))
            self._drop_rules(lib.uid, u["rules"])
            for r in u.get("apart") or []:
                self._rule(lib.uid, "apart", r["a"], r["b"])
        self.core.updater.request(lib.uid, delay=0.2)
        self.core.bus.publish([lib.uid], {"type": "library.changed", "project_ids": None})
        return {"projects": [u["into"]] + [o["id"] for o in u["gone"]]}

    def _drop_rules(self, uid: int, ids: list[int]) -> None:
        if ids:
            self.db.x(f"DELETE FROM rules WHERE user_id=? AND id IN ({marks(len(ids))})", [uid] + list(ids))

    def split(self, lib: Library, pid: Any, version_ids: list[Any], title: str | None, actor: Actor) -> dict[str, Any]:
        p = lib.project(pid, "own")
        vs = self.db.q("SELECT * FROM versions WHERE project_id=?", (p["id"],))
        want = {_int(x) for x in version_ids or []}
        out_vs = [v for v in vs if v["id"] in want or v["copy_of"] in want]
        stay = [v for v in vs if v not in out_vs and v["copy_of"] is None]
        if not want or not {v["id"] for v in out_vs} >= want:
            raise Invalid("Pick versions of this project to split off.")
        if not stay:
            raise Invalid("Leave at least one version in the project.")
        main = max((v for v in out_vs if v["copy_of"] is None), key=lambda v: v["edited"] or v["mtime"] or 0)
        info = jload(main["info"], {}) or {}
        new_title = (title or "").strip()[:200] or f"{info.get('title') or main['root']} ({main['label'] or 'split'})"
        rules: list[int] = []
        with self.db.tx():
            now = time.time()
            npid = self.db.x("INSERT INTO projects(user_id, title, title_by, kind, kind_by, main_version_id, created_at, "
                             "updated_at) VALUES(?,?,?,?,?,?,?,?)",
                             (lib.uid, new_title, "you", p["kind"], p["kind_by"], main["id"], now, now)).lastrowid
            for v in out_vs:
                self.db.x("UPDATE versions SET project_id=? WHERE id=?", (npid, v["id"]))
                self.db.x("UPDATE builds SET project_id=? WHERE version_id=?", (npid, v["id"]))
                self.db.x("UPDATE states SET project_id=? WHERE version_id=?", (npid, v["id"]))
            canon_out = [v for v in out_vs if v["copy_of"] is None]
            for v in canon_out:
                for s in stay:
                    rules.append(self._rule(lib.uid, "apart", self._vkey(v), self._vkey(s)))
                if v["id"] != main["id"]:
                    rules.append(self._rule(lib.uid, "together", self._vkey(main), self._vkey(v)))
            rules.append(self._rule(lib.uid, "title", self._vkey(main), value=new_title))
            if p["main_version_id"] in {v["id"] for v in out_vs}:
                self.db.x("UPDATE projects SET main_version_id=?, main_pinned=0 WHERE id=?", (stay[0]["id"], p["id"]))
            self.core.activity.log(lib.uid, actor, "project.split", f"{new_title} from {p['title']}", p["id"],
                                   {"new_project_id": npid, "versions": sorted(want)},
                                   {"op": "project.split", "from": p["id"], "new": npid, "versions": [v["id"] for v in out_vs],
                                    "rules": rules, "main_before": p["main_version_id"]}, title=new_title)
        self.core.updater.request(lib.uid, delay=0.2)
        self.core.bus.publish([lib.uid], {"type": "library.changed", "project_ids": [p["id"], npid]})
        return lib.project(npid)

    def _undo_split(self, lib: Library, u: dict[str, Any], force: bool, a: Actor) -> dict[str, Any]:
        p = lib.project(u["from"], "own")
        with self.db.tx():
            for vid in u["versions"]:
                self.db.x("UPDATE versions SET project_id=? WHERE id=? AND user_id=?", (p["id"], vid, lib.uid))
                self.db.x("UPDATE builds SET project_id=? WHERE version_id=?", (p["id"], vid))
                self.db.x("UPDATE states SET project_id=? WHERE version_id=?", (p["id"], vid))
            self.db.x("DELETE FROM projects WHERE id=? AND user_id=? AND NOT EXISTS (SELECT 1 FROM versions WHERE project_id=?)",
                      (u["new"], lib.uid, u["new"]))
            self._drop_rules(lib.uid, u["rules"])
            self.db.x("UPDATE projects SET main_version_id=? WHERE id=?", (u["main_before"], p["id"]))
        self.core.updater.request(lib.uid, delay=0.2)
        self.core.bus.publish([lib.uid], {"type": "library.changed", "project_ids": [p["id"], u["new"]]})
        return {"project_id": p["id"]}

    # ------------------------------------------------------------------ suggestions

    def _suggestion(self, lib: Library, sid: Any) -> dict[str, Any]:
        s = lib.own("suggestions", sid, "suggestion")
        va = self.db.one("SELECT * FROM versions WHERE id=? AND user_id=?", (s["a"], lib.uid))
        vb = self.db.one("SELECT * FROM versions WHERE id=? AND user_id=?", (s["b"], lib.uid))
        if not va or not vb or not va["project_id"] or not vb["project_id"]:
            raise NotFound("That suggestion is out of date.")
        return dict(s, va=va, vb=vb)

    def accept(self, lib: Library, sid: Any, actor: Actor) -> dict[str, Any]:
        s = self._suggestion(lib, sid)
        pa, pb = s["va"]["project_id"], s["vb"]["project_id"]
        if pa == pb:
            self.db.x("DELETE FROM suggestions WHERE id=?", (s["id"],))
            return lib.project(pa)
        count = {pid: self.db.val("SELECT COUNT(*) FROM versions WHERE project_id=?", (pid,), default=0) for pid in (pa, pb)}
        into = pa if (count[pa], -pa) >= (count[pb], -pb) else pb
        with self.db.tx():
            self.db.x("DELETE FROM suggestions WHERE id=?", (s["id"],))
            return self.merge(lib, [pa, pb], into, actor, why="accept")

    def dismiss(self, lib: Library, sid: Any, actor: Actor) -> dict[str, Any]:
        s = self._suggestion(lib, sid)
        with self.db.tx():
            rid = self._rule(lib.uid, "apart", self._vkey(s["va"]), self._vkey(s["vb"]))
            self.db.x("DELETE FROM suggestions WHERE id=?", (s["id"],))
            self.core.activity.log(lib.uid, actor, "suggestion.dismiss",
                                   f"{s['va']['root']} and {s['vb']['root']} stay apart", s["va"]["project_id"],
                                   {"versions": [s["a"], s["b"]]}, {"op": "rules.drop", "rules": [rid]})
        self.core.updater.request(lib.uid, delay=0.2)
        return {"ok": True}

    def _undo_rules(self, lib: Library, u: dict[str, Any], force: bool, a: Actor) -> dict[str, Any]:
        self._drop_rules(lib.uid, u["rules"])
        self.core.updater.request(lib.uid, delay=0.2)
        return {"rules": len(u["rules"])}

    # ------------------------------------------------------------------ versions

    def update_version(self, lib: Library, vid: Any, body: dict[str, Any], actor: Actor, log: bool = True) -> dict[str, Any]:
        v = lib.version(vid, "own")
        before = {"label": v["label"], "label_by": v["label_by"], "relation": v["relation"]}
        k = self._vkey(v)
        with self.db.tx():
            if body.get("label") is not None:
                label = str(body["label"]).strip()[:120]
                self.db.x("DELETE FROM rules WHERE user_id=? AND kind='label' AND a=?", (lib.uid, k))
                if label:
                    self._rule(lib.uid, "label", k, value=label)
                    self.db.x("UPDATE versions SET label=?, label_by='you' WHERE id=?", (label, v["id"]))
                else:
                    self.db.x("UPDATE versions SET label_by='rule' WHERE id=?", (v["id"],))
            if body.get("relation") is not None:
                if body["relation"] not in ("main", "draft", "backup", "variant"):
                    raise Invalid("relation must be main, draft, backup or variant.")
                self.db.x("DELETE FROM rules WHERE user_id=? AND kind='relation' AND a=?", (lib.uid, k))
                self._rule(lib.uid, "relation", k, value=body["relation"])
                self.db.x("UPDATE versions SET relation=? WHERE id=?", (body["relation"], v["id"]))
            if log:
                self.core.activity.log(lib.uid, actor, "version.update", v["label"] or v["root"], v["project_id"],
                                       {"version_id": v["id"], **{x: body[x] for x in ("label", "relation") if x in body}},
                                       {"op": "version.update", "version_id": v["id"], "before": before})
        self.core.updater.request(lib.uid, delay=0.5)
        return lib.version(v["id"])

    def _undo_version(self, lib: Library, u: dict[str, Any], force: bool, a: Actor) -> dict[str, Any]:
        v = lib.version(u["version_id"], "own")
        k = self._vkey(v)
        b = u["before"]
        with self.db.tx():
            self.db.x("DELETE FROM rules WHERE user_id=? AND kind IN ('label','relation') AND a=?", (lib.uid, k))
            if b["label_by"] == "you":
                self._rule(lib.uid, "label", k, value=b["label"])
            self.db.x("UPDATE versions SET label=?, label_by=?, relation=? WHERE id=?",
                      (b["label"], b["label_by"], b["relation"], v["id"]))
        self.core.updater.request(lib.uid, delay=0.5)
        return {"version_id": v["id"]}

    # ------------------------------------------------------------------ shelves

    def shelves(self, lib: Library, start: str | None = None, end: str | None = None, by: str = "") -> list[dict[str, Any]]:
        where, args = within(start, end, by, self.core.changes.tz, updated="COALESCE(updated_at, created_at)")
        out = []
        for s in self.db.q(f"SELECT * FROM shelves WHERE {' AND '.join(['user_id=?', *where])} ORDER BY name COLLATE NOCASE",
                           (lib.uid, *args)):
            pids = self.db.col("SELECT sp.project_id FROM shelf_projects sp JOIN projects p ON p.id=sp.project_id "
                               "WHERE sp.shelf_id=? ORDER BY p.updated_at DESC", (s["id"],))
            pids = [pid for pid in pids if self._can_see(lib, pid)]
            covers = []
            for pid in pids:
                mv = self.db.one("SELECT v.* FROM versions v JOIN projects p ON p.main_version_id=v.id WHERE p.id=?", (pid,))
                url = lib.cover_url(mv)
                if url:
                    covers.append(url)
                if len(covers) == 3:
                    break
            out.append({"id": s["id"], "name": s["name"], "color": s["color"], "projects": len(pids), "covers": covers,
                        "created_at": iso(s["created_at"]), "updated_at": iso(s["updated_at"] or s["created_at"])})
        return out

    def _can_see(self, lib: Library, pid: int) -> bool:
        try:
            lib.project(pid)
            return True
        except NotFound:
            return False

    def shelf_fields(self, body: dict[str, Any]) -> dict[str, Any]:
        sets: dict[str, Any] = {}
        if "name" in body:
            name = str(body.get("name") or "").strip()[:80]
            if not name:
                raise Invalid("Give the shelf a name.")
            sets["name"] = name
        if "color" in body:
            c = body.get("color")
            if c is not None and not COLOR_RE.match(str(c)):
                raise Invalid("color is like #9ADCF0.")
            sets["color"] = c
        return sets

    def add_shelf(self, lib: Library, body: dict[str, Any], actor: Actor) -> dict[str, Any]:
        sets = self.shelf_fields(body)
        if "name" not in sets:
            raise Invalid("Give the shelf a name.")
        now = time.time()
        with self.db.tx():
            sid = self.db.x("INSERT INTO shelves(user_id, name, color, created_at, updated_at) VALUES(?,?,?,?,?)",
                            (lib.uid, sets["name"], sets.get("color"), now, now)).lastrowid
            self.core.activity.log(lib.uid, actor, "shelf.create", sets["name"], object=f"shelf:{sid}")
        return next(s for s in self.shelves(lib) if s["id"] == sid)

    def edit_shelf(self, lib: Library, sid: Any, body: dict[str, Any], actor: Actor) -> dict[str, Any]:
        s = lib.own("shelves", sid, "shelf")
        sets = self.shelf_fields(body)
        if any(sets[k] != s[k] for k in sets):
            with self.db.tx():
                self.db.x(f"UPDATE shelves SET {', '.join(f'{k}=?' for k in sets)}, updated_at=? WHERE id=?",
                          [*sets.values(), time.time(), s["id"]])
                was = s["name"] if sets.get("name", s["name"]) != s["name"] else None
                self.core.activity.log(lib.uid, actor, "shelf.update", sets.get("name") or s["name"], None, {"was": was},
                                       object=f"shelf:{s['id']}", quiet=True)
        return next(x for x in self.shelves(lib) if x["id"] == s["id"])

    def delete_shelf(self, lib: Library, sid: Any, actor: Actor) -> None:
        s = lib.own("shelves", sid, "shelf")
        members = self.db.col("SELECT project_id FROM shelf_projects WHERE shelf_id=?", (s["id"],))
        with self.db.tx():
            self.db.x("DELETE FROM shelves WHERE id=?", (s["id"],))
            self.core.activity.log(lib.uid, actor, "shelf.delete", s["name"], None, {"projects": len(members)},
                                   {"op": "shelf.restore", "shelf": s, "projects": members})

    def _undo_shelf(self, lib: Library, u: dict[str, Any], force: bool, a: Actor) -> dict[str, Any]:
        s = u["shelf"]
        if s["user_id"] != lib.uid:
            raise NotFound("No such shelf.")
        with self.db.tx():
            self.db.x("INSERT INTO shelves(id, user_id, name, color, created_at) VALUES(?,?,?,?,?)",
                      (s["id"], s["user_id"], s["name"], s["color"], s["created_at"]))
            for pid in u["projects"]:
                self.db.x("INSERT OR IGNORE INTO shelf_projects(shelf_id, project_id) SELECT ?, id FROM projects WHERE id=?",
                          (s["id"], pid))
        return {"shelf_id": s["id"]}

    def shelf_projects(self, lib: Library, sid: Any, add: list[Any], remove: list[Any], actor: Actor) -> dict[str, Any]:
        s = lib.own("shelves", sid, "shelf")
        with self.db.tx():
            put = [self.db.x("INSERT OR IGNORE INTO shelf_projects(shelf_id, project_id) VALUES(?,?)",
                             (s["id"], lib.project(pid)["id"])).rowcount for pid in add or []]
            gone = [self.db.x("DELETE FROM shelf_projects WHERE shelf_id=? AND project_id=?", (s["id"], _int(pid))).rowcount
                    for pid in remove or []]
            if sum(put) + sum(gone):
                self.db.x("UPDATE shelves SET updated_at=? WHERE id=?", (time.time(), s["id"]))
                self.core.activity.log(lib.uid, actor, "shelf.update", s["name"], None, {"add": sum(put), "remove": sum(gone)},
                                       object=f"shelf:{s['id']}", quiet=True)
        return next(x for x in self.shelves(lib) if x["id"] == s["id"])

    # ------------------------------------------------------------------ shares and links

    def shares(self, p: dict[str, Any]) -> list[dict[str, Any]]:
        return [{"user_id": r["user_id"], "name": r["name"] or r["email"].split("@")[0], "email": r["email"], "role": r["role"]}
                for r in self.db.q("SELECT s.user_id, s.role, u.name, u.email FROM shares s JOIN users u ON u.id=s.user_id "
                                   "WHERE s.project_id=? ORDER BY u.email", (p["id"],))]

    def share(self, lib: Library, pid: Any, email: str, role: str, actor: Actor) -> list[dict[str, Any]]:
        p = lib.project(pid, "own")
        if role not in ("viewer", "editor"):
            raise Invalid("role must be viewer or editor.")
        u = self.core.auth.find_user(email)
        if not u or u["disabled"]:
            raise NotFound("There's no account with that email on this server.")
        if u["id"] == lib.uid:
            raise Invalid("That's you.")
        if role == "editor":
            self._ready_for_editors(p)
        with self.db.tx():
            self.db.x("INSERT INTO shares(project_id, user_id, role, created_at) VALUES(?,?,?,?) "
                      "ON CONFLICT(project_id, user_id) DO UPDATE SET role=excluded.role", (p["id"], u["id"], role, time.time()))
            self.core.activity.log(lib.uid, actor, "project.share", f"{p['title']} with {u['email']}", p["id"], {"role": role})
        self.core.bus.publish([u["id"]], {"type": "library.changed", "project_ids": [p["id"]]})
        return self.shares(p)

    def _ready_for_editors(self, p: dict[str, Any]) -> None:
        """An editor reaches the document's folder and nothing else. The files outside it that the document uses now
        are noted, and builds read only those: text an editor adds later can't pull in anything more."""
        vs = self.db.q("SELECT v.dir, v.files, c.roots FROM versions v JOIN computers c ON c.id=v.computer_id "
                       "WHERE v.project_id=? AND v.removed=0", (p["id"],))
        for v in vs:
            if lies_loose(v["dir"], jload(v["roots"], [])):
                raise Invalid(f"This document lies loose in {v['dir']}. Give it a folder of its own before someone else edits it.")
        if not self.db.val("SELECT 1 FROM shares WHERE project_id=? AND role='editor'", (p["id"],)):
            outside = sorted({f["abs"] for v in vs for f in jload(v["files"], [])
                              if f.get("path", "").startswith(("../", "/")) and f.get("abs") and f.get("state") == "used"})
            self.db.x("UPDATE projects SET outside=? WHERE id=?", (jdump(outside), p["id"]))

    def unshare(self, lib: Library, pid: Any, user_id: Any, actor: Actor) -> None:
        p = lib.project(pid, "own")
        with self.db.tx():
            if not self.db.x("DELETE FROM shares WHERE project_id=? AND user_id=?", (p["id"], _int(user_id))).rowcount:
                raise NotFound("It isn't shared with that person.")
            self.core.activity.log(lib.uid, actor, "project.unshare", p["title"], p["id"], {"user_id": _int(user_id)})
        self.core.bus.publish([_int(user_id)], {"type": "library.changed", "project_ids": [p["id"]]})

    def make_link(self, lib: Library, vid: Any, days: Any, actor: Actor) -> dict[str, Any]:
        v = lib.version(vid, "own")
        if not v["project_id"]:
            raise NotFound("No such version.")
        try:
            d = max(1, min(365, int(days if days is not None else 30)))
        except (TypeError, ValueError):
            raise Invalid("days is a number of days.") from None
        raw = secrets.token_urlsafe(18)
        now = time.time()
        with self.db.tx():
            lid = self.db.x("INSERT INTO share_links(user_id, project_id, version_id, hash, created_at, expires_at) VALUES(?,?,?,?,?,?)",
                            (v["user_id"], v["project_id"], v["id"], _h(raw), now, now + d * 86400)).lastrowid
            self.core.activity.log(v["user_id"], actor, "link.create", v["label"] or v["root"], v["project_id"], {"days": d},
                                   object=f"link:{lid}")
        return {"id": lid, "url_path": f"/s/{raw}", "expires_at": iso(now + d * 86400)}

    def links(self, lib: Library, pid: Any, start: str | None = None, end: str | None = None) -> list[dict[str, Any]]:
        p = lib.project(pid)
        where, args = within(start, end, tz=self.core.changes.tz)
        return [{"id": r["id"], "version_id": r["version_id"], "created_at": iso(r["created_at"]),
                 "expires_at": iso(r["expires_at"]), "opens": r["opens"]}
                for r in self.db.q(f"SELECT * FROM share_links WHERE {' AND '.join(['project_id=?', *where])} ORDER BY id DESC",
                                   (p["id"], *args))]

    def drop_link(self, lib: Library, lid: Any, actor: Actor) -> None:
        r = self.db.one("SELECT * FROM share_links WHERE id=?", (_int(lid),))
        if not r:
            raise NotFound("No such link.")
        lib.project(r["project_id"], "edit")
        with self.db.tx():
            self.db.x("DELETE FROM share_links WHERE id=?", (r["id"],))
            self.core.activity.log(r["user_id"], actor, "link.delete", f"link {r['id']}", r["project_id"])

    def open_link(self, raw: str) -> tuple[dict[str, Any], dict[str, Any]]:
        r = self.db.one("SELECT * FROM share_links WHERE hash=?", (_h(raw or ""),))
        if not r or r["expires_at"] < time.time():
            raise NotFound("This link has expired or was turned off.")
        v = self.db.one("SELECT * FROM versions WHERE id=?", (r["version_id"],))
        owner = self.db.one("SELECT disabled FROM users WHERE id=?", (r["user_id"],))
        if not v or not owner or owner["disabled"]:
            raise NotFound("This link has expired or was turned off.")
        return r, v


def _int(x: Any) -> int:
    try:
        return int(x)
    except (TypeError, ValueError):
        raise NotFound("Not found.") from None
