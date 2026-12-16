"""Press API (/api/v1/press/*): press keys only. Long-polling, command results, scans, uploads and build output."""

from __future__ import annotations

import base64
import gzip
import io
import json
from typing import Any

from fastapi import APIRouter, Depends, Query, Request

from .core import Core
from .db import Invalid
from .deps import Ctx, need_press

router = APIRouter(prefix="/api/v1/press")

MAX_JSON = 256 << 20


def _core(r: Request) -> Core:
    return r.app.state.core


async def _json_body(request: Request) -> dict[str, Any]:
    raw = await request.body()
    if (request.headers.get("content-encoding") or "").lower() == "gzip":
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(raw)) as z:
                raw = z.read(MAX_JSON + 1)
        except (OSError, EOFError):
            raise Invalid("Bad gzip body.") from None
        if len(raw) > MAX_JSON:
            raise Invalid("That batch is too large.")
    try:
        got = json.loads(raw.decode("utf-8")) if raw else {}
    except (ValueError, UnicodeDecodeError):
        raise Invalid("Bad JSON body.") from None
    if not isinstance(got, dict):
        raise Invalid("Expected a JSON object.")
    return got


@router.post("/hello")
async def press_hello(request: Request, ctx: Ctx = Depends(need_press)) -> dict[str, Any]:
    body = await _json_body(request)
    out = _core(request).ingest.hello(ctx.token["computer_id"], body)
    _core(request).hub.hello(ctx.token["computer_id"])
    return out


@router.get("/poll")
async def press_poll(request: Request, wait: float = Query(25, ge=0, le=60), v: int = Query(0),
                     ctx: Ctx = Depends(need_press)) -> dict[str, Any]:
    core = _core(request)
    cid = ctx.token["computer_id"]
    c = core.ingest.computer(cid)
    if v and c["config_version"] > v:
        core.hub.touch(cid)
        return {"commands": core.hub.take(cid), "config": core.ingest.config(c)}
    cmds = await core.hub.poll(cid, wait)
    c2 = core.ingest.computer(cid)
    cfg = core.ingest.config(c2) if (v and c2["config_version"] > v) else None
    return {"commands": cmds, "config": cfg}


@router.post("/commands/{cmd_id}/result")
async def press_command_result(cmd_id: str, request: Request, ctx: Ctx = Depends(need_press)) -> dict[str, Any]:
    core = _core(request)
    cid = ctx.token["computer_id"]
    ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if ctype == "application/octet-stream":
        raw = await request.body()
        hdr = request.headers.get("x-texloft-data") or ""
        try:
            data = json.loads(base64.b64decode(hdr).decode("utf-8")) if hdr else {}
        except (ValueError, UnicodeDecodeError):
            raise Invalid("Bad X-Texloft-Data header.") from None
        core.hub.resolve(cid, cmd_id, True, data=data if isinstance(data, dict) else {}, body=raw)
        return {"ok": True}
    body = await _json_body(request)
    ok = bool(body.get("ok"))
    core.hub.resolve(cid, cmd_id, ok, data=body.get("data") if isinstance(body.get("data"), dict) else None,
                     error=body.get("error"), code=body.get("code"))
    return {"ok": True}


@router.post("/scans")
async def press_start_scan(request: Request, ctx: Ctx = Depends(need_press)) -> dict[str, Any]:
    body = await _json_body(request)
    return _core(request).ingest.start_scan(ctx.token["computer_id"], str(body.get("trigger") or "schedule"))


@router.post("/scans/{sid}/batch")
async def press_scan_batch(sid: int, request: Request, ctx: Ctx = Depends(need_press)) -> dict[str, Any]:
    body = await _json_body(request)
    return _core(request).ingest.batch(ctx.token["computer_id"], sid, body)


@router.post("/scans/{sid}/finish")
async def press_scan_finish(sid: int, request: Request, ctx: Ctx = Depends(need_press)) -> dict[str, Any]:
    body = await _json_body(request)
    _core(request).ingest.finish_scan(ctx.token["computer_id"], sid, body)
    return {"ok": True}


@router.post("/changed")
async def press_changed(request: Request, ctx: Ctx = Depends(need_press)) -> dict[str, Any]:
    body = await _json_body(request)
    return _core(request).ingest.changed(ctx.token["computer_id"], body)


@router.post("/cleaned")
async def press_cleaned(request: Request, ctx: Ctx = Depends(need_press)) -> dict[str, Any]:
    body = await _json_body(request)
    _core(request).ingest.cleaned(ctx.token["computer_id"], body.get("entries") or [])
    return {"ok": True}


@router.put("/blobs/{sha}")
async def press_put_blob(sha: str, request: Request, ctx: Ctx = Depends(need_press)) -> dict[str, Any]:
    data = await request.body()
    _core(request).ingest.put_blob(ctx.token["computer_id"], sha, data)
    return {"ok": True}


@router.put("/pdfs/{sha}")
async def press_put_pdf(sha: str, request: Request, build: int | None = Query(None),
                        ctx: Ctx = Depends(need_press)) -> dict[str, Any]:
    data = await request.body()
    if build is not None:
        _core(request).builds.pdf_coming(ctx.token["computer_id"], build, sha)
    _core(request).ingest.put_pdf(ctx.token["computer_id"], sha, data)
    return {"ok": True}


@router.put("/thumbs/{sha}")
async def press_put_thumb(sha: str, request: Request, kind: str = Query("figure"),
                          ctx: Ctx = Depends(need_press)) -> dict[str, Any]:
    data = await request.body()
    mime = (request.headers.get("content-type") or "image/webp").split(";")[0].strip()
    _core(request).ingest.put_thumb(ctx.token["computer_id"], sha, kind, data, mime)
    return {"ok": True}


@router.post("/builds/{bid}/log")
async def press_build_log(bid: int, request: Request, ctx: Ctx = Depends(need_press)) -> dict[str, Any]:
    body = await _json_body(request)
    _core(request).builds.log(ctx.token["computer_id"], bid, str(body.get("text") or ""))
    return {"ok": True}


@router.post("/builds/{bid}/finish")
async def press_build_finish(bid: int, request: Request, ctx: Ctx = Depends(need_press)) -> dict[str, Any]:
    body = await _json_body(request)
    return _core(request).builds.finish(ctx.token["computer_id"], bid, body)
