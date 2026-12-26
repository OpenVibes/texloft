"""Request dependencies: who is calling, through what, and whether they may change things."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Query, Request

from .db import Actor, Forbidden, Unauthorized

COOKIE = "txs"
CSRF_HEADER = "x-texloft"
PRESS_PREFIX = "/api/v1/press/"
From = Annotated[str | None, Query(alias="from")]       # `from` is a word Python keeps for itself


@dataclass(frozen=True)
class Ctx:
    user: dict[str, Any]
    token: dict[str, Any]
    via: str = "web"

    @property
    def uid(self) -> int:
        return self.user["id"]

    @property
    def scope(self) -> str:
        return self.token["scope"] if self.token["kind"] == "key" else "full"

    @property
    def is_session(self) -> bool:
        return self.token["kind"] == "session"

    @property
    def admin(self) -> bool:
        return self.user["role"] in ("owner", "admin")

    @property
    def actor(self) -> Actor:
        if self.token["kind"] == "key":
            return Actor(self.token["name"] or "API key", "mcp" if self.via == "mcp" else "api", self.uid, "agent")
        return Actor(self.user.get("name") or self.user["email"].split("@")[0], self.via, self.uid, "me")


def bearer(request: Request) -> tuple[str | None, bool]:
    """(token, came as a cookie)."""
    h = request.headers.get("authorization") or ""
    if h.lower().startswith("bearer "):
        return h[7:].strip(), False
    return request.cookies.get(COOKIE), True


def _ctx(request: Request) -> Ctx:
    cached = getattr(request.state, "ctx", None)
    if cached:
        return cached
    raw, cookie = bearer(request)
    got = request.app.state.auth.check(raw)
    if not got:
        raise Unauthorized("Sign in first.")
    request.state.ctx = Ctx(got[0], got[1], "web" if cookie else "app")
    return request.state.ctx


def current(request: Request) -> Ctx:
    """Any signed-in person or full/read key. Press keys belong to /press/* only."""
    c = _ctx(request)
    if c.scope == "press":
        raise Forbidden("A press key can only be used by the press.")
    return c


def maybe(request: Request) -> Ctx | None:
    """The caller if signed in (for routes that also take signed links)."""
    try:
        return current(request)
    except (Unauthorized, Forbidden):
        return None


def need_full(request: Request) -> Ctx:
    c = current(request)
    if c.scope != "full":
        raise Forbidden("This API key is read-only.")
    return c


def need_session(request: Request) -> Ctx:
    c = need_full(request)
    if not c.is_session:
        raise Forbidden("Use the app (a signed-in session) for this, not an API key.")
    return c


def need_admin(request: Request) -> Ctx:
    c = need_session(request)
    if not c.admin:
        raise Forbidden("Only admins can do that.")
    return c


def need_press(request: Request) -> Ctx:
    c = _ctx(request)
    if c.scope != "press" or c.token.get("computer_id") is None:
        raise Forbidden("Use the press key made by Add a computer.")
    return c
