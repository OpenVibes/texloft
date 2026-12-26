"""Versions, files, PDFs, covers, thumbnails, icons, SyncTeX, references, checks, exports, links and builds."""

from __future__ import annotations

import posixpath
import re
import time
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from . import bib, checks
from .core import Core
from .db import Conflict, Invalid, NotFound, Unauthorized, iso, jload, marks
from .deps import Ctx, From, current, maybe, need_full
from .hub import Offline, PressError, Timeout
from .store.builds import _rel_path
from .store.paths import inside, join, relative
from .timewords import within

router = APIRouter(prefix="/api/v1")

MAX_UPLOAD = 50 << 20
# Files come from people's folders: opened on their own, an SVG or HTML file must not run as a page of this site.
INERT = {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox"}
RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def _core(r: Request) -> Core:
    return r.app.state.core


def pdf_response(request: Request, data: bytes, etag_val: str, filename: str | None = None,
                 download: bool = False) -> Response:
    etag = f'"{etag_val}"'
    headers = {"ETag": etag, "Accept-Ranges": "bytes", "Cache-Control": "private, max-age=300"}
    if filename:
        disp = "attachment" if download else "inline"
        safe = filename.replace('"', "")
        headers["Content-Disposition"] = f'{disp}; filename="{safe}"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    rng = request.headers.get("range")
    if rng:
        m = RANGE_RE.match(rng.strip())
        if m:
            total = len(data)
            s_raw, e_raw = m.group(1), m.group(2)
            if s_raw == "" and e_raw:
                end = total - 1
                start = max(0, total - int(e_raw))
            else:
                start = int(s_raw) if s_raw else 0
                end = int(e_raw) if e_raw else total - 1
            if start >= total or start > end:
                return Response(status_code=416, headers={"Content-Range": f"bytes */{total}"})
            end = min(end, total - 1)
            headers["Content-Range"] = f"bytes {start}-{end}/{total}"
            headers["Content-Length"] = str(end - start + 1)
            return Response(content=data[start:end + 1], status_code=206, media_type="application/pdf", headers=headers)
    return Response(content=data, media_type="application/pdf", headers=headers)


def _signed_or_version(request: Request, vid: int, resource: str, v_param: str | None,
                       exp: str | None, sig: str | None) -> dict[str, Any]:
    core = _core(request)
    ctx = maybe(request)
    if ctx is not None:
        return core.lib(ctx.uid).version(vid)
    if sig and exp:
        row = core.db.one("SELECT * FROM versions WHERE id=?", (vid,))
        if not row:
            raise NotFound("No such version.")
        if core.auth.sig_ok(resource, v_param or "0", exp, sig, row["user_id"]):
            row["role"] = "owner"
            return row
    raise Unauthorized("Sign in first.")


class VersionPatch(BaseModel):
    label: str | None = None
    relation: str | None = None


class FileWriteIn(BaseModel):
    path: str
    text: str
    base_sha: str | None = None
    create: bool = False
    message: str | None = None


class FileMoveIn(BaseModel):
    path: str
    to: str


class BuildIn(BaseModel):
    engine: str | None = None
    clean: bool = False
    trigger: str = "button"


class ChecksIn(BaseModel):
    build: bool = False


class ShareLinkIn(BaseModel):
    days: int | None = 30


# ------------------------------------------------------------------ versions

@router.get("/versions/{vid}")
def get_version(vid: int, request: Request, ctx: Ctx = Depends(current)) -> dict[str, Any]:
    lib = _core(request).lib(ctx.uid)
    v = lib.version(vid)
    return {"version": lib.version_out(v, detail=True)}


@router.patch("/versions/{vid}")
def patch_version(vid: int, body: VersionPatch, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    lib = core.lib(ctx.uid)
    v = core.projects.update_version(lib, vid, body.model_dump(exclude_unset=True), ctx.actor)
    return {"version": lib.version_out(v, detail=True)}


# ------------------------------------------------------------------ files

@router.get("/versions/{vid}/files")
def version_files(vid: int, request: Request, state: str | None = Query(None),
                  ctx: Ctx = Depends(current)) -> dict[str, Any]:
    lib = _core(request).lib(ctx.uid)
    return lib.files_out(lib.version(vid), state or None)


@router.get("/versions/{vid}/file")
async def read_file(vid: int, request: Request, path: str = Query(...),
                    ctx: Ctx = Depends(current)) -> dict[str, Any]:
    core = _core(request)
    v = core.lib(ctx.uid).version(vid)
    return await core.edits.read(v, path)


@router.put("/versions/{vid}/file")
async def write_file(vid: int, body: FileWriteIn, request: Request,
                     ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    v = core.lib(ctx.uid).version(vid, "edit")
    return await core.edits.write(v, body.path, body.text, body.base_sha, ctx.actor,
                                  create=body.create, message=body.message)


@router.get("/versions/{vid}/raw")
async def read_raw(vid: int, request: Request, path: str = Query(...), download: int = Query(0),
                   ctx: Ctx = Depends(current)) -> Response:
    core = _core(request)
    v = core.lib(ctx.uid).version(vid)
    data, mime, rel = await core.edits.raw(v, path)
    headers = {} if mime == "application/pdf" else dict(INERT)
    if download:
        safe = posixpath.basename(rel).replace('"', "")
        headers["Content-Disposition"] = f'attachment; filename="{safe}"'
    return Response(content=data, media_type=mime, headers=headers)


@router.get("/versions/{vid}/thumb")
async def version_thumb(vid: int, request: Request, path: str = Query(...),
                        v: str | None = Query(None), exp: str | None = Query(None),
                        sig: str | None = Query(None)) -> Response:
    resource = f"/api/v1/versions/{vid}/thumb?path={quote(path, safe='/')}"
    ver = _signed_or_version(request, vid, resource, v, exp, sig)
    core = _core(request)
    p, f = core.edits.entry(ver, path)
    sha = f.get("sha") if f else None
    got = core.blobs.thumb(sha, "figure") if sha else None
    if got is None and core.hub.online(ver["computer_id"]):
        try:
            res = await core.press(ver["computer_id"], "thumb", {"abs": join(ver["dir"], p), "kind": "figure"},
                                   timeout=30, fallback=True)
            if res.body:
                mime = res.data.get("mime") or "image/webp"
                if sha:
                    core.blobs.put_thumb(sha, "figure", res.body, mime)
                got = (res.body, mime)
        except (Offline, Timeout, PressError, Conflict, NotFound):
            pass
    if got is None:
        raise NotFound("No thumbnail for this file.")
    return Response(content=got[0], media_type=got[1], headers={"Cache-Control": "private, max-age=86400", **INERT})


@router.get("/versions/{vid}/icon")
async def version_icon(vid: int, request: Request, command: str = Query(...),
                       v: str | None = Query(None), exp: str | None = Query(None),
                       sig: str | None = Query(None)) -> Response:
    resource = f"/api/v1/versions/{vid}/icon?command={quote(command)}"
    ver = _signed_or_version(request, vid, resource, v, exp, sig)
    core = _core(request)
    info = jload(ver["info"], {}) or {}
    ic = next((x for x in info.get("icons") or [] if x.get("command") == command), None)
    if not ic:
        raise NotFound("No such icon in this version.")
    key = core.icon_key(ic)
    got = core.blobs.thumb(key, "icon")
    if got is None:
        raise NotFound("That icon hasn't been rendered yet.")
    return Response(content=got[0], media_type=got[1] or "image/svg+xml",
                    headers={"Cache-Control": "private, max-age=86400", **INERT})


@router.post("/versions/{vid}/files/upload")
async def upload_file(vid: int, request: Request, file: UploadFile = File(...), path: str = Form(...),
                      ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    v = core.lib(ctx.uid).version(vid, "edit")
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise Invalid("Uploaded files are up to 50 MB.")
    return {"file": await core.edits.upload(v, path, data, ctx.actor)}


@router.post("/versions/{vid}/files/move")
async def move_file(vid: int, body: FileMoveIn, request: Request,
                    ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    v = core.lib(ctx.uid).version(vid, "edit")
    return await core.edits.move(v, body.path, body.to, ctx.actor)


@router.post("/versions/{vid}/files/adopt")
async def adopt_files(vid: int, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    body = await request.json()
    if not isinstance(body, dict):
        raise Invalid("Expected a JSON object.")
    core = _core(request)
    v = core.lib(ctx.uid).version(vid, "own")
    return await core.edits.adopt(v, body.get("items") or [], ctx.actor)


@router.delete("/versions/{vid}/file")
async def delete_file(vid: int, request: Request, path: str = Query(...),
                      ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    v = core.lib(ctx.uid).version(vid, "edit")
    return await core.edits.delete(v, path, ctx.actor)


# ------------------------------------------------------------------ PDF & cover

@router.get("/versions/{vid}/pdf")
def version_pdf(vid: int, request: Request, v: str | None = Query(None),
                exp: str | None = Query(None), sig: str | None = Query(None)) -> Response:
    ver = _signed_or_version(request, vid, f"/api/v1/versions/{vid}/pdf", v, exp, sig)
    core = _core(request)
    data = core.blobs.get(ver["pdf_sha"])
    if data is None:
        raise NotFound("There's no PDF yet.")
    return pdf_response(request, data, ver["pdf_sha"])


@router.get("/versions/{vid}/cover")
def version_cover(vid: int, request: Request, v: str | None = Query(None),
                  exp: str | None = Query(None), sig: str | None = Query(None)) -> Response:
    ver = _signed_or_version(request, vid, f"/api/v1/versions/{vid}/cover", v, exp, sig)
    core = _core(request)
    got = core.blobs.thumb(ver["pdf_sha"], "cover")
    if got is None:
        raise NotFound("There's no cover yet.")
    return Response(content=got[0], media_type=got[1], headers={"Cache-Control": "private, max-age=86400"})


# ------------------------------------------------------------------ SyncTeX

@router.get("/versions/{vid}/synctex/edit")
async def synctex_edit(vid: int, request: Request, page: int = Query(..., ge=1),
                       x: float = Query(...), y: float = Query(...),
                       ctx: Ctx = Depends(current)) -> dict[str, Any]:
    core = _core(request)
    v = core.lib(ctx.uid).version(vid)
    if not v["synctex"]:
        raise Conflict("Build this document here first so SyncTeX is available.", code="no_synctex")
    res = await core.press(v["computer_id"], "synctex_edit",
                           {"abs_root": v["path"], "page": page, "x": x, "y": y}, timeout=15)
    raw_path = res.data.get("path") or v["root"]
    rel = _rel_path(v, raw_path)
    if v["role"] != "owner" and rel.startswith("../"):
        raise NotFound("That line is outside the shared folder.")
    return {"path": rel, "line": int(res.data.get("line") or 1), "column": res.data.get("column")}


@router.get("/versions/{vid}/synctex/view")
async def synctex_view(vid: int, request: Request, path: str = Query(...), line: int = Query(..., ge=1),
                       ctx: Ctx = Depends(current)) -> dict[str, Any]:
    core = _core(request)
    v = core.lib(ctx.uid).version(vid)
    if not v["synctex"]:
        raise Conflict("Build this document here first so SyncTeX is available.", code="no_synctex")
    p, _ = core.edits.entry(v, path)
    res = await core.press(v["computer_id"], "synctex_view",
                           {"abs_root": v["path"], "path": p, "line": line}, timeout=15)
    return {"page": int(res.data.get("page") or 1), "x": float(res.data.get("x") or 0),
            "y": float(res.data.get("y") or 0), "w": float(res.data.get("w") or 0),
            "h": float(res.data.get("h") or 0)}


# ------------------------------------------------------------------ references & checks

def _references_for(core: Core, lib: Any, v: dict[str, Any]) -> dict[str, Any]:
    info = jload(v["info"], {}) or {}
    entries = []
    bbl_text = None
    for f in lib.visible_files(v):
        if f.get("state") == "missing" or not f.get("sha"):
            continue
        if f.get("kind") == "bib" or f["path"].lower().endswith(".bib"):
            txt = core.blobs.text(f["sha"])
            if txt:
                entries.extend(bib.parse_bib(txt, f["path"]))
        elif f["path"].lower().endswith(".bbl"):
            bbl_text = core.blobs.text(f["sha"])
    return bib.references(entries, info.get("cites") or [], bbl=bbl_text)


@router.get("/versions/{vid}/references")
def version_references(vid: int, request: Request, ctx: Ctx = Depends(current)) -> dict[str, Any]:
    core = _core(request)
    lib = core.lib(ctx.uid)
    return _references_for(core, lib, lib.version(vid))


async def _run_checks(core: Core, lib: Any, v: dict[str, Any]) -> dict[str, Any]:
    info = jload(v["info"], {}) or {}
    p = core.db.one("SELECT page_limit, blind FROM projects WHERE id=?", (v["project_id"],)) or {}
    files_data = lib.files_out(v)["files"]
    texts: dict[str, str] = {}
    for f in lib.visible_files(v):
        if f.get("sha") and f.get("state") != "missing":
            t = core.blobs.text(f["sha"])
            if t is not None:
                texts[f["path"]] = t
    refs = _references_for(core, lib, v)
    lb = lib.last_builds([v["id"]]).get(v["id"])
    problems = jload(lb["problems"], []) if lb else None
    fonts = None
    page_size = None
    pdf_info = None
    pages = v["pdf_pages"]
    if v["pdf_sha"] and core.hub.online(v["computer_id"]):
        try:
            res = await core.press(v["computer_id"], "pdf_check", {"abs_root": v["path"]}, timeout=20, fallback=True)
            fonts = res.data.get("fonts")
            page_size = res.data.get("page_size")
            pdf_info = res.data.get("info")
            if res.data.get("pages") is not None:
                pages = res.data["pages"]
        except (Offline, Timeout, PressError, Conflict, NotFound):
            pass
    ctx_map = {
        "info": info,
        "texts": texts,
        "files": files_data,
        "references": refs,
        "problems": problems,
        "pages": pages,
        "page_limit": p.get("page_limit"),
        "blind": bool(p.get("blind")),
        "authors": info.get("authors") or [],
        "fonts": fonts,
        "page_size": page_size,
        "pdf_info": pdf_info,
        "pdf": lib.pdf_state(v, lb),
    }
    res_checks = checks.run(ctx_map)
    return {"ran_at": iso(time.time()), **res_checks}


@router.get("/versions/{vid}/checks")
async def get_checks(vid: int, request: Request, ctx: Ctx = Depends(current)) -> dict[str, Any]:
    core = _core(request)
    lib = core.lib(ctx.uid)
    return await _run_checks(core, lib, lib.version(vid))


@router.post("/versions/{vid}/checks")
async def run_checks(vid: int, request: Request, body: ChecksIn | None = None,
                     ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    lib = core.lib(ctx.uid)
    v = lib.version(vid, "edit" if (body and body.build) else "view")
    if body and body.build:
        b = core.builds.request(v, ctx.actor, trigger="check")
        await core.builds.wait(b["id"], timeout=120)
        v = lib.version(vid)
    return await _run_checks(core, lib, v)


# ------------------------------------------------------------------ export & share links

@router.get("/versions/{vid}/export")
async def export_version(vid: int, request: Request, what: str = Query("sources"),
                         ctx: Ctx = Depends(current)) -> Response:
    core = _core(request)
    lib = core.lib(ctx.uid)
    v = lib.version(vid)
    data, name, mime = await core.exports.export(lib, v, what)
    return Response(content=data, media_type=mime,
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/versions/{vid}/share")
def share_version(vid: int, request: Request, body: ShareLinkIn | None = None,
                  ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    return core.projects.make_link(core.lib(ctx.uid), vid, body.days if body else 30, ctx.actor)


@router.get("/projects/{pid}/links")
def project_links(pid: int, request: Request, start: From = None, to: str | None = None,
                  ctx: Ctx = Depends(current)) -> dict[str, Any]:
    core = _core(request)
    return {"links": core.projects.links(core.lib(ctx.uid), pid, start, to)}


@router.delete("/links/{lid}")
def delete_link(lid: int, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    core.projects.drop_link(core.lib(ctx.uid), lid, ctx.actor)
    return {"ok": True}


# ------------------------------------------------------------------ builds

@router.post("/versions/{vid}/build")
def start_build(vid: int, request: Request, body: BuildIn | None = None,
                ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    lib = core.lib(ctx.uid)
    v = lib.version(vid, "edit")
    b = core.builds.request(v, ctx.actor, engine=body.engine if body else None,
                            clean=bool(body.clean) if body else False,
                            trigger=body.trigger if body else "button")
    return {"build": lib.build_out(b)}


@router.post("/builds/{bid}/cancel")
async def cancel_build(bid: int, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    lib = core.lib(ctx.uid)
    b = await core.builds.cancel(lib, bid, ctx.actor)
    return {"build": lib.build_out(b)}


@router.get("/builds/{bid}")
def get_build(bid: int, request: Request, ctx: Ctx = Depends(current)) -> dict[str, Any]:
    lib = _core(request).lib(ctx.uid)
    b = lib.build(bid)
    return {"build": lib.build_out(b, problems=True)}


@router.get("/builds/{bid}/log")
def get_build_log(bid: int, request: Request, ctx: Ctx = Depends(current)) -> PlainTextResponse:
    core = _core(request)
    b = core.lib(ctx.uid).build(bid)
    return PlainTextResponse(core.builds.log_text(b))


@router.get("/builds/{bid}/pdf")
def get_build_pdf(bid: int, request: Request, v: str | None = Query(None),
                  exp: str | None = Query(None), sig: str | None = Query(None)) -> Response:
    core = _core(request)
    ctx = maybe(request)
    if ctx is not None:
        b = core.lib(ctx.uid).build(bid)
    elif sig and exp:
        b = core.db.one("SELECT * FROM builds WHERE id=?", (bid,))
        if not b:
            raise NotFound("No such build.")
        if not core.auth.sig_ok(f"/api/v1/builds/{bid}/pdf", v or "0", exp, sig, b["user_id"]):
            raise Unauthorized("Sign in first.")
    else:
        raise Unauthorized("Sign in first.")
    data = core.blobs.get(b["pdf_sha"])
    if data is None:
        raise NotFound("This build has no PDF.")
    return pdf_response(request, data, b["pdf_sha"])


@router.get("/builds")
def list_builds(request: Request, project_id: int | None = Query(None), version_id: int | None = Query(None),
                limit: int = Query(30, ge=1, le=200), start: From = None, to: str | None = None, by: str = "",
                ctx: Ctx = Depends(current)) -> dict[str, Any]:
    core = _core(request)
    lib = core.lib(ctx.uid)
    where, args = within(start, to, by, core.changes.tz, "queued_at", "COALESCE(finished_at, started_at, queued_at)")
    if version_id is not None:
        mine, ids = "version_id=?", [lib.version(version_id)["id"]]
    elif project_id is not None:
        mine, ids = "project_id=?", [lib.project(project_id)["id"]]
    else:
        pids = lib.visible_project_ids()
        mine, ids = f"(user_id=? OR project_id IN ({marks(len(pids))}))", [ctx.uid] + (pids or [0])
    rows = core.db.q(f"SELECT * FROM builds WHERE {' AND '.join([mine, *where])} ORDER BY id DESC LIMIT ?", [*ids, *args, limit])
    return {"builds": [lib.build_out(b) for b in rows]}
