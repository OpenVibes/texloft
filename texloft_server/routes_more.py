"""Timeline, compare, restore, cleaning, trash, AI, SSE stream, settings, activity and storage."""

from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from .core import Core
from .db import Invalid, NotFound, jdump, jload, marks
from .deps import Ctx, From, current, need_full
from .store.library import is_text

router = APIRouter(prefix="/api/v1")


def _core(r: Request) -> Core:
    return r.app.state.core


class RestoreIn(BaseModel):
    key: str
    path: str | None = None


class ComparePdfIn(BaseModel):
    a: str
    b: str


class ExplainIn(BaseModel):
    build_id: int
    problem: int


class RewriteIn(BaseModel):
    version_id: int
    path: str
    text: str
    instruction: str = ""
    stream: bool = False


class AskIn(BaseModel):
    project_id: int
    question: str
    history: list[dict[str, Any]] | None = None


class UndoIn(BaseModel):
    force: bool = False


# ------------------------------------------------------------------ timeline & compare

@router.get("/projects/{pid}/timeline")
async def timeline(pid: int, request: Request, limit: int = Query(100, ge=1, le=500),
                   start: From = None, to: str | None = None, ctx: Ctx = Depends(current)) -> dict[str, Any]:
    core = _core(request)
    return {"moments": await core.history.timeline(core.lib(ctx.uid), pid, limit, start, to)}


@router.get("/projects/{pid}/moment")
async def get_moment(pid: int, request: Request, key: str = Query(...), path: str | None = Query(None),
                     ctx: Ctx = Depends(current)) -> dict[str, Any]:
    core = _core(request)
    return await core.history.moment(core.lib(ctx.uid), pid, key, path)


@router.post("/projects/{pid}/restore")
async def restore_moment(pid: int, body: RestoreIn, request: Request,
                         ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    return await core.history.restore(core.lib(ctx.uid), pid, body.key, body.path, ctx.actor)


@router.get("/projects/{pid}/compare")
async def compare_points(pid: int, request: Request, a: str = Query(...), b: str = Query(...),
                         path: str | None = Query(None), ctx: Ctx = Depends(current)) -> dict[str, Any]:
    core = _core(request)
    return await core.history.compare(core.lib(ctx.uid), pid, a, b, path)


@router.post("/projects/{pid}/compare/pdf")
async def compare_pdf(pid: int, body: ComparePdfIn, request: Request,
                      ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    lib = core.lib(ctx.uid)
    b = await core.history.compare_pdf(lib, pid, body.a, body.b, ctx.actor)
    return {"build": lib.build_out(b)}


# ------------------------------------------------------------------ cleaning & trash

@router.get("/leftovers")
def list_leftovers(request: Request, project_id: int | None = Query(None), computer_id: int | None = Query(None),
                   start: From = None, to: str | None = None, ctx: Ctx = Depends(current)) -> dict[str, Any]:
    core = _core(request)
    return core.cleaning.list(core.lib(ctx.uid), project_id, computer_id, start, to)


@router.post("/leftovers/clean")
async def clean_leftovers(request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    body = await request.json()
    if not isinstance(body, dict):
        raise Invalid("Expected a JSON object.")
    core = _core(request)
    return await core.cleaning.clean(core.lib(ctx.uid), body, ctx.actor)


@router.get("/trash")
def list_trash(request: Request, start: From = None, to: str | None = None, by: str = "",
               ctx: Ctx = Depends(current)) -> dict[str, Any]:
    core = _core(request)
    return core.cleaning.trash(core.lib(ctx.uid), start, to, by)


@router.post("/trash/{tid}/restore")
async def restore_trash(tid: int, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    return await core.cleaning.restore(core.lib(ctx.uid), tid, ctx.actor)


@router.delete("/trash/{tid}")
async def delete_trash(tid: int, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    await core.cleaning.purge(core.lib(ctx.uid), tid, ctx.actor)
    return {"ok": True}


# ------------------------------------------------------------------ AI

@router.get("/ai")
def ai_state(request: Request, _ctx: Ctx = Depends(current)) -> dict[str, Any]:
    return _core(request).ai.state()


@router.post("/ai/explain")
async def ai_explain(body: ExplainIn, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    lib = core.lib(ctx.uid)
    b = lib.build(body.build_id)
    problems = jload(b["problems"], [])
    if body.problem < 0 or body.problem >= len(problems):
        raise NotFound("No such problem in that build.")
    prob = problems[body.problem]
    v = lib.version(b["version_id"])
    text = None
    if prob.get("path"):
        try:
            text = (await core.edits.read(v, prob["path"]))["text"]
        except Exception:  # noqa: BLE001
            text = None
    return await asyncio.to_thread(core.ai.explain, prob, text, b["engine"])


@router.post("/ai/rewrite")
async def ai_rewrite(body: RewriteIn, request: Request, ctx: Ctx = Depends(need_full)) -> Any:
    core = _core(request)
    v = core.lib(ctx.uid).version(body.version_id, "edit")
    core.edits.entry(v, body.path)
    if body.stream:
        core.ai.require()

        async def gen() -> AsyncIterator[str]:
            it = iter(core.ai.rewrite_stream(body.text, body.instruction))
            while True:
                chunk = await asyncio.to_thread(lambda: next(it, None))
                if chunk is None:
                    break
                yield f"data:{json.dumps(chunk, ensure_ascii=False)}\n\n"

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
    return await asyncio.to_thread(core.ai.rewrite, body.text, body.instruction)


@router.post("/ai/ask")
async def ai_ask(body: AskIn, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    p = core.lib(ctx.uid).project(body.project_id)
    return await asyncio.to_thread(core.ai.ask, p["id"], body.question, body.history or [], p["role"] == "owner")


@router.post("/projects/{pid}/summarize")
async def summarize_project(pid: int, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    lib = core.lib(ctx.uid)
    p = lib.project(pid, "edit")
    core.ai.require()
    await asyncio.to_thread(core.ai.summarize, p["id"], True)
    return {"project": lib.project_out(lib.project(p["id"]))}


# ------------------------------------------------------------------ live events

@router.get("/stream")
async def stream(request: Request, ctx: Ctx = Depends(current)) -> StreamingResponse:
    bus = _core(request).bus
    sub = bus.subscribe(ctx.uid)

    async def gen() -> AsyncIterator[str]:
        try:
            yield ": connected\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    ev = await asyncio.wait_for(sub.queue.get(), timeout=20.0)
                    yield f"data:{json.dumps(ev, ensure_ascii=False)}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            bus.unsubscribe(sub)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ------------------------------------------------------------------ settings, activity, storage

@router.get("/settings")
def get_settings(request: Request, ctx: Ctx = Depends(current)) -> dict[str, Any]:
    return _core(request).settings_of(ctx.uid)


@router.patch("/settings")
async def patch_settings(request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    body = await request.json()
    if not isinstance(body, dict):
        raise Invalid("Expected a JSON object.")
    core = _core(request)
    cur = core.settings_of(ctx.uid)
    if "theme" in body:
        if body["theme"] not in ("dark", "paper"):
            raise Invalid("theme must be dark or paper.")
        cur["theme"] = body["theme"]
    if "build_on_save" in body:
        cur["build_on_save"] = bool(body["build_on_save"])
    if isinstance(body.get("editor"), dict):
        ed = dict(cur["editor"])
        for k in ("wrap", "vim", "spell", "autosave"):
            if k in body["editor"]:
                ed[k] = bool(body["editor"][k])
        if "font_size" in body["editor"]:
            fs = body["editor"]["font_size"]
            if not isinstance(fs, int) or isinstance(fs, bool) or not 10 <= fs <= 28:
                raise Invalid("font_size must be between 10 and 28.")
            ed["font_size"] = fs
        cur["editor"] = ed
    if isinstance(body.get("notify"), dict):
        nf = dict(cur["notify"])
        if "builds" in body["notify"]:
            if body["notify"]["builds"] not in ("all", "failed", "off"):
                raise Invalid("notify.builds must be all, failed or off.")
            nf["builds"] = body["notify"]["builds"]
        if "scans" in body["notify"]:
            nf["scans"] = bool(body["notify"]["scans"])
        cur["notify"] = nf
    core.db.x("UPDATE users SET settings=? WHERE id=?", (jdump(cur), ctx.uid))
    return core.settings_of(ctx.uid)


@router.get("/activity")
def list_activity(request: Request, project_id: int | None = Query(None), limit: int = Query(60, ge=1, le=200),
                  before: int | None = Query(None), start: From = None, to: str | None = None,
                  ctx: Ctx = Depends(current)) -> dict[str, Any]:
    core = _core(request)
    return core.activity.list(core.lib(ctx.uid), project_id, limit, before, start, to)


@router.get("/changes")
def list_changes(request: Request, start: From = None, to: str | None = None, kinds: str = "", actor: str = "",
                 limit: int = Query(50, ge=1, le=200), cursor: str | None = None, ctx: Ctx = Depends(current)) -> dict[str, Any]:
    """Everything that was made, changed or deleted, newest first (docs/CHANGES.md)."""
    core = _core(request)
    return core.changes.list(core.lib(ctx.uid), start, to, kinds, actor, limit, cursor)


@router.post("/activity/{aid}/undo")
async def undo_activity(aid: int, request: Request, body: UndoIn | None = None,
                        ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    return await core.activity.undo(core.lib(ctx.uid), aid, ctx.actor, force=bool(body.force) if body else False)


@router.get("/storage")
def storage(request: Request, ctx: Ctx = Depends(current)) -> dict[str, Any]:
    core = _core(request)
    db = core.db
    uid = ctx.uid

    def _sum_refs(owner_sql: str, kind: str) -> int:
        return db.val(f"SELECT COALESCE(SUM(b.size),0) FROM blobs b WHERE b.kind=? AND b.sha IN "
                      f"(SELECT DISTINCT r.sha FROM refs r WHERE r.owner IN ({owner_sql}))",
                      (kind, uid), default=0)

    sources = _sum_refs("SELECT 'v:' || id FROM versions WHERE user_id=?", "source")
    states = _sum_refs("SELECT 's:' || id FROM states WHERE user_id=?", "source")
    pdfs = db.val("SELECT COALESCE(SUM(b.size),0) FROM blobs b WHERE b.kind='pdf' AND b.sha IN "
                  "(SELECT DISTINCT r.sha FROM refs r WHERE r.owner IN "
                  "(SELECT 'v:' || id FROM versions WHERE user_id=? UNION SELECT 'b:' || id FROM builds WHERE user_id=?))",
                  (uid, uid), default=0)
    thumbs = db.val("SELECT COALESCE(SUM(t.size),0) FROM thumbs t WHERE t.sha IN "
                    "(SELECT DISTINCT r.sha FROM refs r WHERE r.owner IN "
                    "(SELECT 'v:' || id FROM versions WHERE user_id=?))", (uid,), default=0)

    comps = []
    for c in db.q("SELECT id, name FROM computers WHERE user_id=? ORDER BY id", (uid,)):
        vs = db.q("SELECT files FROM versions WHERE computer_id=? AND user_id=? AND removed=0", (c["id"], uid))
        proj_b = fig_b = 0
        for v in vs:
            for f in jload(v["files"], []):
                if f.get("state") == "missing":
                    continue
                sz = int(f.get("size") or 0)
                proj_b += sz
                if f.get("kind") == "figure" or not is_text(f):
                    fig_b += sz
        lo_b = db.val("SELECT COALESCE(SUM(size),0) FROM leftovers WHERE computer_id=?", (c["id"],), default=0)
        tr_b = db.val("SELECT COALESCE(SUM(bytes),0) FROM trash WHERE computer_id=? AND user_id=? AND gone=0",
                      (c["id"], uid), default=0)
        comps.append({"id": c["id"], "name": c["name"], "projects_bytes": proj_b, "figures_bytes": fig_b,
                      "leftovers_bytes": lo_b, "trash_bytes": tr_b, "build_cache_bytes": 0})

    biggest = []
    for p in db.q("SELECT id, title FROM projects WHERE user_id=?", (uid,)):
        vs = db.q("SELECT files FROM versions WHERE project_id=? AND copy_of IS NULL", (p["id"],))
        sz = sum(int(f.get("size") or 0) for v in vs for f in jload(v["files"], []) if f.get("state") != "missing")
        biggest.append({"project_id": p["id"], "title": p["title"], "bytes": sz})
    biggest.sort(key=lambda x: (-x["bytes"], x["project_id"]))

    return {
        "server": {"sources": sources, "states": states, "pdfs": pdfs, "thumbs": thumbs,
                   "total": sources + states + pdfs + thumbs},
        "computers": comps,
        "biggest": biggest[:15],
    }
