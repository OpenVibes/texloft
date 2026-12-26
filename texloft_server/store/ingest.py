"""What the presses send: hello, scans and their batches, watcher changes, sources, PDFs and thumbnails.

A batch only adds or updates; versions leave only through an explicit `removed` list of a scan that finished
well, and then they are marked `removed`, not deleted. A press that hasn't answered never blanks anything.
After a scan or a change the account's library update runs (see regroup.py).
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from ..db import SYSTEM, Actor, Invalid, NotFound, jdump, jload, marks
from .library import is_text, scan_out, watchers

if TYPE_CHECKING:
    from ..core import Core

MAX_TEXT = 4 << 20
MAX_THUMB_SOURCE = 60 << 20
FILE_FIELDS = ("path", "abs", "kind", "size", "mtime", "sha", "state", "used_by", "meta", "found")


def press_config(c: dict[str, Any], trash_days: int) -> dict[str, Any]:
    return {"roots": jload(c["roots"], []), "ignore": jload(c["ignore"], []), "enabled": bool(c["enabled"]),
            "auto_scan_hours": c["auto_scan_hours"], "watch": bool(c["watch"]), "auto_clean": c["auto_clean"],
            "pdf_beside": bool(c["pdf_beside"]), "lent": bool(c["lent"]), "trash_days": trash_days,
            "version": c["config_version"]}


class Ingest:
    def __init__(self, core: "Core"):
        self.core, self.db = core, core.db
        self.guests: set[tuple[int, int]] = set()       # (computer, account) that just asked to keep a project there

    def computer(self, cid: int) -> dict[str, Any]:
        c = self.db.one("SELECT * FROM computers WHERE id=?", (cid,))
        if not c:
            raise NotFound("This computer was removed from Texloft.")
        return c

    # ------------------------------------------------------------------ hello and polling

    def hello(self, cid: int, body: dict[str, Any]) -> dict[str, Any]:
        tex = body.get("tex") if isinstance(body.get("tex"), dict) else None
        os_ = body.get("os") if body.get("os") in ("linux", "mac", "other") else "other"
        self.db.x("UPDATE computers SET press_version=?, os=?, tex=?, home_free=?, last_seen=? WHERE id=?",
                  (str(body.get("press_version") or "")[:40] or None, os_, jdump(tex) if tex else None,
                   _int_or_none(body.get("home_free")), time.time(), cid))
        self.core.hub.touch(cid)
        c = self.computer(cid)
        self.core.bus.publish([c["user_id"]], {"type": "computer.changed", "computer_id": cid, "online": True})
        return {"computer_id": cid, "name": c["name"], "config": self.config(c), "me": c["user_id"]}

    def config(self, c: dict[str, Any]) -> dict[str, Any]:
        return press_config(c, int(self.core.setting("trash_days")))

    # ------------------------------------------------------------------ scans

    def start_scan(self, cid: int, trigger: str) -> dict[str, Any]:
        c = self.computer(cid)
        if trigger not in ("button", "schedule", "first", "watch", "cli"):
            trigger = "schedule"
        self.db.x("UPDATE scans SET status='failed', finished_at=?, error='Replaced by a newer scan.' "
                  "WHERE computer_id=? AND status='running'", (time.time(), cid))
        sid = self.db.x("INSERT INTO scans(computer_id, trigger, started_at) VALUES(?,?,?)",
                        (cid, trigger, time.time())).lastrowid
        scan = self.db.one("SELECT * FROM scans WHERE id=?", (sid,))
        self._scan_event(c, "scan.started", scan)
        known = self.db.q("SELECT path, closure_sha AS sha FROM versions WHERE computer_id=? AND removed=0", (cid,))
        return {"scan_id": sid, "known": known}

    def scan(self, cid: int, sid: int) -> dict[str, Any]:
        s = self.db.one("SELECT * FROM scans WHERE id=? AND computer_id=?", (sid, cid))
        if not s:
            raise NotFound("No such scan.")
        return s

    def batch(self, cid: int, sid: int, body: dict[str, Any]) -> dict[str, Any]:
        c = self.computer(cid)
        s = self.scan(cid, sid)
        need = self.upsert(c, body.get("versions") or [])
        if body.get("leftovers_replace"):
            self.db.x("DELETE FROM leftovers WHERE computer_id=?", (cid,))
        self.leftovers(cid, body.get("leftovers") or [])
        removed = sorted(set(jload(s["removed"], [])) | {str(p) for p in body.get("removed") or []})
        counts = jload(s["counts"], {})
        counts.update(press_counts(body))
        counts["added"] = counts.get("added", 0) + need.pop("added")
        counts["changed"] = counts.get("changed", 0) + need.pop("changed")
        need.pop("changed_ids")
        self.db.x("UPDATE scans SET counts=?, removed=? WHERE id=?", (jdump(counts), jdump(removed), sid))
        self._scan_event(c, "scan.progress", self.scan(cid, sid))
        return need

    def finish_scan(self, cid: int, sid: int, body: dict[str, Any]) -> None:
        c = self.computer(cid)
        s = self.scan(cid, sid)
        status = "done" if body.get("status") in ("done", "ok", None) else "failed"
        counts = jload(s["counts"], {})
        counts.update(press_counts(body))
        removed = jload(s["removed"], []) if status == "done" else []
        gone = 0
        with self.db.tx():
            lost: dict[int, list[dict[str, Any]]] = {}
            for i in range(0, len(removed), 400):
                part = removed[i:i + 400]
                for v in self.db.q(f"SELECT user_id, project_id, root FROM versions WHERE computer_id=? AND removed=0 "
                                   f"AND project_id IS NOT NULL AND path IN ({marks(len(part))})", [cid] + part):
                    lost.setdefault(v["project_id"], []).append(v)
                gone += self.db.x(f"UPDATE versions SET removed=1, updated_at=? WHERE computer_id=? AND removed=0 "
                                  f"AND path IN ({marks(len(part))})", [time.time(), cid] + part).rowcount
            for pid, vs in lost.items():
                self.core.activity.log(vs[0]["user_id"], SYSTEM, "version.gone", vs[0]["root"], pid,
                                       {"computer": c["name"], "roots": [v["root"] for v in vs][:20]}, quiet=True)
        out = {k: counts.get(k, 0) for k in ("folders", "tex_files", "versions", "added", "changed", "files")}
        out["removed"] = gone
        self.db.x("UPDATE scans SET status=?, finished_at=?, counts=?, error=? WHERE id=?",
                  (status, time.time(), jdump(out), (str(body.get("error"))[:500] if body.get("error") else None), sid))
        self._scan_event(c, "scan.finished", self.scan(cid, sid))
        for uid in self.users_on(cid):
            self.core.updater.request(uid)

    def users_on(self, cid: int) -> list[int]:
        owner = self.db.val("SELECT user_id FROM computers WHERE id=?", (cid,))
        others = self.db.col("SELECT DISTINCT user_id FROM versions WHERE computer_id=? AND user_id!=?", (cid, owner))
        return [owner] + others

    def _scan_event(self, c: dict[str, Any], type_: str, scan: dict[str, Any]) -> None:
        self.core.bus.publish([c["user_id"]], {"type": type_, "scan": scan_out(scan)})

    # ------------------------------------------------------------------ versions

    def owner_for(self, c: dict[str, Any], pv: dict[str, Any]) -> int | None:
        """Whose document this is. A computer can only speak for another account that keeps projects on it itself;
        anything else it claims for someone is left out (None)."""
        u = _int_or_none(pv.get("user"))
        if not u or u == c["user_id"]:
            return c["user_id"]
        if (c["id"], u) in self.guests or self.db.val("SELECT 1 FROM versions WHERE computer_id=? AND user_id=?", (c["id"], u)):
            return u
        return None

    def upsert(self, c: dict[str, Any], versions: list[dict[str, Any]]) -> dict[str, Any]:
        """Add or update versions; returns what the server still needs and what changed."""
        cid = c["id"]
        texts: set[str] = set()
        pdfs: set[str] = set()
        figures: set[str] = set()
        covers: set[str] = set()
        added = changed = 0
        changed_ids: list[tuple[int, list[str]]] = []
        now = time.time()
        for pv in versions:
            if not isinstance(pv, dict) or not pv.get("path"):
                raise Invalid("Each version needs a path.")
            files = [{k: f.get(k) for k in FILE_FIELDS if f.get(k) is not None} for f in pv.get("files") or []
                     if isinstance(f, dict) and f.get("path")]
            for f in files:
                f.setdefault("state", "used")
            pdf = pv.get("pdf") if isinstance(pv.get("pdf"), dict) else None
            uid = self.owner_for(c, pv)
            if uid is None:
                continue
            path = str(pv["path"])
            dir_ = str(pv.get("dir") or path.rsplit("/", 1)[0])
            root = str(pv.get("root") or path[len(dir_) + 1:])
            row = self.db.one("SELECT * FROM versions WHERE computer_id=? AND path=?", (cid, path))
            vals = {"dir": dir_, "root": root, "closure_sha": str(pv.get("closure_sha") or ""),
                    "mtime": float(pv.get("mtime") or now), "files": jdump(files), "pdf": jdump(pdf) if pdf else None,
                    "git": jdump(pv["git"]) if isinstance(pv.get("git"), dict) else None,
                    "texroot_by": pv.get("texroot_by") or "class", "user_id": uid}
            if row:
                old = {f.get("path"): f.get("sha") for f in jload(row["files"], [])}
                paths = [f["path"] for f in files if old.get(f["path"]) != f.get("sha")]
                if row["closure_sha"] != vals["closure_sha"] or row["removed"]:
                    changed += 1
                    changed_ids.append((row["id"], paths))
                if row["user_id"] != uid:
                    vals["project_id"] = None
                sets = ", ".join(f"{k}=:{k}" for k in vals)
                with self.db.tx():
                    self.db.x(f"UPDATE versions SET {sets}, removed=0, updated_at=:now WHERE id=:id",
                              dict(vals, now=now, id=row["id"]))
                    if row["project_id"] and row["user_id"] == uid:
                        self._note(c, row, files, old)
                vid = row["id"]
            else:
                added += 1
                vid = self.db.x("INSERT INTO versions(user_id, computer_id, path, dir, root, closure_sha, mtime, files, pdf, "
                                "git, texroot_by, created_at, updated_at) VALUES(:user_id, :cid, :path, :dir, :root, "
                                ":closure_sha, :mtime, :files, :pdf, :git, :texroot_by, :now, :now)",
                                dict(vals, cid=cid, path=path, now=now)).lastrowid
                changed_ids.append((vid, [f["path"] for f in files]))
            self.set_refs(vid)
            for f in files:
                sha = f.get("sha")
                if not sha or f.get("state") == "missing":
                    continue
                if is_text(f) and (f.get("size") or 0) <= MAX_TEXT:
                    texts.add(sha)
                elif f.get("kind") == "figure" and (f.get("size") or 0) <= MAX_THUMB_SOURCE:
                    figures.add(sha)
            if pdf and pdf.get("sha"):
                self.adopt_pdf(vid, pdf)
                pdfs.add(pdf["sha"])
                covers.add(pdf["sha"])
        blobs = self.core.blobs
        need_pdfs = blobs.missing(pdfs)
        have_fig = blobs.has_thumbs(figures, "figure")
        have_cov = blobs.has_thumbs(covers, "cover")
        return {"need_blobs": blobs.missing(texts), "need_pdfs": need_pdfs,
                "need_thumbs": sorted((figures - have_fig) | ((covers - have_cov) - set(need_pdfs))),
                "added": added, "changed": changed, "changed_ids": changed_ids}

    def _note(self, c: dict[str, Any], v: dict[str, Any], files: list[dict[str, Any]], old: dict[str, Any]) -> None:
        """A quiet line for what changed on disk. What was saved here is already known, so it isn't said twice."""
        edited = [f["path"] for f in files if f.get("sha") and f.get("state") != "missing"
                  and (f["path"] not in old or old[f["path"]] not in (None, f["sha"]))]
        if v["removed"]:
            self.core.activity.log(v["user_id"], SYSTEM, "version.back", v["root"], v["project_id"],
                                   {"computer": c["name"], "roots": [v["root"]]}, quiet=True)
        elif edited:
            self.core.activity.go_on(v["user_id"], SYSTEM, "version.disk", v["root"], v["project_id"],
                                     {"version_id": v["id"], "computer": c["name"], "paths": sorted(edited)[:50]})

    def set_refs(self, vid: int) -> None:
        v = self.db.one("SELECT files, pdf, pdf_sha FROM versions WHERE id=?", (vid,))
        if not v:
            return
        shas = [f.get("sha") for f in jload(v["files"], [])] + [v["pdf_sha"], (jload(v["pdf"]) or {}).get("sha")]
        self.core.blobs.set_refs(f"v:{vid}", shas)

    def adopt_pdf(self, vid: int, pdf: dict[str, Any]) -> None:
        """Use the PDF found beside the source when it is newer than the one we have and we hold its bytes."""
        v = self.db.one("SELECT pdf_sha, pdf_at FROM versions WHERE id=?", (vid,))
        if not v or v["pdf_sha"] == pdf.get("sha") or not self.core.blobs.has(pdf.get("sha")):
            return
        mt = float(pdf.get("mtime") or 0)
        if v["pdf_sha"] and mt <= (v["pdf_at"] or 0):
            return
        self.db.x("UPDATE versions SET pdf_sha=?, pdf_at=?, pdf_pages=COALESCE(?, pdf_pages) WHERE id=?",
                  (pdf["sha"], mt or time.time(), _int_or_none(pdf.get("pages")), vid))

    def changed(self, cid: int, body: dict[str, Any]) -> dict[str, Any]:
        c = self.computer(cid)
        need = self.upsert(c, body.get("versions") or [])
        need.pop("added")
        need.pop("changed")
        for vid, paths in need.pop("changed_ids"):
            v = self.db.one("SELECT id, project_id, user_id FROM versions WHERE id=?", (vid,))
            if not v:
                continue
            self.core.bus.publish(watchers(self.core, v["project_id"], v["user_id"]),
                                  {"type": "version.changed", "version_id": vid, "project_id": v["project_id"],
                                   "paths": paths})
            self.core.builds.auto_on_disk(vid)
        for uid in self.users_on(cid):
            self.core.updater.request(uid)
        return need

    def leftovers(self, cid: int, items: list[dict[str, Any]]) -> None:
        for it in items:
            if not isinstance(it, dict) or not it.get("path"):
                continue
            self.db.x("INSERT INTO leftovers(computer_id, path, size, mtime, ext, stem) VALUES(?,?,?,?,?,?) "
                      "ON CONFLICT(computer_id, path) DO UPDATE SET size=excluded.size, mtime=excluded.mtime, "
                      "ext=excluded.ext, stem=excluded.stem",
                      (cid, str(it["path"]), int(it.get("size") or 0), it.get("mtime"), it.get("ext"), it.get("stem")))

    # ------------------------------------------------------------------ uploads

    def _check_wanted(self, cid: int, sha: str) -> None:
        """A press may only upload content its own computer's versions (or builds) refer to."""
        like = f'%"{sha}"%'
        if self.db.val("SELECT 1 FROM versions WHERE computer_id=? AND (files LIKE ? OR pdf LIKE ?) LIMIT 1",
                       (cid, like, like)) or self.db.val("SELECT 1 FROM builds WHERE computer_id=? AND pdf_sha=? LIMIT 1",
                                                         (cid, sha)):
            return
        raise NotFound("Nothing on this computer refers to that content.")

    def _check_quota(self, cid: int, sha: str) -> None:
        """Over its limit, an account's new text and PDFs stay on its computers only."""
        like = f'%"{sha}"%'
        owners = set(self.db.col("SELECT DISTINCT user_id FROM versions WHERE computer_id=? AND (files LIKE ? OR pdf LIKE ?)",
                                 (cid, like, like)) +
                     self.db.col("SELECT DISTINCT user_id FROM builds WHERE computer_id=? AND pdf_sha=?", (cid, sha)))
        if owners and all(self.core.over_quota(u) for u in owners):
            raise Invalid("This account is over its storage limit, so the server didn't keep the file.")

    def cleaned(self, cid: int, entries: list[dict[str, Any]], skipped: int = 0) -> None:
        """Automatic cleaning done by the press itself: the same trash entries, log line and undo as the button."""
        c = self.computer(cid)
        self.core.cleaning.record(c["user_id"], cid, entries, Actor(c["name"], "press"), None)

    def put_blob(self, cid: int, sha: str, data: bytes) -> None:
        self._check_wanted(cid, sha)
        if len(data) > MAX_TEXT:
            raise Invalid("Sources are kept up to 4 MB.")
        self._check_quota(cid, sha)
        self._put(data, "source", sha)
        for uid in self.users_on(cid):
            self.core.updater.request(uid)

    def put_pdf(self, cid: int, sha: str, data: bytes) -> None:
        self._check_wanted(cid, sha)
        self._check_quota(cid, sha)
        self._put(data, "pdf", sha)
        for v in self.db.q("SELECT id, pdf FROM versions WHERE computer_id=? AND pdf LIKE ?", (cid, f'%"{sha}"%')):
            self.adopt_pdf(v["id"], jload(v["pdf"], {}))
        self.core.builds.pdf_arrived(cid, sha)
        self.core.covers.want(sha)

    def put_thumb(self, cid: int, sha: str, kind: str, data: bytes, mime: str) -> None:
        if kind not in ("figure", "cover"):
            raise Invalid("kind must be figure or cover.")
        if not (mime or "").startswith("image/"):
            raise Invalid("Thumbnails are images.")
        self._check_wanted(cid, sha)
        if len(data) > 4 << 20:
            raise Invalid("Thumbnails are kept up to 4 MB.")
        self.core.blobs.put_thumb(sha, kind, data, mime or "image/webp")

    def _put(self, data: bytes, kind: str, sha: str) -> None:
        try:
            self.core.blobs.put(data, kind, sha)
        except ValueError:
            raise Invalid("The content doesn't match its hash.") from None


def _int_or_none(x: Any) -> int | None:
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


def press_counts(body: dict[str, Any]) -> dict[str, Any]:
    """The press's own counts; added, changed and removed are counted here."""
    got = body.get("counts") if isinstance(body.get("counts"), dict) else {}
    return {k: v for k, v in got.items() if isinstance(v, (int, float)) and k not in ("added", "changed", "removed")}
