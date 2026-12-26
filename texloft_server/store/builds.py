"""Builds: one queue per computer, one build at a time there. A newer request for a version replaces its waiting
build. The press streams the log and posts the result; problems come from `tex.logparse`. A good build stores the
PDF and its cover and keeps a saved state. A press that dies mid-build ends the build as `timeout`."""

from __future__ import annotations

import asyncio
import concurrent.futures as cf
import time
from typing import TYPE_CHECKING, Any

from ..db import Actor, Conflict, Locked, NotFound, jdump, jload
from ..hub import Offline, PressError, Timeout
from ..tex import logparse
from .edits import kind_of
from .library import Library, watchers
from .paths import inside, relative, stem

if TYPE_CHECKING:
    from ..core import Core

LIVE_CAP = 4 << 20
STATUSES = ("ok", "failed", "cancelled", "timeout")


class Builds:
    def __init__(self, core: "Core"):
        self.core, self.db = core, core.db
        self.live: dict[int, list[str]] = {}
        self.done: dict[int, cf.Future] = {}
        self.workers: dict[int, asyncio.Task] = {}

    # ------------------------------------------------------------------ requests

    def request(self, v: dict[str, Any], actor: Actor, *, engine: str | None = None, clean: bool = False,
                trigger: str = "button", compare: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self.core.hub.online(v["computer_id"]):
            raise Locked("The computer is off, so it can't build now.", code="offline")
        if v["removed"] and not compare:
            raise Conflict("This version is gone from disk.")
        self.core.check_lent(v)
        p = self.db.one("SELECT engine FROM projects WHERE id=?", (v["project_id"],)) or {}
        info = jload(v["info"], {}) or {}
        if engine not in ("pdflatex", "xelatex", "lualatex"):
            engine = p.get("engine") if p.get("engine") not in (None, "auto") else (info.get("engine") or "pdflatex")
        trigger = trigger if trigger in ("button", "auto", "agent", "compare", "check") else "button"
        now = time.time()
        with self.db.tx():
            if not compare:
                for old in self.db.q("SELECT * FROM builds WHERE version_id=? AND status='queued' AND trigger!='compare'",
                                     (v["id"],)):
                    self.db.x("UPDATE builds SET status='cancelled', finished_at=? WHERE id=?", (now, old["id"]))
                    self._event(old["id"], "build.finished")
            bid = self.db.x("INSERT INTO builds(user_id, version_id, project_id, computer_id, trigger, engine, clean, "
                            "requested_by, queued_at, compare, actor_id, actor_via) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                            (v["user_id"], v["id"], v["project_id"], v["computer_id"], trigger, engine, 1 if clean else 0,
                             actor.who, now, jdump(compare) if compare else None, actor.user_id, actor.via)).lastrowid
        self.done[bid] = cf.Future()
        self._event(bid, "build.queued")
        self.kick(v["computer_id"])
        return self.db.one("SELECT * FROM builds WHERE id=?", (bid,)) or {}

    def auto_on_save(self, vid: int, actor: Actor) -> None:
        v = self.db.one("SELECT * FROM versions WHERE id=?", (vid,))
        if not v:
            return
        auto = self.db.val("SELECT auto_build FROM projects WHERE id=?", (v["project_id"],), default=0)
        settings = jload(self.db.val("SELECT settings FROM users WHERE id=?", (v["user_id"],)), {}) or {}
        if (auto or settings.get("build_on_save")) and self.core.hub.online(v["computer_id"]):
            self.request(v, actor, trigger="auto")

    def auto_on_disk(self, vid: int) -> None:
        v = self.db.one("SELECT * FROM versions WHERE id=?", (vid,))
        if v and self.db.val("SELECT auto_build FROM projects WHERE id=?", (v["project_id"],), default=0) \
                and self.core.hub.online(v["computer_id"]):
            self.request(v, Actor("Auto build", "press", None), trigger="auto")

    # ------------------------------------------------------------------ the queue

    def kick(self, cid: int) -> None:
        loop = self.core.loop
        if loop is None or loop.is_closed():
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            self._start(cid)
        else:
            loop.call_soon_threadsafe(self._start, cid)

    def _start(self, cid: int) -> None:
        t = self.workers.get(cid)
        if t is None or t.done():
            self.workers[cid] = asyncio.ensure_future(self._work(cid))

    async def _work(self, cid: int) -> None:
        while True:
            b = self.db.one("SELECT * FROM builds WHERE computer_id=? AND status='queued' ORDER BY id LIMIT 1", (cid,))
            if not b:
                return
            try:
                await self._run(b)
            except Exception as e:  # noqa: BLE001 - one bad build must not stop the queue
                self._end(b["id"], "failed", f"The build couldn't run: {e}")

    async def _run(self, b: dict[str, Any]) -> None:
        bid, cid = b["id"], b["computer_id"]
        v = self.db.one("SELECT * FROM versions WHERE id=?", (b["version_id"],))
        c = self.db.one("SELECT * FROM computers WHERE id=?", (cid,))
        if not v or not c:
            self._end(bid, "failed", "The version or its computer is gone.")
            return
        self.db.x("UPDATE builds SET status='running', started_at=? WHERE id=?", (time.time(), bid))
        self.live[bid] = []
        self._event(bid, "build.started")
        done = self.done.setdefault(bid, cf.Future())
        try:
            cmd = self.core.hub.send(cid, *self.command(b, v, c))
        except Offline:
            self._end(bid, "failed", "The computer went offline before the build started.")
            return
        limit = time.time() + self.core.settings.build_timeout + 60
        pending: set[Any] = {asyncio.wrap_future(done), asyncio.wrap_future(cmd)}
        while not done.done():
            if time.time() > limit or not self.core.hub.online(cid):
                with_cancel = self.core.hub.online(cid)
                self._end(bid, "timeout", "The computer didn't finish the build in time." if with_cancel
                          else "The computer stopped answering during the build.")
                if with_cancel:
                    try:
                        self.core.hub.send(cid, "cancel", {"build_id": bid})
                    except Offline:
                        pass
                return
            finished, pending = await asyncio.wait(pending, timeout=5, return_when=asyncio.FIRST_COMPLETED)
            for f in finished:
                err = f.exception()
                if isinstance(err, PressError) and not done.done():
                    self._end(bid, "failed", err.message)
                    return
            if not pending:
                pending = {asyncio.wrap_future(done)}

    def command(self, b: dict[str, Any], v: dict[str, Any], c: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        if b["compare"]:
            cmp = jload(b["compare"], {})
            return "latexdiff", {"build_id": b["id"], "abs_dir": cmp.get("abs_dir"), "a": cmp.get("a") or [],
                                 "b": cmp.get("b") or [], "root": cmp.get("root"), "engine": b["engine"],
                                 "sandbox_required": v["user_id"] != c["user_id"], "only": self.only(v)}
        p = self.db.one("SELECT shell_escape FROM projects WHERE id=?", (v["project_id"],)) or {}
        files = jload(v["files"], [])
        stems = sorted({stem(r) for r in self.db.col("SELECT root FROM versions WHERE computer_id=? AND dir=? AND removed=0",
                                                     (v["computer_id"], v["dir"]))} | {stem(v["root"])})
        return "build", {"build_id": b["id"], "abs_root": v["path"], "engine": b["engine"],
                         "shell_escape": bool(p.get("shell_escape")), "clean": bool(b["clean"]),
                         "sandbox_required": v["user_id"] != c["user_id"], "pdf_beside": bool(c["pdf_beside"]),
                         "stems": stems, "only": self.only(v),
                         "deps": [f["abs"] for f in files if f.get("abs") and f.get("state") in ("used", None)]}

    def only(self, v: dict[str, Any]) -> list[str] | None:
        """While someone else can edit a project, its builds read its own folder and the outside files noted when it
        was shared, nothing more (see Projects._ready_for_editors). None: no such limit."""
        if not self.db.val("SELECT 1 FROM shares WHERE project_id=? AND role='editor'", (v["project_id"],)):
            return None
        return jload(self.db.val("SELECT outside FROM projects WHERE id=?", (v["project_id"],)), [])

    # ------------------------------------------------------------------ from the press

    def press_build(self, cid: int, bid: int) -> dict[str, Any]:
        b = self.db.one("SELECT * FROM builds WHERE id=? AND computer_id=?", (bid, cid))
        if not b:
            raise NotFound("No such build on this computer.")
        return b

    def log(self, cid: int, bid: int, text: str) -> None:
        b = self.press_build(cid, bid)
        buf = self.live.setdefault(bid, [])
        if sum(len(x) for x in buf) < LIVE_CAP:
            buf.append(text)
        self.core.bus.publish(watchers(self.core, b["project_id"], b["user_id"]),
                              {"type": "build.log", "build_id": bid, "text": text})

    def finish(self, cid: int, bid: int, body: dict[str, Any]) -> dict[str, Any]:
        b = self.press_build(cid, bid)
        if b["status"] in STATUSES and b["status"] != "running":
            return {"ok": True, "need_pdfs": []}
        v = self.db.one("SELECT * FROM versions WHERE id=?", (b["version_id"],)) or {}
        status = body.get("status") if body.get("status") in STATUSES else "failed"
        log = str(body.get("log") or "".join(self.live.get(bid, [])))[-LIVE_CAP:]
        # Problems come from the last pass only: an earlier one always says the references are undefined.
        parsed = logparse.parse_log(str(body.get("last_log") or log), v.get("dir") or "")
        bib = logparse.parse_bib(log)
        parsed["problems"] = bib + (parsed.get("problems") or [])
        parsed["errors"] = int(parsed.get("errors") or 0) + sum(1 for p in bib if p["level"] == "error")
        parsed["warnings"] = int(parsed.get("warnings") or 0) + sum(1 for p in bib if p["level"] == "warning")
        problems = []
        for i, p in enumerate(parsed.get("problems") or []):
            p = dict(p, i=i)
            if p.get("path") and v.get("dir"):
                p["path"] = _rel_path(v, p["path"])
            problems.append(p)
        pdf = body.get("pdf") if isinstance(body.get("pdf"), dict) else None
        pages = (pdf or {}).get("pages") or parsed.get("pages")
        with self.db.tx():
            self.db.x("UPDATE builds SET status=?, finished_at=?, seconds=?, engine=COALESCE(?, engine), sandboxed=?, "
                      "pages=?, pdf_sha=?, errors=?, warnings=?, badboxes=?, leftovers_removed=?, problems=?, log=? WHERE id=?",
                      (status, time.time(), _num(body.get("seconds")), body.get("engine"), 1 if body.get("sandboxed") else 0,
                       pages, (pdf or {}).get("sha"), int(parsed.get("errors") or 0), int(parsed.get("warnings") or 0),
                       int(parsed.get("badboxes") or 0), int(body.get("leftovers_removed") or 0), jdump(problems), log, bid))
            self._note(bid, ran=True)
        need: list[str] = []
        if pdf and pdf.get("sha"):
            self.core.blobs.set_refs(f"b:{bid}", [pdf["sha"]])
            if self.core.blobs.has(pdf["sha"]):
                self._attach(bid)
            else:
                need.append(pdf["sha"])
        if b["compare"]:
            self.db.x("UPDATE builds SET compare=? WHERE id=?", (jdump({"keys": jload(b["compare"], {}).get("keys")}), bid))
        if status == "ok" and not b["compare"] and v:
            self.db.x("UPDATE versions SET synctex=1 WHERE id=?", (v["id"],))
            self._merge_inputs(v, body.get("inputs") or [])
            self.core.edits.save_state(v, "build", Actor(b["requested_by"] or "press", "press"), None)
        self.live.pop(bid, None)
        self._event(bid, "build.finished")
        fut = self.done.pop(bid, None)
        if fut and not fut.done():
            fut.set_result(status)
        return {"ok": True, "need_pdfs": need}

    def pdf_coming(self, cid: int, bid: int, sha: str) -> None:
        """The press sends the PDF before it reports the result, so a finished build always has its PDF."""
        b = self.press_build(cid, bid)
        if b["status"] == "running":
            self.db.x("UPDATE builds SET pdf_sha=? WHERE id=?", (sha, bid))
            self.core.blobs.set_refs(f"b:{bid}", [sha])

    def pdf_arrived(self, cid: int, sha: str) -> None:
        for b in self.db.q("SELECT id, status FROM builds WHERE computer_id=? AND pdf_sha=? AND finished_at > ?",
                           (cid, sha, time.time() - 3600)):
            if b["status"] == "ok":
                self._attach(b["id"])
            self._event(b["id"], "build.finished")      # it came late: say so again, now with the link

    def _attach(self, bid: int) -> None:
        b = self.db.one("SELECT * FROM builds WHERE id=?", (bid,))
        if not b or b["status"] != "ok" or b["compare"] or not self.core.blobs.has(b["pdf_sha"]):
            return
        v = self.db.one("SELECT pdf_sha, pdf_at FROM versions WHERE id=?", (b["version_id"],))
        if not v or (v["pdf_at"] or 0) > (b["finished_at"] or 0):
            return
        self.db.x("UPDATE versions SET pdf_sha=?, pdf_at=?, pdf_pages=? WHERE id=?",
                  (b["pdf_sha"], b["finished_at"], b["pages"], b["version_id"]))
        self.core.ingest.set_refs(b["version_id"])
        self.core.covers.want(b["pdf_sha"])
        self.core.updater.project_changed(b["project_id"])

    def _merge_inputs(self, v: dict[str, Any], inputs: list[Any]) -> None:
        """The recorder file is the truth: files the build read inside the version's folder join its files."""
        files = jload(v["files"], [])
        known = {f.get("abs") for f in files}
        added = False
        for abs_ in inputs:
            if not isinstance(abs_, str) or abs_ in known or not inside(v["dir"], abs_) or abs_ == v["path"]:
                continue
            if abs_.rsplit(".", 1)[-1].lower() in ("aux", "log", "out", "toc", "bbl", "fls", "pdf", "synctex", "gz"):
                continue
            rel = relative(v["dir"], abs_)
            files.append({"path": rel, "abs": abs_, "kind": kind_of(rel), "state": "used", "used_by": []})
            known.add(abs_)
            added = True
        if added:
            self.db.x("UPDATE versions SET files=? WHERE id=?", (jdump(files), v["id"]))

    # ------------------------------------------------------------------ cancel, wait, read

    async def cancel(self, lib: Library, bid: Any, actor: Actor) -> dict[str, Any]:
        b = lib.build(bid, "edit")
        if b["status"] == "queued":
            self._end(b["id"], "cancelled", f"Cancelled by {actor.who}.")
        elif b["status"] == "running":
            try:
                await self.core.hub.call(b["computer_id"], "cancel", {"build_id": b["id"]}, timeout=10)
            except (Offline, Timeout, PressError):
                pass
            self._end(b["id"], "cancelled", f"Cancelled by {actor.who}.")
        return self.db.one("SELECT * FROM builds WHERE id=?", (b["id"],)) or b

    async def wait(self, bid: int, timeout: float) -> dict[str, Any]:
        fut = self.done.get(bid)
        if fut is not None:
            try:
                await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(fut)), timeout)
            except asyncio.TimeoutError:
                pass
        return self.db.one("SELECT * FROM builds WHERE id=?", (bid,)) or {}

    def log_text(self, b: dict[str, Any]) -> str:
        if b["status"] in ("queued", "running"):
            return "".join(self.live.get(b["id"], []))
        return b["log"] or ""

    def _end(self, bid: int, status: str, message: str) -> None:
        b = self.db.one("SELECT * FROM builds WHERE id=?", (bid,))
        if not b or b["status"] not in ("queued", "running"):
            return
        problems = [{"i": 0, "level": "error" if status != "cancelled" else "info", "path": None, "line": None,
                     "message": message, "hint": None, "excerpt": None, "package": None, "over_pt": None}]
        with self.db.tx():
            self.db.x("UPDATE builds SET status=?, finished_at=?, problems=?, errors=?, log=? WHERE id=?",
                      (status, time.time(), jdump(problems), 0 if status == "cancelled" else 1,
                       "".join(self.live.pop(bid, [])) + f"\n{message}\n", bid))
            self._note(bid)
        self._event(bid, "build.finished")
        fut = self.done.pop(bid, None)
        if fut and not fut.done():
            fut.set_result(status)

    def _note(self, bid: int, ran: bool = False) -> None:
        """A line about a finished build. `ran`: LaTeX got to its end, so a failure is the document's."""
        b = self.db.one("SELECT * FROM builds WHERE id=?", (bid,)) or {}
        if b["status"] not in ("ok", "failed", "timeout"):
            return
        via = b["actor_via"] or {"agent": "mcp", "auto": "press"}.get(b["trigger"], "web")
        actor = Actor(b["requested_by"] or "Texloft", via, b["actor_id"])
        detail = {"version_id": b["version_id"], "trigger": b["trigger"], "pages": b["pages"], "warnings": b["warnings"]}
        action = "build.done" if b["status"] == "ok" else "build.failed"
        if action == "build.failed":
            first = next((p for p in jload(b["problems"], []) if p.get("level") == "error"), {})
            detail.update(problem=str(first.get("message") or "The build failed")[:200], ran=ran and b["trigger"] == "button")
        root = self.db.val("SELECT root FROM versions WHERE id=?", (b["version_id"],)) or ""
        log = self.core.activity
        if b["trigger"] == "auto" and b["project_id"]:          # after every save: one line per sitting, no alert
            log.go_on(b["user_id"], actor, action, root, b["project_id"], detail, f"build:{bid}")
        else:
            log.log(b["user_id"], actor, action, root, b["project_id"], detail, object=f"build:{bid}", quiet=True,
                    alert=b["trigger"] in ("button", "agent"))

    def _event(self, bid: int, type_: str) -> None:
        b = self.db.one("SELECT * FROM builds WHERE id=?", (bid,))
        if not b:
            return
        out = Library(self.core, b["user_id"]).build_out(b)
        self.core.bus.publish(watchers(self.core, b["project_id"], b["user_id"]), {"type": type_, "build": out})
        if b["project_id"]:
            self.core.updater.project_changed(b["project_id"])

    def sweep(self) -> None:
        """Builds left running by a server restart or a vanished press end as timeouts."""
        cutoff = time.time() - self.core.settings.build_timeout - 120
        for b in self.db.q("SELECT id FROM builds WHERE status IN ('queued','running') AND queued_at<?", (cutoff,)):
            self._end(b["id"], "timeout", "The build didn't finish in time.")


def _rel_path(v: dict[str, Any], p: str) -> str:
    p = str(p)
    if p.startswith("./"):
        p = p[2:]
    if p.startswith(("~", "/")):
        d = v["dir"]
        if inside(d, p):
            return relative(d, p)
        home_tail = d[1:] if d.startswith("~") else d
        if home_tail and home_tail + "/" in p:
            return p.split(home_tail + "/", 1)[1]
    return p


def _num(x: Any) -> float | None:
    try:
        return round(float(x), 2)
    except (TypeError, ValueError):
        return None
