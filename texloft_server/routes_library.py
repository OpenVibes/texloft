"""Library routes: projects, versions grouping actions, suggestions, shelves, shares, home, search, templates and imports."""

from __future__ import annotations

from collections import Counter
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from pydantic import BaseModel

from .core import Core
from .db import Invalid, NotFound, jload
from .deps import Ctx, From, current, need_full
from .store.library import scan_out

router = APIRouter(prefix="/api/v1")

MAX_IMPORT = 200 << 20


def _core(r: Request) -> Core:
    return r.app.state.core


class ProjectCreateIn(BaseModel):
    title: str
    computer_id: int
    folder: str | None = None
    template_id: str = "article"


class MainIn(BaseModel):
    version_id: int | None = None


class MergeIn(BaseModel):
    project_ids: list[int]
    into: int


class SplitIn(BaseModel):
    version_ids: list[int]
    title: str | None = None


class ShareIn(BaseModel):
    email: str
    role: str = "viewer"


class ShelfIn(BaseModel):
    name: str | None = None
    color: str | None = None


class ShelfProjectsIn(BaseModel):
    add: list[int] | None = None
    remove: list[int] | None = None


# ------------------------------------------------------------------ templates & new projects

@router.get("/templates")
def list_templates(request: Request, ctx: Ctx = Depends(current)) -> dict[str, Any]:
    core = _core(request)
    return {"templates": core.exports.templates(core.lib(ctx.uid))}


@router.post("/projects")
async def create_project(body: ProjectCreateIn, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    lib = core.lib(ctx.uid)
    c = lib.computer(body.computer_id, lent_ok=True)
    author = ctx.user.get("name") or ctx.user["email"].split("@")[0]
    files = core.exports.template_files(lib, body.template_id, body.title, author)
    p = await core.exports.make(lib, c, body.title, body.folder, files, ctx.actor, "project.create")
    return {"project": lib.project_out(p)}


@router.post("/projects/import")
async def import_project(
    request: Request,
    file: UploadFile = File(...),
    computer_id: int = Form(...),
    title: str | None = Form(None),
    folder: str | None = Form(None),
    ctx: Ctx = Depends(need_full),
) -> dict[str, Any]:
    core = _core(request)
    lib = core.lib(ctx.uid)
    c = lib.computer(computer_id, lent_ok=True)
    data = await file.read(MAX_IMPORT + 1)
    if len(data) > MAX_IMPORT:
        raise Invalid("Imports are up to 200 MB.")
    p = await core.exports.import_upload(lib, c, file.filename or "upload.zip", data, title, folder, ctx.actor)
    return {"project": lib.project_out(p)}


@router.post("/projects/merge")
def merge_projects(body: MergeIn, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    lib = core.lib(ctx.uid)
    p = core.projects.merge(lib, body.project_ids, body.into, ctx.actor)
    return {"project": lib.project_out(p)}


# ------------------------------------------------------------------ projects

def _parse_bool(v: str | None) -> bool | None:
    if v is None or v == "":
        return None
    low = v.strip().lower()
    if low in ("1", "true", "yes", "on"):
        return True
    if low in ("0", "false", "no", "off"):
        return False
    return None


@router.get("/projects")
def list_projects(
    request: Request,
    q: str = Query(""),
    kind: str = Query(""),
    status: str = Query(""),
    shelf: int | None = Query(None),
    computer: int | None = Query(None),
    tag: str = Query(""),
    pdf: str = Query(""),
    starred: str | None = Query(None),
    hidden: str | None = Query(None),
    shared: str | None = Query(None),
    parts: str | None = Query(None),
    sort: str = Query("updated"),
    limit: int = Query(60, ge=1, le=200),
    cursor: str | None = Query(None),
    start: From = None,
    to: str | None = None,
    by: str = "",
    ctx: Ctx = Depends(current),
) -> dict[str, Any]:
    core = _core(request)
    lib = core.lib(ctx.uid)
    pids = lib.projects_within(lib.visible_project_ids(), start, to, by)
    if not pids:
        return {"projects": [], "next_cursor": None, "total": 0,
                "facets": {"kinds": {}, "statuses": {}, "tags": {}, "pdf": {}, "shared": 0, "hidden": 0}}
    rows = core.db.q(f"SELECT * FROM projects WHERE id IN ({','.join('?' * len(pids))})", pids)
    items = lib.projects_out(rows)

    hidden_b = _parse_bool(hidden)
    starred_b = _parse_bool(starred)
    shared_b = _parse_bool(shared)

    # Facets over non-hidden projects (plus hidden and shared totals)
    with_parts = _parse_bool(parts) is True or kind == "figure"
    visible = [p for p in items if not p["hidden"] and (with_parts or not p["part_of"])]
    kinds = Counter(p["kind"] for p in visible)
    statuses = Counter(p["status"] for p in visible if p["status"] != "none")
    tags = Counter(t for p in visible for t in p["tags"])
    pdfs = Counter(p["pdf"] for p in visible)
    facets = {"kinds": dict(kinds), "statuses": dict(statuses), "tags": dict(tags), "pdf": dict(pdfs),
              "shared": sum(1 for p in visible if p["role"] != "owner"),
              "hidden": sum(1 for p in items if p["hidden"])}

    # Filter
    ql = q.strip().lower()
    if hidden_b is True:
        items = [p for p in items if p["hidden"]]
    elif hidden_b is False or hidden_b is None:
        items = [p for p in items if not p["hidden"]]
    if ql:
        items = [p for p in items if ql in (p["title"] or "").lower() or ql in (p["path"] or "").lower()
                 or ql in (p["venue"] or "").lower() or any(ql in a.lower() for a in p["authors"])
                 or any(ql in t.lower() for t in p["tags"])]
    if kind:
        items = [p for p in items if p["kind"] == kind]
    elif not ql and shelf is None and hidden_b is not True:
        items = [p for p in items if p["kind"] != "template"]
    if not with_parts:
        items = [p for p in items if not p["part_of"]]
    if status:
        items = [p for p in items if p["status"] == status]
    if shelf is not None:
        lib.own("shelves", shelf, "shelf")
        items = [p for p in items if shelf in p["shelf_ids"]]
    if computer is not None:
        items = [p for p in items if any(c["id"] == computer for c in p["computers"])]
    if tag:
        items = [p for p in items if tag in p["tags"]]
    if pdf:
        items = [p for p in items if p["pdf"] == pdf]
    if starred_b is not None:
        items = [p for p in items if p["starred"] == starred_b]
    if shared_b is True:
        items = [p for p in items if p["role"] != "owner"]
    elif shared_b is False:
        items = [p for p in items if p["role"] == "owner"]

    # Sort
    if sort == "title":
        items.sort(key=lambda p: ((p["title"] or "").lower(), p["id"]))
    elif sort == "deadline":
        items.sort(key=lambda p: (p["deadline"] is None, p["deadline"] or "9999-99-99", -(p["id"])))
    elif sort == "size":
        sizes = {}
        for v in core.db.q("SELECT id, files FROM versions WHERE id IN ("
                           + ",".join("?" * max(1, len(items))) + ")",
                           [p["main_version_id"] or 0 for p in items] or [0]):
            sizes[v["id"]] = sum(f.get("size") or 0 for f in jload(v["files"], []) if f.get("state") != "missing")
        items.sort(key=lambda p: (sizes.get(p["main_version_id"] or 0, 0), p["id"]), reverse=True)
    elif sort == "created":
        items.sort(key=lambda p: (p["created_at"] or "", p["id"]), reverse=True)
    else:
        items.sort(key=lambda p: (p["updated_at"] or "", p["id"]), reverse=True)

    total = len(items)
    offset = int(cursor) if (cursor and cursor.isdigit()) else 0
    page = items[offset:offset + limit]
    next_cursor = str(offset + limit) if offset + limit < total else None
    return {"projects": page, "next_cursor": next_cursor, "total": total, "facets": facets}


@router.get("/projects/{pid}")
def get_project(pid: int, request: Request, ctx: Ctx = Depends(current)) -> dict[str, Any]:
    core = _core(request)
    lib = core.lib(ctx.uid)
    p = lib.project(pid)
    vrows = lib.stack(p)
    proj_out = lib.project_out(p)
    all_shelves = core.projects.shelves(lib)
    my_shelves = [s for s in all_shelves if s["id"] in proj_out["shelf_ids"]]
    return {
        "project": proj_out,
        "versions": lib.versions_out(vrows),
        "suggestions": lib.suggestions_out(p["id"]) if p["role"] == "owner" else [],
        "shelves": my_shelves,
        "shares": core.projects.shares(p) if p["role"] == "owner" else [],
    }


@router.patch("/projects/{pid}")
async def patch_project(pid: int, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    body = await request.json()
    if not isinstance(body, dict):
        raise Invalid("Expected a JSON object.")
    core = _core(request)
    lib = core.lib(ctx.uid)
    p = core.projects.update(lib, pid, body, ctx.actor)
    return {"project": lib.project_out(p)}


@router.post("/projects/{pid}/main")
def pin_main(pid: int, body: MainIn, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    lib = core.lib(ctx.uid)
    p = core.projects.pin(lib, pid, body.version_id, ctx.actor)
    return {"project": lib.project_out(p)}


@router.post("/projects/{pid}/split")
def split_project(pid: int, body: SplitIn, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    lib = core.lib(ctx.uid)
    p = core.projects.split(lib, pid, body.version_ids, body.title, ctx.actor)
    return {"project": lib.project_out(p)}


# ------------------------------------------------------------------ suggestions

@router.get("/suggestions")
def list_suggestions(request: Request, start: From = None, to: str | None = None,
                     ctx: Ctx = Depends(current)) -> dict[str, Any]:
    return {"suggestions": _core(request).lib(ctx.uid).suggestions_out(start=start, end=to)}


@router.post("/suggestions/{sid}/accept")
def accept_suggestion(sid: int, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    lib = core.lib(ctx.uid)
    p = core.projects.accept(lib, sid, ctx.actor)
    return {"project": lib.project_out(p)}


@router.post("/suggestions/{sid}/dismiss")
def dismiss_suggestion(sid: int, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    return core.projects.dismiss(core.lib(ctx.uid), sid, ctx.actor)


# ------------------------------------------------------------------ shares

@router.post("/projects/{pid}/shares")
def add_share(pid: int, body: ShareIn, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    return {"shares": core.projects.share(core.lib(ctx.uid), pid, body.email, body.role, ctx.actor)}


@router.delete("/projects/{pid}/shares/{uid}")
def remove_share(pid: int, uid: int, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    core.projects.unshare(core.lib(ctx.uid), pid, uid, ctx.actor)
    return {"ok": True}


# ------------------------------------------------------------------ shelves

@router.get("/shelves")
def list_shelves(request: Request, start: From = None, to: str | None = None, by: str = "",
                 ctx: Ctx = Depends(current)) -> dict[str, Any]:
    core = _core(request)
    return {"shelves": core.projects.shelves(core.lib(ctx.uid), start, to, by)}


@router.post("/shelves")
def create_shelf(body: ShelfIn, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    return {"shelf": core.projects.add_shelf(core.lib(ctx.uid), body.model_dump(exclude_unset=True), ctx.actor)}


@router.patch("/shelves/{sid}")
def edit_shelf(sid: int, body: ShelfIn, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    return {"shelf": core.projects.edit_shelf(core.lib(ctx.uid), sid, body.model_dump(exclude_unset=True), ctx.actor)}


@router.delete("/shelves/{sid}")
def delete_shelf(sid: int, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    core.projects.delete_shelf(core.lib(ctx.uid), sid, ctx.actor)
    return {"ok": True}


@router.post("/shelves/{sid}/projects")
def shelf_projects(sid: int, body: ShelfProjectsIn, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    core = _core(request)
    return {"shelf": core.projects.shelf_projects(core.lib(ctx.uid), sid, body.add or [], body.remove or [], ctx.actor)}


# ------------------------------------------------------------------ home & search

def _short(title: str, limit: int = 44) -> str:
    """A long paper title cut at a word, for one-line notices."""
    return title if len(title) <= limit else title[:limit].rsplit(" ", 1)[0].rstrip(" :,-–") + "…"


@router.get("/home")
def home(request: Request, ctx: Ctx = Depends(current)) -> dict[str, Any]:
    core = _core(request)
    lib = core.lib(ctx.uid)
    pids = lib.visible_project_ids()
    prows = core.db.q(f"SELECT * FROM projects WHERE id IN ({','.join('?' * len(pids))})", pids) if pids else []
    everything = [p for p in lib.projects_out(prows) if not p["hidden"] and not p["part_of"]]
    projects = [p for p in everything if p["kind"] != "template"]
    own_comps = [c for c in lib.computers() if c["user_id"] == ctx.uid]
    online_comps = [c for c in own_comps if core.hub.online(c["id"])]
    lo = core.cleaning.list(lib)
    sugg = lib.suggestions_out()

    versions_n = sum(p["versions_count"] for p in projects)
    copies_n = sum(p["copies_count"] for p in projects)
    missing_n = sum(p["missing"] for p in projects)
    stale_n = sum(1 for p in projects if p["pdf"] == "stale")

    recent = sorted(projects, key=lambda p: (p["updated_at"] or "", p["id"]), reverse=True)[:8]
    deadlines = sorted([p for p in projects if p["deadline"] and p["status"] not in ("published", "archived", "rejected")],
                       key=lambda p: p["deadline"])[:8]

    attention: list[dict[str, Any]] = []
    for p in projects:
        if p["pdf"] == "failed":
            attention.append({"kind": "failed", "text": f"{_short(p['title'])} failed to compile",
                              "project_id": p["id"], "computer_id": None, "count": max(1, p["errors"])})
    for p in projects:
        if p["missing"] and p["kind"] != "template":
            attention.append({"kind": "missing", "text": f"{_short(p['title'])} has {p['missing']} missing file{'s' if p['missing'] != 1 else ''}",
                              "project_id": p["id"], "computer_id": None, "count": p["missing"]})
    if sugg:
        attention.append({"kind": "suggestion", "text": f"{len(sugg)} grouping suggestion{'s' if len(sugg) != 1 else ''} to review",
                          "project_id": None, "computer_id": None, "count": len(sugg)})
    if stale_n:
        attention.append({"kind": "stale", "text": f"{stale_n} PDF{'s' if stale_n != 1 else ''} older than sources",
                          "project_id": None, "computer_id": None, "count": stale_n})
    if lo["totals"]["files"]:
        attention.append({"kind": "leftovers", "text": f"{lo['totals']['files']} leftover files can be cleaned",
                          "project_id": None, "computer_id": None, "count": lo["totals"]["files"]})
    for c in own_comps:
        if c["enabled"] and not core.hub.online(c["id"]):
            attention.append({"kind": "offline", "text": f"{c['name']} is offline",
                              "project_id": None, "computer_id": c["id"], "count": 1})

    brows = core.db.q("SELECT * FROM builds WHERE user_id=? AND status IN ('queued','running') ORDER BY id", (ctx.uid,))
    last_scan = None
    if own_comps:
        cids = [c["id"] for c in own_comps]
        s = core.db.one(f"SELECT * FROM scans WHERE computer_id IN ({','.join('?' * len(cids))}) ORDER BY id DESC LIMIT 1", cids)
        if s:
            last_scan = scan_out(s)

    return {
        "counts": {
            "projects": len(projects),
            "versions": versions_n,
            "copies": copies_n,
            "computers_online": len(online_comps),
            "computers": len(own_comps),
            "missing": missing_n,
            "stale_pdfs": stale_n,
            "leftovers": lo["totals"]["files"],
            "leftover_bytes": lo["totals"]["bytes"],
            "suggestions": len(sugg),
        },
        "recent": recent,
        "deadlines": deadlines,
        "attention": attention[:20],
        "building": [lib.build_out(b) for b in brows],
        "last_scan": last_scan,
    }


@router.get("/search")
def search(
    request: Request,
    q: str = Query(""),
    project_id: int | None = Query(None),
    kind: str | None = Query(None),
    limit: int = Query(40, ge=1, le=200),
    start: From = None,
    to: str | None = None,
    by: str = "",
    ctx: Ctx = Depends(current),
) -> dict[str, Any]:
    core = _core(request)
    return core.search.run(core.lib(ctx.uid), q, project_id, kind, limit, start, to, by)
