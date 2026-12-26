"""MCP server at /mcp (streamable HTTP, Bearer txk_ API key, mcp<2, stateless).

Read keys see only the read tools; full keys see all tools. Press keys are refused.
Every write is logged in activity as `via:"mcp"` under the key's name and is undoable.
"""

from __future__ import annotations

import contextvars
import json
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .core import Core
from .db import Actor, Conflict, Forbidden, Invalid, LoftError, NotFound, jload
from .mcp_from import RANGE_SENTENCE, By, From, Server, To
from .routes_versions import _references_for, _run_checks
from .store.library import Library
from .timewords import BadTime

INSTRUCTIONS = """Texloft is the user's self-hosted library of LaTeX documents across their computers.

- Start with `overview()` or `list_projects()` to see what documents exist, their status and deadlines.
- `get_project(project)` accepts a numeric id or a title (case-insensitive substring match if unique).
- `read_file`, `outline`, `list_assets`, `references`, `checks`, `timeline`, `compare_versions` inspect a project.
- Full keys can also `edit_file` (old_text must match once), `write_file`, `build` (waits for problems),
  `new_project`, `update_project`, `merge_projects`, `split_versions`, `set_main_version`,
  `clean_leftovers`, `restore`, `scan` and `undo`.
- Every write is recorded in the user's activity log and can be undone.
- """ + RANGE_SENTENCE + """
  Lists and searches take `from`, `to` and mostly `by` too.
"""


@dataclass(frozen=True)
class Caller:
    user: dict[str, Any]
    token: dict[str, Any]

    @property
    def uid(self) -> int:
        return self.user["id"]

    @property
    def scope(self) -> str:
        return self.token["scope"] if self.token["kind"] == "key" else "full"

    @property
    def actor(self) -> Actor:
        return Actor(self.token["name"] or self.user.get("name") or self.user["email"], "mcp", self.uid,
                     "agent" if self.token["kind"] == "key" else "me")


_caller: contextvars.ContextVar[Caller | None] = contextvars.ContextVar("texloft_mcp", default=None)


class Tools:
    def __init__(self, app: FastAPI) -> None:
        self.app = app

    @property
    def core(self) -> Core:
        return self.app.state.core

    def _lib(self, c: Caller) -> Library:
        return self.core.lib(c.uid)

    def _full(self, c: Caller) -> Actor:
        if c.scope != "full":
            raise Forbidden("This API key is read-only.")
        return c.actor

    def _find_project(self, lib: Library, ref: int | str, need: str = "view") -> dict[str, Any]:
        if isinstance(ref, int) or (isinstance(ref, str) and ref.strip().isdigit()):
            return lib.project(int(str(ref).strip()), need)
        q = str(ref or "").strip().lower()
        if not q:
            raise Invalid("Specify a project id or title.")
        pids = lib.visible_project_ids()
        if not pids:
            raise NotFound("No such project.")
        rows = self.core.db.q(f"SELECT * FROM projects WHERE id IN ({','.join('?' * len(pids))})", pids)
        exact = [p for p in rows if (p["title"] or "").strip().lower() == q]
        matches = exact or [p for p in rows if q in (p["title"] or "").lower()]
        if not matches:
            raise NotFound(f"No project matching '{ref}'.")
        if len(matches) > 1:
            names = ", ".join(f"{p['id']}: {p['title']}" for p in matches[:5])
            raise Conflict(f"Multiple projects match '{ref}': {names}. Use the numeric id.")
        return lib.project(matches[0]["id"], need)

    def _find_version(self, lib: Library, p: dict[str, Any], version: int | str | None = None,
                      need: str = "view") -> dict[str, Any]:
        if version is None or version == "":
            if not p.get("main_version_id"):
                raise NotFound("This project has no main version.")
            return lib.version(p["main_version_id"], need)
        if isinstance(version, int) or (isinstance(version, str) and version.strip().isdigit()):
            v = lib.version(int(str(version).strip()), need)
            if v["project_id"] != p["id"]:
                raise NotFound("That version isn't in this project.")
            return v
        q = str(version).strip().lower()
        rows = self.core.db.q("SELECT * FROM versions WHERE project_id=? AND copy_of IS NULL", (p["id"],))
        for r in rows:
            if (r["label"] or "").lower() == q or (r["root"] or "").lower() == q:
                return lib.version(r["id"], need)
        raise NotFound(f"No version '{version}' in that project.")

    def _find_computer(self, lib: Library, ref: int | str | None, *, lent_ok: bool = False) -> dict[str, Any]:
        comps = lib.computers() if lent_ok else [c for c in lib.computers() if c["user_id"] == lib.uid]
        if not comps:
            raise NotFound("No computers available.")
        if ref is None or ref == "":
            online = [c for c in comps if self.core.hub.online(c["id"])]
            return online[0] if online else comps[0]
        if isinstance(ref, int) or (isinstance(ref, str) and ref.strip().isdigit()):
            return lib.computer(int(str(ref).strip()), lent_ok=lent_ok)
        q = str(ref).strip().lower()
        for c in comps:
            if c["name"].lower() == q:
                return c
        raise NotFound(f"No computer named '{ref}'.")

    # ------------------------------------------------------------------ read tools

    async def overview(self, c: Caller) -> dict[str, Any]:
        lib = self._lib(c)
        pids = lib.visible_project_ids()
        rows = self.core.db.q(f"SELECT * FROM projects WHERE id IN ({','.join('?' * len(pids))})", pids) if pids else []
        projs = [p for p in lib.projects_out(rows) if not p["hidden"] and not p["part_of"] and p["kind"] != "template"]
        own_comps = [x for x in lib.computers() if x["user_id"] == c.uid]
        lo = self.core.cleaning.list(lib)
        return {
            "counts": {
                "projects": len(projs),
                "versions": sum(p["versions_count"] for p in projs),
                "computers": len(own_comps),
                "computers_online": sum(1 for x in own_comps if self.core.hub.online(x["id"])),
                "leftovers": lo["totals"]["files"],
                "leftover_bytes": lo["totals"]["bytes"],
                "suggestions": len(lib.suggestions_out()),
            },
            "recent": sorted(projs, key=lambda p: (p["updated_at"] or "", p["id"]), reverse=True)[:8],
            "deadlines": sorted([p for p in projs if p["deadline"]], key=lambda p: p["deadline"])[:8],
        }

    async def list_projects(self, c: Caller, q: str = "", kind: str = "", status: str = "", shelf: str = "",
                            start: str = "", end: str = "", by: str = "") -> dict[str, Any]:
        lib = self._lib(c)
        pids = lib.projects_within(lib.visible_project_ids(), start, end, by)
        rows = self.core.db.q(f"SELECT * FROM projects WHERE id IN ({','.join('?' * len(pids))})", pids) if pids else []
        items = [p for p in lib.projects_out(rows) if not p["hidden"] and (not p["part_of"] or kind == "figure")]
        ql = q.strip().lower()
        if ql:
            items = [p for p in items if ql in (p["title"] or "").lower() or ql in (p["path"] or "").lower()
                     or any(ql in t.lower() for t in p["tags"])]
        if kind:
            items = [p for p in items if p["kind"] == kind]
        if status:
            items = [p for p in items if p["status"] == status]
        if shelf:
            shelves = self.core.projects.shelves(lib)
            sid = int(shelf) if shelf.isdigit() else next((s["id"] for s in shelves if s["name"].lower() == shelf.lower()), None)
            if sid is None:
                return {"projects": []}
            items = [p for p in items if sid in p["shelf_ids"]]
        items.sort(key=lambda p: (p["updated_at"] or "", p["id"]), reverse=True)
        return {"projects": items}

    async def get_project(self, c: Caller, project: int | str) -> dict[str, Any]:
        lib = self._lib(c)
        p = self._find_project(lib, project)
        vrows = lib.stack(p)
        main = next((v for v in vrows if v["id"] == p["main_version_id"]), vrows[0] if vrows else None)
        files_summary = lib.files_out(main)["totals"] if main else None
        lb = lib.last_builds([main["id"]]).get(main["id"]) if main else None
        return {
            "project": lib.project_out(p),
            "versions": lib.versions_out(vrows),
            "files_summary": files_summary,
            "last_build": lib.build_out(lb, problems=True) if lb else None,
        }

    async def read_file(self, c: Caller, project: int | str, path: str | None = None,
                        version: int | str | None = None) -> dict[str, Any]:
        lib = self._lib(c)
        p = self._find_project(lib, project)
        v = self._find_version(lib, p, version)
        return await self.core.edits.read(v, path or v["root"])

    async def outline(self, c: Caller, project: int | str, version: int | str | None = None) -> dict[str, Any]:
        lib = self._lib(c)
        p = self._find_project(lib, project)
        v = self._find_version(lib, p, version)
        vd = lib.version_out(v, detail=True)
        return {"version_id": v["id"], "title": vd["title"], "outline": vd["outline"],
                "abstract": vd["abstract"], "todos": vd["todos"]}

    async def search(self, c: Caller, q: str, project: int | str | None = None, start: str = "", end: str = "",
                     by: str = "") -> dict[str, Any]:
        lib = self._lib(c)
        pid = self._find_project(lib, project)["id"] if project not in (None, "") else None
        return self.core.search.run(lib, q, project_id=pid, start=start, end=end, by=by)

    async def list_assets(self, c: Caller, project: int | str, state: str | None = None) -> dict[str, Any]:
        lib = self._lib(c)
        p = self._find_project(lib, project)
        v = self._find_version(lib, p)
        return lib.files_out(v, state or None)

    async def references(self, c: Caller, project: int | str) -> dict[str, Any]:
        lib = self._lib(c)
        p = self._find_project(lib, project)
        v = self._find_version(lib, p)
        return _references_for(self.core, lib, v)

    async def timeline(self, c: Caller, project: int | str, start: str = "", end: str = "") -> dict[str, Any]:
        lib = self._lib(c)
        p = self._find_project(lib, project)
        return {"moments": await self.core.history.timeline(lib, p["id"], 100, start, end)}

    async def changes(self, c: Caller, start: str = "", end: str = "", kinds: list[str] | None = None, actor: str = "",
                      limit: int = 50, cursor: str = "") -> dict[str, Any]:
        return self.core.changes.list(self._lib(c), start, end, kinds, actor, limit, cursor or None)

    async def compare_versions(self, c: Caller, project: int | str, a: str, b: str) -> dict[str, Any]:
        lib = self._lib(c)
        p = self._find_project(lib, project)
        return await self.core.history.compare(lib, p["id"], a, b, None)

    async def get_build(self, c: Caller, build_id: int) -> dict[str, Any]:
        lib = self._lib(c)
        return {"build": lib.build_out(lib.build(build_id), problems=True)}

    async def checks(self, c: Caller, project: int | str) -> dict[str, Any]:
        lib = self._lib(c)
        p = self._find_project(lib, project)
        v = self._find_version(lib, p)
        return await _run_checks(self.core, lib, v)

    async def leftovers(self, c: Caller, project: int | str | None = None, start: str = "", end: str = "") -> dict[str, Any]:
        lib = self._lib(c)
        pid = self._find_project(lib, project, "own")["id"] if project not in (None, "") else None
        return self.core.cleaning.list(lib, project_id=pid, start=start, end=end)

    async def list_computers(self, c: Caller, start: str = "", end: str = "", by: str = "") -> dict[str, Any]:
        lib = self._lib(c)
        return {"computers": [lib.computer_out(x) for x in lib.computers(start, end, by)]}

    # ------------------------------------------------------------------ write tools

    async def edit_file(self, c: Caller, project: int | str, path: str, old_text: str, new_text: str,
                        version: int | str | None = None) -> dict[str, Any]:
        actor = self._full(c)
        lib = self._lib(c)
        p = self._find_project(lib, project, "edit")
        v = self._find_version(lib, p, version, "edit")
        cur = await self.core.edits.read(v, path)
        if not cur["live"]:
            raise Conflict("The computer is off, so this file can't be edited right now.")
        count = cur["text"].count(old_text)
        if count == 0:
            raise Conflict("old_text was not found in the file.")
        if count > 1:
            raise Conflict(f"old_text matched {count} places; include more surrounding text so it matches once.")
        updated = cur["text"].replace(old_text, new_text, 1)
        return await self.core.edits.write(v, cur["path"], updated, cur["sha"], actor, message="MCP edit")

    async def write_file(self, c: Caller, project: int | str, path: str, text: str,
                         base_sha: str | None = None, version: int | str | None = None) -> dict[str, Any]:
        actor = self._full(c)
        lib = self._lib(c)
        p = self._find_project(lib, project, "edit")
        v = self._find_version(lib, p, version, "edit")
        _, existing = self.core.edits.entry(v, path, create=True)
        create = existing is None
        if not create and base_sha is None:
            base_sha = (await self.core.edits.read(v, path))["sha"]
        return await self.core.edits.write(v, path, text, None if create else base_sha, actor,
                                           create=create, message="MCP write")

    async def build(self, c: Caller, project: int | str, version: int | str | None = None,
                    wait_s: float = 90) -> dict[str, Any]:
        actor = self._full(c)
        lib = self._lib(c)
        p = self._find_project(lib, project, "edit")
        v = self._find_version(lib, p, version, "edit")
        b = self.core.builds.request(v, actor, trigger="agent")
        done = await self.core.builds.wait(b["id"], timeout=max(1.0, min(300.0, float(wait_s))))
        return {"build": lib.build_out(done, problems=True)}

    async def new_project(self, c: Caller, title: str, template: str = "article",
                          computer: int | str | None = None) -> dict[str, Any]:
        actor = self._full(c)
        lib = self._lib(c)
        comp = self._find_computer(lib, computer, lent_ok=True)
        author = c.user.get("name") or c.user["email"].split("@")[0]
        files = self.core.exports.template_files(lib, template, title, author)
        p = await self.core.exports.make(lib, comp, title, None, files, actor, "project.create")
        return {"project": lib.project_out(p)}

    async def update_project(self, c: Caller, project: int | str, fields: dict[str, Any]) -> dict[str, Any]:
        actor = self._full(c)
        lib = self._lib(c)
        p = self._find_project(lib, project, "edit")
        updated = self.core.projects.update(lib, p["id"], fields, actor)
        return {"project": lib.project_out(updated)}

    async def merge_projects(self, c: Caller, projects: list[int | str], into: int | str) -> dict[str, Any]:
        actor = self._full(c)
        lib = self._lib(c)
        pids = [self._find_project(lib, ref, "own")["id"] for ref in projects]
        into_id = self._find_project(lib, into, "own")["id"]
        merged = self.core.projects.merge(lib, pids, into_id, actor)
        return {"project": lib.project_out(merged)}

    async def split_versions(self, c: Caller, project: int | str, versions: list[int | str],
                             title: str | None = None) -> dict[str, Any]:
        actor = self._full(c)
        lib = self._lib(c)
        p = self._find_project(lib, project, "own")
        vids = [self._find_version(lib, p, v, "own")["id"] for v in versions]
        new_p = self.core.projects.split(lib, p["id"], vids, title, actor)
        return {"project": lib.project_out(new_p)}

    async def set_main_version(self, c: Caller, project: int | str, version: int | str | None) -> dict[str, Any]:
        actor = self._full(c)
        lib = self._lib(c)
        p = self._find_project(lib, project, "own")
        vid = self._find_version(lib, p, version, "own")["id"] if version not in (None, "") else None
        out = self.core.projects.pin(lib, p["id"], vid, actor)
        return {"project": lib.project_out(out)}

    async def clean_leftovers(self, c: Caller, project: int | str | None = None,
                              computer: int | str | None = None) -> dict[str, Any]:
        actor = self._full(c)
        lib = self._lib(c)
        body: dict[str, Any] = {"confirm": True}
        if project not in (None, ""):
            body["project_id"] = self._find_project(lib, project, "own")["id"]
        elif computer not in (None, ""):
            body["computer_id"] = self._find_computer(lib, computer)["id"]
        else:
            comps = [x for x in lib.computers() if x["user_id"] == c.uid]
            if len(comps) == 1:
                body["computer_id"] = comps[0]["id"]
            else:
                raise Invalid("Specify project or computer to clean.")
        return await self.core.cleaning.clean(lib, body, actor, reason="agent")

    async def restore(self, c: Caller, project: int | str, key: str, path: str | None = None) -> dict[str, Any]:
        actor = self._full(c)
        lib = self._lib(c)
        p = self._find_project(lib, project, "edit")
        return await self.core.history.restore(lib, p["id"], key, path, actor)

    async def scan(self, c: Caller, computer: int | str | None = None) -> dict[str, Any]:
        self._full(c)
        lib = self._lib(c)
        ids = [self._find_computer(lib, computer)["id"]] if computer not in (None, "") else None
        return self.core.request_scan(lib, ids)

    async def undo(self, c: Caller, activity_id: int) -> dict[str, Any]:
        actor = self._full(c)
        return await self.core.activity.undo(self._lib(c), activity_id, actor)


class McpAuth:
    def __init__(self, fastapi_app: FastAPI, scoped: dict[str, ASGIApp]) -> None:
        self.fastapi_app, self.scoped = fastapi_app, scoped

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        headers = {k.decode("latin1").lower(): v.decode("latin1") for k, v in scope.get("headers", [])}
        h = headers.get("authorization", "")
        got = self.fastapi_app.state.auth.check(h[7:].strip()) if h.lower().startswith("bearer ") else None
        if not got:
            await JSONResponse({"detail": "Send a txk_ API key as a bearer token."}, status_code=401)(scope, receive, send)
            return
        tok = got[1]
        if tok["scope"] == "press":
            await JSONResponse({"detail": "A press key can't use MCP."}, status_code=403)(scope, receive, send)
            return
        caller = Caller(got[0], tok)
        target = self.scoped.get(caller.scope, self.scoped["read"])
        reset = _caller.set(caller)
        try:
            await target(dict(scope, path="/", raw_path=b"/", root_path=""), receive, send)
        finally:
            _caller.reset(reset)


def _build(tools: Tools, scope_name: str) -> Server:
    mcp = Server(name="Texloft", instructions=INSTRUCTIONS, stateless_http=True, streamable_http_path="/",
                  transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))

    def caller() -> Caller:
        c = _caller.get()
        if c is None:
            raise ToolError("Not signed in.")
        return c

    async def call(fn, *a, **kw) -> str:  # type: ignore[no-untyped-def]
        try:
            res = await fn(caller(), *a, **kw)
            return json.dumps(res, ensure_ascii=False, default=str)
        except LoftError as e:
            raise ToolError(e.detail) from e
        except BadTime as e:
            raise ToolError(str(e)) from e

    # Read tools
    @mcp.tool(description="Library summary: counts, recent projects, upcoming deadlines.")
    async def overview() -> str:
        return await call(tools.overview)

    @mcp.tool(description="Everything that was made, changed or deleted in the library, newest first: documents, files, builds, "
                          "versions found or changed on a computer, shelves. from/to as in `yesterday` or `last 7 days`; kinds such "
                          "as `build.failed`, `file` or `project.created`; actor me, agent, app or a name; pass next_cursor back as cursor.")
    async def changes(from_: From = "", to: To = "", kinds: list[str] | None = None, actor: str = "", limit: int = 50,
                      cursor: str = "") -> str:
        return await call(tools.changes, from_, to, kinds, actor, limit, cursor)

    @mcp.tool(description="List projects filtered by query q, kind, status, or shelf name/id, and by time "
                          "(by=updated: the newest change of a source file).")
    async def list_projects(q: str = "", kind: str = "", status: str = "", shelf: str = "", from_: From = "", to: To = "",
                            by: By = "") -> str:
        return await call(tools.list_projects, q, kind, status, shelf, from_, to, by)

    @mcp.tool(description="Project detail by id or title: versions, files summary and last build.")
    async def get_project(project: str) -> str:
        return await call(tools.get_project, project)

    @mcp.tool(description="Read a text file in a project (defaults to main version and its root .tex).")
    async def read_file(project: str, path: str = "", version: str = "") -> str:
        return await call(tools.read_file, project, path or None, version or None)

    @mcp.tool(description="Section outline, abstract and TODOs of a project version.")
    async def outline(project: str, version: str = "") -> str:
        return await call(tools.outline, project, version or None)

    @mcp.tool(description="Full-text search across LaTeX and BibTeX sources, optionally limited to one project "
                          "or to projects made or changed in a time range.")
    async def search(q: str, project: str = "", from_: From = "", to: To = "", by: By = "") -> str:
        return await call(tools.search, q, project or None, from_, to, by)

    @mcp.tool(description="List files and icons of a project's main version (optional state: used|missing|unresolved|unused).")
    async def list_assets(project: str, state: str = "") -> str:
        return await call(tools.list_assets, project, state or None)

    @mcp.tool(description="Bibliography entries, missing citations, preprints and duplicates for a project.")
    async def references(project: str) -> str:
        return await call(tools.references, project)

    @mcp.tool(description="Timeline of versions, saved states and git commits for a project. "
                          "`changes` tells the same across all projects, with a time range.")
    async def timeline(project: str, from_: From = "", to: To = "") -> str:
        return await call(tools.timeline, project, from_, to)

    @mcp.tool(description="Compare two timeline points (keys like v12, s98 or g12:abc) of a project.")
    async def compare_versions(project: str, a: str, b: str) -> str:
        return await call(tools.compare_versions, project, a, b)

    @mcp.tool(description="Get a build and its parsed LaTeX problems.")
    async def get_build(build_id: int) -> str:
        return await call(tools.get_build, build_id)

    @mcp.tool(description="Run pre-flight checks ('Ready to send?') on a project.")
    async def checks(project: str) -> str:
        return await call(tools.checks, project)

    @mcp.tool(description="List LaTeX leftover files (optionally for one project, or by when they were written).")
    async def leftovers(project: str = "", from_: From = "", to: To = "") -> str:
        return await call(tools.leftovers, project or None, from_, to)

    @mcp.tool(description="List your computers and lent computers with online status and TeX capabilities.")
    async def list_computers(from_: From = "", to: To = "", by: By = "") -> str:
        return await call(tools.list_computers, from_, to, by)

    if scope_name == "full":
        @mcp.tool(description="Replace a unique occurrence of old_text with new_text in a file (undoable).")
        async def edit_file(project: str, path: str, old_text: str, new_text: str, version: str = "") -> str:
            return await call(tools.edit_file, project, path, old_text, new_text, version or None)

        @mcp.tool(description="Write full text to a file (creates if new, undoable).")
        async def write_file(project: str, path: str, text: str, base_sha: str = "", version: str = "") -> str:
            return await call(tools.write_file, project, path, text, base_sha or None, version or None)

        @mcp.tool(description="Compile a project version and wait up to wait_s seconds for its status and problems.")
        async def build(project: str, version: str = "", wait_s: float = 90) -> str:
            return await call(tools.build, project, version or None, wait_s)

        @mcp.tool(description="Create a new project from a template on a computer.")
        async def new_project(title: str, template: str = "article", computer: str = "") -> str:
            return await call(tools.new_project, title, template, computer or None)

        @mcp.tool(description="Update project metadata (title, kind, status, deadline, venue, page_limit, blind, engine, note, tags, starred, hidden).")
        async def update_project(
            project: str,
            title: str | None = None,
            kind: str | None = None,
            status: str | None = None,
            deadline: str | None = None,
            venue: str | None = None,
            page_limit: int | None = None,
            blind: bool | None = None,
            engine: str | None = None,
            note: str | None = None,
            tags: list[str] | None = None,
            starred: bool | None = None,
            hidden: bool | None = None,
        ) -> str:
            raw = {"title": title, "kind": kind, "status": status, "deadline": deadline, "venue": venue,
                   "page_limit": page_limit, "blind": blind, "engine": engine, "note": note, "tags": tags,
                   "starred": starred, "hidden": hidden}
            fields = {k: v for k, v in raw.items() if v is not None}
            return await call(tools.update_project, project, fields)

        @mcp.tool(description="Merge two or more projects into one (undoable).")
        async def merge_projects(projects: list[str], into: str) -> str:
            return await call(tools.merge_projects, projects, into)

        @mcp.tool(description="Split versions out of a project into a new project (undoable).")
        async def split_versions(project: str, versions: list[str], title: str = "") -> str:
            return await call(tools.split_versions, project, versions, title or None)

        @mcp.tool(description="Pin a project's main version (pass empty string to make automatic again).")
        async def set_main_version(project: str, version: str = "") -> str:
            return await call(tools.set_main_version, project, version or None)

        @mcp.tool(description="Move leftover files to the press's trash for a project or computer (undoable).")
        async def clean_leftovers(project: str = "", computer: str = "") -> str:
            return await call(tools.clean_leftovers, project or None, computer or None)

        @mcp.tool(description="Restore a file from a timeline point key (v12, s98, g12:abc) into the main version.")
        async def restore(project: str, key: str, path: str = "") -> str:
            return await call(tools.restore, project, key, path or None)

        @mcp.tool(description="Ask a computer (or all your computers) to scan now.")
        async def scan(computer: str = "") -> str:
            return await call(tools.scan, computer or None)

        @mcp.tool(description="Undo a previous change by its activity id.")
        async def undo(activity_id: int) -> str:
            return await call(tools.undo, activity_id)

    return mcp


def create_mcp(app: FastAPI) -> tuple[dict[str, Server], ASGIApp]:
    tools = Tools(app)
    servers = {s: _build(tools, s) for s in ("full", "read")}
    return servers, McpAuth(app, {s: m.streamable_http_app() for s, m in servers.items()})
