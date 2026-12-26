"""Computers, press installation commands, folder picker and scans."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from .core import Core, clean_roots
from .db import Conflict, Invalid, NotFound, jdump, jload, marks
from .deps import Ctx, From, current, need_full
from .store.library import scan_out
from .timewords import within

router = APIRouter(prefix="/api/v1")


def _core(r: Request) -> Core:
    return r.app.state.core


def _base_url(request: Request) -> str:
    host = request.headers.get("host") or f"127.0.0.1:{_core(request).settings.port}"
    scheme = request.headers.get("x-forwarded-proto") or request.url.scheme or "http"
    return f"{scheme}://{host}"


def install_commands(base: str, token: str) -> dict[str, str]:
    srv = base.rstrip("/")
    cmd = (f"mkdir -p ~/.local/bin && curl -fsS {srv}/press.py -o ~/.local/bin/texloft-press && "
           f"chmod +x ~/.local/bin/texloft-press && ~/.local/bin/texloft-press login {srv} --key {token} && "
           f"~/.local/bin/texloft-press install-service")
    return {"linux": cmd, "mac": cmd}


class ComputerIn(BaseModel):
    name: str
    os: str | None = None
    roots: list[str] | None = None


class ComputerPatch(BaseModel):
    name: str | None = None
    roots: list[str] | None = None
    ignore: list[str] | None = None
    enabled: bool | None = None
    auto_scan_hours: float | None = None
    watch: bool | None = None
    auto_clean: str | None = None
    pdf_beside: bool | None = None
    lent: bool | None = None


class ScanIn(BaseModel):
    computer_ids: list[int] | None = None


@router.get("/computers")
def list_computers(request: Request, start: From = None, to: str | None = None, by: str = "",
                   ctx: Ctx = Depends(current)) -> dict[str, Any]:
    lib = _core(request).lib(ctx.uid)
    return {"computers": [lib.computer_out(c) for c in lib.computers(start, to, by)]}


@router.post("/computers")
def add_computer(body: ComputerIn, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    lib = core.lib(ctx.uid)
    c, raw = core.add_computer(lib, ctx.actor, body.name, body.os, body.roots)
    return {"computer": lib.computer_out(c), "token": raw, "install": install_commands(_base_url(request), raw)}


@router.patch("/computers/{cid}")
def patch_computer(cid: int, body: ComputerPatch, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    lib = core.lib(ctx.uid)
    c = lib.computer(cid)
    sets: dict[str, Any] = {}
    if body.name is not None:
        name = body.name.strip()[:80]
        if not name:
            raise Invalid("Give the computer a name.")
        sets["name"] = name
    if body.roots is not None:
        sets["roots"] = jdump(clean_roots(body.roots))
    if body.ignore is not None:
        sets["ignore"] = jdump([str(p).strip() for p in body.ignore if str(p).strip()][:200])
    if body.enabled is not None:
        sets["enabled"] = 1 if body.enabled else 0
    if body.auto_scan_hours is not None:
        if body.auto_scan_hours < 0 or body.auto_scan_hours > 168:
            raise Invalid("auto_scan_hours must be between 0 and 168.")
        sets["auto_scan_hours"] = body.auto_scan_hours
    if body.watch is not None:
        sets["watch"] = 1 if body.watch else 0
    if body.auto_clean is not None:
        if body.auto_clean not in ("off", "after_build", "daily"):
            raise Invalid("auto_clean must be off, after_build or daily.")
        sets["auto_clean"] = body.auto_clean
    if body.pdf_beside is not None:
        sets["pdf_beside"] = 1 if body.pdf_beside else 0
    if body.lent is not None:
        if body.lent and not (jload(c["tex"], {}) or {}).get("sandbox"):
            raise Conflict("This computer can't be lent without a build sandbox (bwrap).")
        sets["lent"] = 1 if body.lent else 0
    if sets:
        core.edit_computer(lib, c, sets, ctx.actor)
    return {"computer": lib.computer_out(lib.computer(cid))}


@router.post("/computers/{cid}/key")
def rotate_key(cid: int, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    lib = core.lib(ctx.uid)
    raw = core.new_press_key(lib, cid, ctx.actor)
    return {"token": raw, "install": install_commands(_base_url(request), raw)}


@router.delete("/computers/{cid}")
def remove_computer(cid: int, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    core.delete_computer(core.lib(ctx.uid), cid, ctx.actor)
    return {"ok": True}


@router.get("/computers/{cid}/folders")
async def computer_folders(cid: int, request: Request, path: str = Query("~"),
                           ctx: Ctx = Depends(current)) -> dict[str, Any]:
    core = _core(request)
    c = core.lib(ctx.uid).computer(cid)
    res = await core.press(c["id"], "folders", {"abs": path}, timeout=20)
    return {"path": res.data.get("path") or path, "parent": res.data.get("parent"),
            "folders": res.data.get("folders") or []}


@router.post("/scan")
def request_scan(request: Request, body: ScanIn | None = None, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    return core.request_scan(core.lib(ctx.uid), body.computer_ids if body else None)


@router.get("/scans")
def list_scans(request: Request, computer_id: int | None = Query(None), limit: int = Query(20, ge=1, le=200),
               start: From = None, to: str | None = None, by: str = "", ctx: Ctx = Depends(current)) -> dict[str, Any]:
    core = _core(request)
    lib = core.lib(ctx.uid)
    where, args = within(start, to, by, core.changes.tz, "started_at", "COALESCE(finished_at, started_at)")
    if computer_id is not None:
        cids = [lib.computer(computer_id)["id"]]
    else:
        cids = [c["id"] for c in lib.computers() if c["user_id"] == ctx.uid]
    if not cids:
        return {"scans": []}
    only = " AND ".join([f"computer_id IN ({marks(len(cids))})", *where])
    rows = core.db.q(f"SELECT * FROM scans WHERE {only} ORDER BY id DESC LIMIT ?", [*cids, *args, limit])
    return {"scans": [scan_out(s) for s in rows]}


@router.get("/scans/{sid}")
def get_scan(sid: int, request: Request, ctx: Ctx = Depends(current)) -> dict[str, Any]:
    core = _core(request)
    s = core.db.one("SELECT s.* FROM scans s JOIN computers c ON c.id=s.computer_id WHERE s.id=? AND c.user_id=?",
                    (sid, ctx.uid))
    if not s:
        raise NotFound("No such scan.")
    return {"scan": scan_out(s)}
