"""The FastAPI app: REST under /api/v1, the web app at /app/, the landing page at /,
the press at /press.py, shared PDFs at /s/<token>, and MCP at /mcp."""

from __future__ import annotations

import asyncio
import html
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.routing import Mount, Route

from . import __version__
from .config import Settings
from .core import Core
from .db import LoftError, NotFound, jload
from .guard import Guard
from .routes_auth import router as auth_router
from .routes_computers import router as computers_router
from .routes_library import router as library_router
from .routes_more import router as more_router
from .routes_press import router as press_router
from .routes_versions import pdf_response, router as versions_router
from .store.paths import stem
from .timewords import BadTime

WEB = Path(__file__).parent / "web"
HTML_CSP = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; connect-src 'self'; frame-src 'self' blob:; object-src 'self'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
PLACEHOLDER = """<!doctype html><meta charset="utf-8"><title>Texloft</title>
<body style="font:16px system-ui;margin:12vh auto;max-width:34rem;padding:0 1rem;background:#0B0E11;color:#E8EDF0">
<h1>Texloft</h1><p>The web app isn't in this build. The API is at <a href="/api/docs" style="color:#9ADCF0">/api/docs</a>.</p>"""


class Site(StaticFiles):
    def __init__(self, directory: Path, spa: bool = False) -> None:
        super().__init__(directory=directory, html=True, check_dir=False)
        self.root, self.spa = Path(directory), spa

    async def get_response(self, path: str, scope):  # type: ignore[no-untyped-def]
        if not (self.root / "index.html").is_file():
            return HTMLResponse(PLACEHOLDER)
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as e:
            if e.status_code == 404 and self.spa and "." not in path.rsplit("/", 1)[-1]:
                return await super().get_response("index.html", scope)
            raise


def _press_bundle() -> str:
    try:
        from .tex import bundle  # noqa: PLC0415

        return bundle.build()
    except ImportError:
        return (Path(__file__).parent / "tex" / "press.py").read_text(encoding="utf-8")


def _share_html(title: str, token: str, pages: int | None) -> str:
    t = html.escape(title)
    pdf_url = f"/s/{html.escape(token)}/pdf"
    meta = f"{pages} page{'s' if pages != 1 else ''}" if pages else "PDF"
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{t} — Texloft</title>
<link rel="icon" href="/favicon.png">
<style>
  :root {{ color-scheme: dark; }}
  html, body {{ margin: 0; height: 100%; background: #0B0E11; color: #E8EDF0;
    font: 14px/1.5 -apple-system, BlinkMacSystemFont, "Inter", system-ui, sans-serif; }}
  body {{ display: flex; flex-direction: column; }}
  header {{ display: flex; align-items: center; justify-content: space-between; gap: 16px;
    padding: 12px 18px; background: #12161A; border-bottom: 1px solid #262D33; }}
  .title {{ display: flex; align-items: baseline; gap: 10px; min-width: 0; }}
  .title b {{ font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .title span {{ color: #8C979F; font-size: 12.5px; }}
  a.dl {{ background: #9ADCF0; color: #0B0E11; text-decoration: none; font-weight: 600;
    padding: 6px 12px; border-radius: 8px; white-space: nowrap; }}
  iframe {{ flex: 1; border: 0; width: 100%; background: #191E23; }}
</style>
</head>
<body>
<header>
  <div class="title"><b>{t}</b><span>{meta}</span></div>
  <a class="dl" href="{pdf_url}?download=1">Download PDF</a>
</header>
<iframe src="{pdf_url}" title="{t}"></iframe>
</body>
</html>"""


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    core = Core(settings)

    @asynccontextmanager
    async def lifespan(a: FastAPI) -> AsyncIterator[None]:
        loop = asyncio.get_running_loop()
        core.loop = loop
        core.bus.bind(loop)
        core.notifier.start()
        tasks: list[asyncio.Task] = []
        if settings.run_background:
            tasks.append(asyncio.create_task(core.background()))
        async with AsyncExitStack() as stack:
            for srv in getattr(a.state, "mcp", {}).values():
                await stack.enter_async_context(srv.session_manager.run())
            yield
        core.updater.stop()
        for t in tasks:
            t.cancel()
        for t in tasks:
            with suppress(asyncio.CancelledError):
                await t
        await asyncio.to_thread(core.notifier.stop)

    app = FastAPI(title="Texloft", version=__version__, docs_url="/api/docs", redoc_url=None,
                  openapi_url="/api/openapi.json", lifespan=lifespan)
    app.state.core = core
    app.state.settings = settings
    app.state.db = core.db
    app.state.auth = core.auth
    app.state.bus = core.bus

    app.include_router(auth_router)
    app.include_router(computers_router)
    app.include_router(library_router)
    app.include_router(versions_router)
    app.include_router(more_router)
    app.include_router(press_router)

    try:
        from .mcp_tools import create_mcp  # noqa: PLC0415

        app.state.mcp, mcp_asgi = create_mcp(app)
        for path in ("/mcp", "/mcp/"):
            app.router.routes.append(Route(path, endpoint=mcp_asgi, methods=["GET", "POST", "DELETE"],
                                           include_in_schema=False))
    except ImportError:
        app.state.mcp = {}

    @app.exception_handler(LoftError)
    async def _err(_: Request, e: LoftError) -> JSONResponse:
        return JSONResponse(e.body(), status_code=e.status)

    @app.exception_handler(BadTime)
    async def _bad_time(_: Request, e: BadTime) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, status_code=400)

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, e: RequestValidationError) -> JSONResponse:
        first = e.errors()[0] if e.errors() else {}
        where = ".".join(str(x) for x in first.get("loc", ())[1:])
        return JSONResponse({"detail": f"{where + ': ' if where else ''}{first.get('msg', 'Invalid request.')}"},
                            status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, e: StarletteHTTPException) -> JSONResponse:
        return JSONResponse({"detail": e.detail if isinstance(e.detail, str) else "Error."},
                            status_code=e.status_code, headers=getattr(e, "headers", None))

    app.add_middleware(Guard, fastapi_app=app)

    @app.middleware("http")
    async def _headers(request: Request, call_next):  # type: ignore[no-untyped-def]
        r = await call_next(request)
        r.headers.setdefault("X-Content-Type-Options", "nosniff")
        r.headers.setdefault("Referrer-Policy", "no-referrer")
        if not request.url.path.startswith("/api/"):
            r.headers.setdefault("Cache-Control", "no-cache")
        if (r.headers.get("content-type") or "").lower().startswith("text/html") and not request.url.path.startswith("/api/docs"):
            r.headers.setdefault("Content-Security-Policy", HTML_CSP)
        return r

    @app.get("/api/v1/health")
    def health() -> dict[str, object]:
        return {"app": "texloft", "version": __version__, "ok": True}

    @app.get("/press.py", include_in_schema=False)
    def press_source() -> PlainTextResponse:
        return PlainTextResponse(_press_bundle(), media_type="text/x-python")

    @app.get("/s/{token}", include_in_schema=False)
    def share_page(token: str) -> HTMLResponse:
        _r, v = core.projects.open_link(token)
        if not v.get("pdf_sha") or not core.blobs.has(v["pdf_sha"]):
            raise NotFound("There's no PDF for this shared link yet.")
        p = core.db.one("SELECT title FROM projects WHERE id=?", (v["project_id"],)) if v.get("project_id") else None
        info = jload(v["info"], {}) or {}
        title = (p and p["title"]) or info.get("title") or stem(v["root"])
        return HTMLResponse(_share_html(title, token, v.get("pdf_pages")))

    @app.get("/s/{token}/pdf", include_in_schema=False)
    def share_pdf(token: str, request: Request, download: int = 0) -> Response:
        r, v = core.projects.open_link(token)
        data = core.blobs.get(v.get("pdf_sha"))
        if data is None:
            raise NotFound("There's no PDF for this shared link yet.")
        core.db.x("UPDATE share_links SET opens=opens+1 WHERE id=?", (r["id"],))
        p = core.db.one("SELECT title FROM projects WHERE id=?", (v["project_id"],)) if v.get("project_id") else None
        fname = f"{stem((p and p['title']) or v['root'])}.pdf"
        return pdf_response(request, data, v["pdf_sha"], filename=fname, download=bool(download))

    @app.get("/app", include_in_schema=False)
    def app_redirect() -> RedirectResponse:
        return RedirectResponse("/app/")

    app.router.routes.append(Mount("/app", app=Site(WEB / "app", spa=True), name="web"))
    app.router.routes.append(Mount("/", app=Site(WEB / "landing"), name="landing"))
    return app
