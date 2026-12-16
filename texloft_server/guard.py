"""Turns bad write requests away before their bodies are read: sign-in, the CSRF header for cookie writes
(`X-Texloft: 1`), read-only keys, press keys outside /press/* (and other tokens inside), and body size caps."""

from __future__ import annotations

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .deps import COOKIE, CSRF_HEADER, PRESS_PREFIX

MB = 1 << 20
OPEN = ("/api/v1/auth/login", "/api/v1/auth/register", "/api/v1/auth/reset")
WRITES = ("POST", "PUT", "PATCH", "DELETE")


def cap(path: str) -> int:
    if path.startswith(PRESS_PREFIX):
        if path.endswith("/batch") or path.startswith(PRESS_PREFIX + "pdfs/"):
            return 150 * MB if "/pdfs/" in path else 32 * MB
        if path.startswith(PRESS_PREFIX + "commands/"):
            return 160 * MB
        return 8 * MB
    if path == "/api/v1/projects/import":
        return 201 * MB
    if path.endswith("/files/upload"):
        return 51 * MB
    return 4 * MB


class Guard:
    def __init__(self, app: ASGIApp, fastapi_app) -> None:  # type: ignore[no-untyped-def]
        self.app, self.fastapi_app = app, fastapi_app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"].startswith("/api/v1/"):
            no = self.refuse(Request(scope))
            if no:
                await no(scope, receive, send)
                return
            if scope["method"] in WRITES:
                receive = self.counted(receive, cap(scope["path"]))
        await self.app(scope, receive, send)

    @staticmethod
    def counted(receive: Receive, limit: int) -> Receive:
        """Ends the request once more than `limit` bytes arrive (a chunked body has no Content-Length to check)."""
        got = 0

        async def inner():  # type: ignore[no-untyped-def]
            nonlocal got
            msg = await receive()
            got += len(msg.get("body") or b"")
            if got > limit + MB:
                raise HTTPException(413, f"That's larger than {max(1, limit // MB)} MB.")
            return msg
        return inner

    def refuse(self, r: Request) -> JSONResponse | None:
        def say(status: int, detail: str) -> JSONResponse:
            return JSONResponse({"detail": detail}, status_code=status, headers={"Connection": "close"})

        path = r.url.path
        h = r.headers.get("authorization", "")
        bearer = h[7:].strip() if h.lower().startswith("bearer ") else None
        write = r.method in WRITES
        if path.startswith(PRESS_PREFIX):
            got = self.fastapi_app.state.auth.check(bearer)
            if not got or got[1]["scope"] != "press":
                return say(401 if not got else 403, "Use the press key made by Add a computer.")
        elif write and path not in OPEN:
            got = self.fastapi_app.state.auth.check(bearer or r.cookies.get(COOKIE))
            if not got:
                return say(401, "Sign in first.")
            if bearer is None and r.headers.get(CSRF_HEADER) != "1":
                return say(403, "Missing the X-Texloft: 1 header.")
            tok = got[1]
            if tok["scope"] == "press":
                return say(403, "A press key can only be used by the press.")
            if tok["scope"] == "read":
                return say(403, "This API key is read-only.")
        if write:
            limit = cap(path)
            length = r.headers.get("content-length")
            if length is not None and (not length.isdigit() or int(length) > limit):
                return say(413, f"That's larger than {max(1, limit // MB)} MB.")
        return None
