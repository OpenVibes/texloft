"""Accounts, sessions, API keys and administration (owner/admin, sessions only)."""

from __future__ import annotations

import shutil
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

from . import __version__
from .auth import MIN_PASSWORD
from .core import Core
from .db import Conflict, Forbidden, Invalid, NotFound, iso
from .deps import COOKIE, Ctx, current, need_admin, need_session

router = APIRouter(prefix="/api/v1")


def _core(r: Request) -> Core:
    return r.app.state.core


def _set_cookie(resp: Response, token: str, days: int, request: Request) -> None:
    secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    resp.set_cookie(COOKIE, token, max_age=days * 86400, httponly=True, samesite="lax", secure=secure, path="/")


def _admins(core: Core) -> list[int]:
    return core.db.col("SELECT id FROM users WHERE role IN ('owner','admin') AND disabled=0")


class RegisterIn(BaseModel):
    email: str
    password: str
    name: str | None = None
    invite: str | None = None


class LoginIn(BaseModel):
    email: str
    password: str
    device: str | None = None


class ResetIn(BaseModel):
    token: str
    password: str


class MeIn(BaseModel):
    name: str


class PasswordIn(BaseModel):
    current: str
    new: str


class KeyIn(BaseModel):
    name: str
    scope: str = "full"


class PersonIn(BaseModel):
    role: str | None = None
    disabled: bool | None = None
    quota_mb: int | None = None


class DeletePersonIn(BaseModel):
    confirm_email: str


class InviteIn(BaseModel):
    email: str | None = None
    role: str = "member"
    days: float = 7


class AdminSettingsIn(BaseModel):
    ai_enabled: bool | None = None
    model: str | None = None
    embed_model: str | None = None
    registration: str | None = None
    keep_states_days: int | None = None
    trash_days: int | None = None


# ------------------------------------------------------------------ auth

@router.get("/auth/state")
def auth_state(request: Request) -> dict[str, Any]:
    auth = _core(request).auth
    return {"needs_owner": not auth.has_users(), "registration": auth.registration,
            "password_min": MIN_PASSWORD, "version": __version__}


@router.get("/auth/invite/{token}")
def invite_info(token: str, request: Request) -> dict[str, Any]:
    return _core(request).auth.invite_info(token)


@router.post("/auth/register")
def register(body: RegisterIn, request: Request, response: Response) -> dict[str, Any]:
    core = _core(request)
    user = core.auth.register(body.email, body.password, body.name or "", body.invite)
    raw, _ = core.auth.issue(user["id"], "session", "Browser")
    _set_cookie(response, raw, core.settings.session_days, request)
    core.bus.publish(_admins(core), {"type": "people.changed"})
    return {"token": raw, "user": core.auth.user_out(user)}


@router.post("/auth/login")
def login(body: LoginIn, request: Request, response: Response) -> dict[str, Any]:
    core = _core(request)
    user = core.auth.login(body.email, body.password)
    raw, _ = core.auth.issue(user["id"], "session", body.device or "Browser")
    _set_cookie(response, raw, core.settings.session_days, request)
    return {"token": raw, "user": core.auth.user_out(user)}


@router.post("/auth/reset")
def use_reset(body: ResetIn, request: Request, response: Response) -> dict[str, Any]:
    core = _core(request)
    user = core.auth.use_reset(body.token, body.password)
    raw, _ = core.auth.issue(user["id"], "session", "Browser")
    _set_cookie(response, raw, core.settings.session_days, request)
    return {"token": raw, "user": core.auth.user_out(user)}


@router.post("/auth/logout")
def logout(request: Request, response: Response, ctx: Ctx = Depends(current)) -> dict[str, Any]:
    if ctx.is_session:
        _core(request).auth.revoke(ctx.uid, ctx.token["id"], "session")
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.post("/auth/logout-all")
def logout_all(request: Request, response: Response, ctx: Ctx = Depends(need_session)) -> dict[str, Any]:
    _core(request).auth.revoke_all(ctx.uid)
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/auth/me")
def me(request: Request, ctx: Ctx = Depends(current)) -> dict[str, Any]:
    return {"user": _core(request).auth.user_out(ctx.user)}


@router.patch("/auth/me")
def patch_me(body: MeIn, request: Request, ctx: Ctx = Depends(need_session)) -> dict[str, Any]:
    u = _core(request).auth.rename(ctx.uid, body.name)
    return {"user": _core(request).auth.user_out(u)}


@router.post("/auth/password")
def change_password(body: PasswordIn, request: Request, ctx: Ctx = Depends(need_session)) -> dict[str, Any]:
    _core(request).auth.change_password(ctx.uid, body.current, body.new, ctx.token["id"])
    return {"ok": True}


@router.get("/auth/sessions")
def list_sessions(request: Request, ctx: Ctx = Depends(need_session)) -> dict[str, Any]:
    rows = _core(request).auth.sessions(ctx.uid)
    return {"sessions": [{"id": s["id"], "name": s["name"], "created_at": iso(s["created_at"]),
                          "last_used_at": iso(s["last_used_at"]), "current": s["id"] == ctx.token["id"]} for s in rows]}


@router.delete("/auth/sessions/{sid}")
def delete_session(sid: int, request: Request, ctx: Ctx = Depends(need_session)) -> dict[str, Any]:
    if not _core(request).auth.revoke(ctx.uid, sid, "session"):
        raise NotFound("No such session.")
    return {"ok": True}


# ------------------------------------------------------------------ keys

@router.get("/keys")
def list_keys(request: Request, ctx: Ctx = Depends(need_session)) -> dict[str, Any]:
    auth = _core(request).auth
    return {"keys": [auth.key_out(k) for k in auth.keys(ctx.uid)]}


@router.post("/keys")
def create_key(body: KeyIn, request: Request, ctx: Ctx = Depends(need_session)) -> dict[str, Any]:
    if body.scope not in ("full", "read"):
        raise Invalid("scope must be full or read.")
    auth = _core(request).auth
    raw, row = auth.issue(ctx.uid, "key", body.name, body.scope)
    return {"key": auth.key_out(row), "token": raw}


@router.delete("/keys/{kid}")
def delete_key(kid: int, request: Request, ctx: Ctx = Depends(need_session)) -> dict[str, Any]:
    if not _core(request).auth.revoke(ctx.uid, kid, "key"):
        raise NotFound("No such key.")
    return {"ok": True}


# ------------------------------------------------------------------ admin

def _person_out(core: Core, u: dict[str, Any]) -> dict[str, Any]:
    db = core.db
    uid = u["id"]
    out = core.auth.user_out(u)
    own_bytes = db.val(
        "SELECT COALESCE(SUM(b.size),0) FROM blobs b WHERE b.sha IN "
        "(SELECT DISTINCT r.sha FROM refs r WHERE r.owner IN "
        "(SELECT 'v:' || id FROM versions WHERE user_id=? UNION SELECT 's:' || id FROM states WHERE user_id=? "
        "UNION SELECT 'b:' || id FROM builds WHERE user_id=?))",
        (uid, uid, uid), default=0)
    guest_bytes = db.val(
        "SELECT COALESCE(SUM(b.size),0) FROM blobs b WHERE b.sha IN "
        "(SELECT DISTINCT r.sha FROM refs r WHERE r.owner IN "
        "(SELECT 'v:' || v.id FROM versions v JOIN computers c ON c.id=v.computer_id WHERE v.user_id=? AND c.user_id!=?))",
        (uid, uid), default=0)
    out.update({
        "computers": db.val("SELECT COUNT(*) FROM computers WHERE user_id=?", (uid,), default=0),
        "projects": db.val("SELECT COUNT(*) FROM projects WHERE user_id=?", (uid,), default=0),
        "versions": db.val("SELECT COUNT(*) FROM versions WHERE user_id=? AND removed=0", (uid,), default=0),
        "bytes": own_bytes,
        "guest_bytes": guest_bytes,
        "keys": db.val("SELECT COUNT(*) FROM tokens WHERE user_id=? AND kind='key' AND scope!='press'", (uid,), default=0),
        "quota_mb": u.get("quota_mb", 0),
    })
    return out


@router.get("/admin/people")
def admin_people(request: Request, _ctx: Ctx = Depends(need_admin)) -> dict[str, Any]:
    core = _core(request)
    users = core.db.q("SELECT * FROM users ORDER BY id")
    return {"people": [_person_out(core, u) for u in users], "invites": core.auth.invites()}


@router.patch("/admin/people/{uid}")
def admin_patch_person(uid: int, body: PersonIn, request: Request, ctx: Ctx = Depends(need_admin)) -> dict[str, Any]:
    core = _core(request)
    u = core.auth.get_user(uid)
    if u["role"] == "owner":
        raise Forbidden("The owner account can't be changed here.")
    sets: dict[str, Any] = {}
    if body.role is not None:
        if body.role not in ("admin", "member"):
            raise Invalid("role must be admin or member.")
        if ctx.user["role"] != "owner":
            raise Forbidden("Only the owner can change roles.")
        sets["role"] = body.role
    if body.disabled is not None:
        if u["id"] == ctx.uid:
            raise Forbidden("You can't disable your own account.")
        if u["role"] == "admin" and ctx.user["role"] != "owner":
            raise Forbidden("Only the owner can disable an admin.")
        sets["disabled"] = 1 if body.disabled else 0
    if body.quota_mb is not None:
        if body.quota_mb < 0:
            raise Invalid("quota_mb must be 0 or more.")
        sets["quota_mb"] = body.quota_mb
    if sets:
        core.db.x(f"UPDATE users SET {', '.join(f'{k}=?' for k in sets)} WHERE id=?", [*sets.values(), uid])
        if sets.get("disabled"):
            core.auth.revoke_all(uid)
        core.bus.publish(_admins(core), {"type": "people.changed"})
    return {"person": _person_out(core, core.auth.get_user(uid))}


@router.delete("/admin/people/{uid}")
def admin_delete_person(uid: int, body: DeletePersonIn, request: Request, ctx: Ctx = Depends(need_admin)) -> dict[str, Any]:
    core = _core(request)
    u = core.auth.get_user(uid)
    if u["role"] == "owner":
        raise Forbidden("The owner account can't be removed.")
    if u["role"] == "admin" and ctx.user["role"] != "owner":
        raise Forbidden("Only the owner can remove an admin.")
    if (body.confirm_email or "").strip().lower() != u["email"]:
        raise Invalid("confirm_email doesn't match that account.")
    cids = core.db.col("SELECT id FROM computers WHERE user_id=?", (uid,))
    vids = core.db.col("SELECT id FROM versions WHERE user_id=?", (uid,))
    sids = core.db.col("SELECT id FROM states WHERE user_id=?", (uid,))
    bids = core.db.col("SELECT id FROM builds WHERE user_id=?", (uid,))
    with core.db.tx():
        core.db.x("DELETE FROM fts WHERE uid=?", (uid,))
        core.db.x("DELETE FROM users WHERE id=?", (uid,))
    for vid in vids:
        core.blobs.drop_refs(f"v:{vid}")
    for sid in sids:
        core.blobs.drop_refs(f"s:{sid}")
    for bid in bids:
        core.blobs.drop_refs(f"b:{bid}")
    for cid in cids:
        core.hub.forget(cid)
    core.bus.publish(_admins(core), {"type": "people.changed"})
    return {"ok": True}


@router.post("/admin/invites")
def admin_create_invite(body: InviteIn, request: Request, ctx: Ctx = Depends(need_admin)) -> dict[str, Any]:
    if body.role == "admin" and ctx.user["role"] != "owner":
        raise Forbidden("Only the owner can invite an admin.")
    core = _core(request)
    raw, row = core.auth.create_invite(ctx.uid, body.email, body.role, body.days)
    row["by_name"] = ctx.user.get("name")
    row["by_email"] = ctx.user["email"]
    core.bus.publish(_admins(core), {"type": "people.changed"})
    return {"invite": core.auth.invite_out(row), "token": raw, "path": f"/app/#/join/{raw}"}


@router.delete("/admin/invites/{iid}")
def admin_delete_invite(iid: int, request: Request, _ctx: Ctx = Depends(need_admin)) -> dict[str, Any]:
    core = _core(request)
    if not core.db.x("DELETE FROM links WHERE id=? AND kind='invite'", (iid,)).rowcount:
        raise NotFound("No such invite.")
    core.bus.publish(_admins(core), {"type": "people.changed"})
    return {"ok": True}


@router.post("/admin/people/{uid}/reset-link")
def admin_reset_link(uid: int, request: Request, ctx: Ctx = Depends(need_admin)) -> dict[str, Any]:
    core = _core(request)
    u = core.auth.get_user(uid)
    if u["role"] == "owner" and ctx.user["role"] != "owner":
        raise Forbidden("Only the owner can make a reset link for the owner.")
    raw, row = core.auth.create_reset(ctx.uid, uid)
    return {"token": raw, "path": f"/app/#/reset/{raw}", "expires_at": iso(row["expires_at"])}


def _admin_settings(core: Core) -> dict[str, Any]:
    ai_cfg = core.ai.cfg()
    return {
        "ai_enabled": ai_cfg["enabled"],
        "model": ai_cfg["model"],
        "embed_model": ai_cfg["embed_model"],
        "registration": core.auth.registration,
        "keep_states_days": int(core.setting("keep_states_days") or 0),
        "trash_days": int(core.setting("trash_days") or 30),
    }


@router.get("/admin/server")
def admin_server(request: Request, _ctx: Ctx = Depends(need_admin)) -> dict[str, Any]:
    core = _core(request)
    db_path = Path(core.db.path)
    db_bytes = sum(p.stat().st_size for p in (db_path, Path(str(db_path) + "-wal"), Path(str(db_path) + "-shm"))
                   if p.exists())
    by_kind = core.blobs.bytes_by_kind()
    try:
        disk_free = shutil.disk_usage(core.settings.data).free
    except OSError:
        disk_free = 0
    cids = core.db.col("SELECT id FROM computers")
    return {
        "version": __version__,
        "uptime_s": int(time.time() - core.started),
        "db_bytes": db_bytes,
        "blob_bytes": by_kind.get("source", 0),
        "pdf_bytes": by_kind.get("pdf", 0),
        "thumb_bytes": by_kind.get("thumb", 0),
        "disk_free": disk_free,
        "people": core.db.val("SELECT COUNT(*) FROM users", default=0),
        "computers_online": sum(1 for cid in cids if core.hub.online(cid)),
        "computers": len(cids),
        "builds_24h": core.db.val("SELECT COUNT(*) FROM builds WHERE queued_at>?", (time.time() - 86400,), default=0),
        "ai": core.ai.state(fresh=True),
        "settings": _admin_settings(core),
    }


@router.patch("/admin/settings")
def admin_patch_settings(body: AdminSettingsIn, request: Request, _ctx: Ctx = Depends(need_admin)) -> dict[str, Any]:
    core = _core(request)
    cur = dict(core.db.meta("settings", {}) or {})
    bump_all = False
    if body.ai_enabled is not None:
        cur["ai_enabled"] = bool(body.ai_enabled)
    if body.model is not None:
        m = body.model.strip()[:120]
        if not m:
            raise Invalid("model can't be empty.")
        cur["model"] = m
    if body.embed_model is not None:
        m = body.embed_model.strip()[:120]
        if not m:
            raise Invalid("embed_model can't be empty.")
        cur["embed_model"] = m
    if body.registration is not None:
        if body.registration not in ("closed", "invite", "open"):
            raise Invalid("registration must be closed, invite or open.")
        cur["registration"] = body.registration
    if body.keep_states_days is not None:
        if body.keep_states_days < 0 or body.keep_states_days > 3650:
            raise Invalid("keep_states_days must be between 0 and 3650.")
        cur["keep_states_days"] = body.keep_states_days
    if body.trash_days is not None:
        if body.trash_days < 1 or body.trash_days > 365:
            raise Invalid("trash_days must be between 1 and 365.")
        cur["trash_days"] = body.trash_days
        bump_all = True
    core.db.set_meta("settings", cur)
    core.ai._state = None
    if bump_all:
        core.db.x("UPDATE computers SET config_version=config_version+1")
    return {"settings": _admin_settings(core), "ai": core.ai.state(fresh=True)}
