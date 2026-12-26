"""Account isolation walk: walk EVERY route in the app with a second member's token and an admin's token
against the first account's resource ids, and assert nothing leaks. Fails if a new route isn't covered."""

from __future__ import annotations

import re
from typing import Any

from starlette.routing import Mount, Route

from conftest import SAMPLE_PDF, make_png

PARAM_RE = re.compile(r"\{[^}]+\}")


def _collect_routes(app) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []

    def walk(routes) -> None:
        for r in routes:
            if hasattr(r, "original_router"):
                walk(r.original_router.routes)
            elif isinstance(r, Mount):
                continue
            elif isinstance(r, Route) or hasattr(r, "methods"):
                path = getattr(r, "path", "")
                if not path.startswith("/api/v1/"):
                    continue
                for m in sorted(getattr(r, "methods", set())):
                    if m in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                        out.append((m, path))

    walk(app.routes)
    return out


# Routes intentionally not scoped to another user's private id:
PUBLIC_OR_AUTH = {
    ("GET", "/api/v1/health"),
    ("GET", "/api/v1/auth/state"),
    ("GET", "/api/v1/auth/invite/{token}"),
    ("POST", "/api/v1/auth/register"),
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/reset"),
    ("POST", "/api/v1/auth/logout"),
    ("POST", "/api/v1/auth/logout-all"),
    ("GET", "/api/v1/auth/me"),
    ("PATCH", "/api/v1/auth/me"),
    ("POST", "/api/v1/auth/password"),
    ("GET", "/api/v1/auth/sessions"),
    ("GET", "/api/v1/keys"),
    ("POST", "/api/v1/keys"),
    ("GET", "/api/v1/settings"),
    ("PATCH", "/api/v1/settings"),
    ("GET", "/api/v1/ai"),
    ("GET", "/api/v1/stream"),
    ("GET", "/api/v1/templates"),
    ("POST", "/api/v1/computers"),
    ("POST", "/api/v1/shelves"),
}

ADMIN_ROUTES = {
    ("GET", "/api/v1/admin/people"),
    ("PATCH", "/api/v1/admin/people/{uid}"),
    ("DELETE", "/api/v1/admin/people/{uid}"),
    ("POST", "/api/v1/admin/invites"),
    ("DELETE", "/api/v1/admin/invites/{iid}"),
    ("POST", "/api/v1/admin/people/{uid}/reset-link"),
    ("GET", "/api/v1/admin/server"),
    ("PATCH", "/api/v1/admin/settings"),
}

PRESS_ROUTES = {
    ("POST", "/api/v1/press/hello"),
    ("GET", "/api/v1/press/poll"),
    ("POST", "/api/v1/press/commands/{cmd_id}/result"),
    ("POST", "/api/v1/press/scans"),
    ("POST", "/api/v1/press/scans/{sid}/batch"),
    ("POST", "/api/v1/press/scans/{sid}/finish"),
    ("POST", "/api/v1/press/changed"),
    ("POST", "/api/v1/press/cleaned"),
    ("PUT", "/api/v1/press/blobs/{sha}"),
    ("PUT", "/api/v1/press/pdfs/{sha}"),
    ("PUT", "/api/v1/press/thumbs/{sha}"),
    ("POST", "/api/v1/press/builds/{bid}/log"),
    ("POST", "/api/v1/press/builds/{bid}/finish"),
}

# List endpoints where caller 2 / admin must get empty / none of user 1's secrets
LIST_ROUTES = {
    ("GET", "/api/v1/computers"),
    ("GET", "/api/v1/scans"),
    ("GET", "/api/v1/projects"),
    ("GET", "/api/v1/suggestions"),
    ("GET", "/api/v1/shelves"),
    ("GET", "/api/v1/home"),
    ("GET", "/api/v1/search"),
    ("GET", "/api/v1/builds"),
    ("GET", "/api/v1/leftovers"),
    ("GET", "/api/v1/trash"),
    ("GET", "/api/v1/activity"),
    ("GET", "/api/v1/changes"),
    ("GET", "/api/v1/storage"),
}


def test_isolation_every_route(env: dict[str, Any]) -> None:
    client = env["client"]
    core = env["core"]

    # Account 1 (owner): populate every kind of resource with a unique secret marker
    secret = "QUARTZSECRET7781"
    t1, u1 = env["make_user"]("alice@example.com", name="Alice")
    h1 = {"Authorization": f"Bearer {t1}"}

    # Account 2 (member) and Account 3 (admin)
    t_member, _u2 = env["invite_user"](t1, "bob@example.com", role="member", name="Bob")
    t_admin, _u3 = env["invite_user"](t1, "carol@example.com", role="admin", name="Carol")

    fp = env["add_press"](t1, "Alice Desk")
    tex_a = (
        f"\\documentclass{{article}}\n\\title{{{secret} Study}}\n\\author{{Alice}}\n"
        f"\\begin{{document}}\n\\maketitle\n\\section{{Intro}}\nBody with {secret} keyword.\n"
        f"\\includegraphics{{fig.png}}\n\\end{{document}}\n"
    )
    tex_b = (
        f"\\documentclass{{article}}\n\\title{{{secret} Study Draft}}\n\\author{{Alice}}\n"
        f"\\begin{{document}}\n\\maketitle\n\\section{{Intro}}\nEarlier {secret} draft.\n"
        f"\\end{{document}}\n"
    )
    fp.put_file("~/Papers/secret/main.tex", tex_a)
    fp.put_file("~/Papers/secret/fig.png", make_png())
    fp.put_file("~/Papers/other/draft.tex", tex_b)
    fp.put_file("~/Papers/secret/main.aux", b"leftover")
    fp.scan(
        ["~/Papers/secret/main.tex", "~/Papers/other/draft.tex"],
        leftovers=[{"path": "~/Papers/secret/main.aux", "size": 8, "mtime": 1000.0, "ext": "aux", "stem": "main"}],
        pdfs={"~/Papers/secret/main.tex": SAMPLE_PDF},
    )

    projects = client.get("/api/v1/projects", headers=h1).json()["projects"]
    assert projects
    pid = projects[0]["id"]
    pdetail = client.get(f"/api/v1/projects/{pid}", headers=h1).json()
    vid = pdetail["versions"][0]["id"]

    # Create shelf, key, session, build, share link, trash entry, suggestion, activity
    shelf_id = client.post("/api/v1/shelves", headers=h1, json={"name": f"{secret} Shelf"}).json()["shelf"]["id"]
    key_id = client.post("/api/v1/keys", headers=h1, json={"name": "AliceKey", "scope": "full"}).json()["key"]["id"]
    sess_id = client.get("/api/v1/auth/sessions", headers=h1).json()["sessions"][0]["id"]
    scan_id = client.get("/api/v1/scans", headers=h1).json()["scans"][0]["id"]
    build_id = client.post(f"/api/v1/versions/{vid}/build", headers=h1, json={}).json()["build"]["id"]
    # Wait for fake press build to complete
    import time
    for _ in range(100):
        b = client.get(f"/api/v1/builds/{build_id}", headers=h1).json()["build"]
        if b["status"] == "ok":
            break
        time.sleep(0.02)
    assert b["status"] == "ok"

    link_id = client.post(f"/api/v1/versions/{vid}/share", headers=h1, json={"days": 7}).json()["id"]
    clean_res = client.post("/api/v1/leftovers/clean", headers=h1, json={"computer_id": fp.cid, "confirm": True}).json()
    trash_id = clean_res["entries"][0]["id"]
    # Put leftover back in DB too so leftovers route has data
    core.ingest.leftovers(fp.cid, [{"path": "~/Papers/secret/main.log", "size": 12, "mtime": 1000.0, "ext": "log", "stem": "main"}])
    # Insert a synthetic suggestion for user 1
    sugg_id = core.db.x(
        "INSERT INTO suggestions(user_id, kind, a, b, score, reason, by, created_at) VALUES(?,?,?,?,?,?,?,?)",
        (u1["id"], "merge", vid, vid, 0.7, "test", "rule", 1000.0),
    ).lastrowid
    # Activity entry
    act_id = client.get("/api/v1/activity", headers=h1).json()["activity"][0]["id"]

    # Map every id-bearing endpoint to how to invoke it against account 1's ids
    TARGETED: dict[tuple[str, str], tuple[str, dict[str, Any] | None, dict[str, Any] | None]] = {
        ("DELETE", "/api/v1/auth/sessions/{sid}"): (f"/api/v1/auth/sessions/{sess_id}", None, None),
        ("DELETE", "/api/v1/keys/{kid}"): (f"/api/v1/keys/{key_id}", None, None),
        ("PATCH", "/api/v1/computers/{cid}"): (f"/api/v1/computers/{fp.cid}", {"name": "Hijack"}, None),
        ("POST", "/api/v1/computers/{cid}/key"): (f"/api/v1/computers/{fp.cid}/key", {}, None),
        ("DELETE", "/api/v1/computers/{cid}"): (f"/api/v1/computers/{fp.cid}", None, None),
        ("GET", "/api/v1/computers/{cid}/folders"): (f"/api/v1/computers/{fp.cid}/folders", None, None),
        ("POST", "/api/v1/scan"): ("/api/v1/scan", {"computer_ids": [fp.cid]}, None),
        ("GET", "/api/v1/scans/{sid}"): (f"/api/v1/scans/{scan_id}", None, None),
        ("POST", "/api/v1/projects"): ("/api/v1/projects", {"title": "Hijack", "computer_id": fp.cid, "template_id": "article"}, None),
        ("POST", "/api/v1/projects/import"): ("/api/v1/projects/import", None, {"computer_id": str(fp.cid)}),
        ("POST", "/api/v1/projects/merge"): ("/api/v1/projects/merge", {"project_ids": [pid, pid + 999], "into": pid}, None),
        ("GET", "/api/v1/projects/{pid}"): (f"/api/v1/projects/{pid}", None, None),
        ("PATCH", "/api/v1/projects/{pid}"): (f"/api/v1/projects/{pid}", {"title": "Hijack"}, None),
        ("POST", "/api/v1/projects/{pid}/main"): (f"/api/v1/projects/{pid}/main", {"version_id": vid}, None),
        ("POST", "/api/v1/projects/{pid}/split"): (f"/api/v1/projects/{pid}/split", {"version_ids": [vid]}, None),
        ("POST", "/api/v1/suggestions/{sid}/accept"): (f"/api/v1/suggestions/{sugg_id}/accept", {}, None),
        ("POST", "/api/v1/suggestions/{sid}/dismiss"): (f"/api/v1/suggestions/{sugg_id}/dismiss", {}, None),
        ("POST", "/api/v1/projects/{pid}/shares"): (f"/api/v1/projects/{pid}/shares", {"email": "bob@example.com", "role": "editor"}, None),
        ("DELETE", "/api/v1/projects/{pid}/shares/{uid}"): (f"/api/v1/projects/{pid}/shares/{u1['id']}", None, None),
        ("PATCH", "/api/v1/shelves/{sid}"): (f"/api/v1/shelves/{shelf_id}", {"name": "Hijack"}, None),
        ("DELETE", "/api/v1/shelves/{sid}"): (f"/api/v1/shelves/{shelf_id}", None, None),
        ("POST", "/api/v1/shelves/{sid}/projects"): (f"/api/v1/shelves/{shelf_id}/projects", {"add": [pid]}, None),
        ("GET", "/api/v1/versions/{vid}"): (f"/api/v1/versions/{vid}", None, None),
        ("PATCH", "/api/v1/versions/{vid}"): (f"/api/v1/versions/{vid}", {"label": "Hijack"}, None),
        ("GET", "/api/v1/versions/{vid}/files"): (f"/api/v1/versions/{vid}/files", None, None),
        ("GET", "/api/v1/versions/{vid}/file"): (f"/api/v1/versions/{vid}/file?path=main.tex", None, None),
        ("PUT", "/api/v1/versions/{vid}/file"): (f"/api/v1/versions/{vid}/file", {"path": "main.tex", "text": "x", "base_sha": "abc"}, None),
        ("GET", "/api/v1/versions/{vid}/raw"): (f"/api/v1/versions/{vid}/raw?path=fig.png", None, None),
        ("GET", "/api/v1/versions/{vid}/thumb"): (f"/api/v1/versions/{vid}/thumb?path=fig.png", None, None),
        ("GET", "/api/v1/versions/{vid}/icon"): (f"/api/v1/versions/{vid}/icon?command=\\faGithub", None, None),
        ("POST", "/api/v1/versions/{vid}/files/upload"): (f"/api/v1/versions/{vid}/files/upload", None, {"path": "x.png"}),
        ("POST", "/api/v1/versions/{vid}/files/move"): (f"/api/v1/versions/{vid}/files/move", {"path": "fig.png", "to": "f2.png"}, None),
        ("POST", "/api/v1/versions/{vid}/files/adopt"): (f"/api/v1/versions/{vid}/files/adopt", {"items": [{"path": "x.png", "from": "~/x.png"}]}, None),
        ("DELETE", "/api/v1/versions/{vid}/file"): (f"/api/v1/versions/{vid}/file?path=fig.png", None, None),
        ("GET", "/api/v1/versions/{vid}/pdf"): (f"/api/v1/versions/{vid}/pdf", None, None),
        ("GET", "/api/v1/versions/{vid}/cover"): (f"/api/v1/versions/{vid}/cover", None, None),
        ("GET", "/api/v1/versions/{vid}/synctex/edit"): (f"/api/v1/versions/{vid}/synctex/edit?page=1&x=1&y=1", None, None),
        ("GET", "/api/v1/versions/{vid}/synctex/view"): (f"/api/v1/versions/{vid}/synctex/view?path=main.tex&line=1", None, None),
        ("GET", "/api/v1/versions/{vid}/references"): (f"/api/v1/versions/{vid}/references", None, None),
        ("GET", "/api/v1/versions/{vid}/checks"): (f"/api/v1/versions/{vid}/checks", None, None),
        ("POST", "/api/v1/versions/{vid}/checks"): (f"/api/v1/versions/{vid}/checks", {"build": False}, None),
        ("GET", "/api/v1/versions/{vid}/export"): (f"/api/v1/versions/{vid}/export?what=sources", None, None),
        ("POST", "/api/v1/versions/{vid}/share"): (f"/api/v1/versions/{vid}/share", {"days": 7}, None),
        ("GET", "/api/v1/projects/{pid}/links"): (f"/api/v1/projects/{pid}/links", None, None),
        ("DELETE", "/api/v1/links/{lid}"): (f"/api/v1/links/{link_id}", None, None),
        ("POST", "/api/v1/versions/{vid}/build"): (f"/api/v1/versions/{vid}/build", {}, None),
        ("POST", "/api/v1/builds/{bid}/cancel"): (f"/api/v1/builds/{build_id}/cancel", {}, None),
        ("GET", "/api/v1/builds/{bid}"): (f"/api/v1/builds/{build_id}", None, None),
        ("GET", "/api/v1/builds/{bid}/log"): (f"/api/v1/builds/{build_id}/log", None, None),
        ("GET", "/api/v1/builds/{bid}/pdf"): (f"/api/v1/builds/{build_id}/pdf", None, None),
        ("GET", "/api/v1/projects/{pid}/timeline"): (f"/api/v1/projects/{pid}/timeline", None, None),
        ("GET", "/api/v1/projects/{pid}/moment"): (f"/api/v1/projects/{pid}/moment?key=v{vid}", None, None),
        ("POST", "/api/v1/projects/{pid}/restore"): (f"/api/v1/projects/{pid}/restore", {"key": f"v{vid}"}, None),
        ("GET", "/api/v1/projects/{pid}/compare"): (f"/api/v1/projects/{pid}/compare?a=v{vid}&b=v{vid}", None, None),
        ("POST", "/api/v1/projects/{pid}/compare/pdf"): (f"/api/v1/projects/{pid}/compare/pdf", {"a": f"v{vid}", "b": f"v{vid}"}, None),
        ("POST", "/api/v1/leftovers/clean"): ("/api/v1/leftovers/clean", {"computer_id": fp.cid, "confirm": True}, None),
        ("POST", "/api/v1/trash/{tid}/restore"): (f"/api/v1/trash/{trash_id}/restore", {}, None),
        ("DELETE", "/api/v1/trash/{tid}"): (f"/api/v1/trash/{trash_id}", None, None),
        ("POST", "/api/v1/ai/explain"): ("/api/v1/ai/explain", {"build_id": build_id, "problem": 0}, None),
        ("POST", "/api/v1/ai/rewrite"): ("/api/v1/ai/rewrite", {"version_id": vid, "path": "main.tex", "text": "hi", "instruction": "short"}, None),
        ("POST", "/api/v1/ai/ask"): ("/api/v1/ai/ask", {"project_id": pid, "question": "what?"}, None),
        ("POST", "/api/v1/projects/{pid}/summarize"): (f"/api/v1/projects/{pid}/summarize", {}, None),
        ("POST", "/api/v1/activity/{aid}/undo"): (f"/api/v1/activity/{act_id}/undo", {}, None),
    }

    # Fail if ANY route in the app is unaccounted for!
    all_routes = set(_collect_routes(env["app"]))
    covered = PUBLIC_OR_AUTH | ADMIN_ROUTES | PRESS_ROUTES | LIST_ROUTES | set(TARGETED)
    uncovered = sorted(all_routes - covered)
    assert not uncovered, f"New routes not covered by isolation test: {uncovered}"

    # Check both a second member AND an admin against account 1's ids
    for label, tok in (("member", t_member), ("admin", t_admin)):
        hdr = {"Authorization": f"Bearer {tok}"}

        # 1. Every targeted route must answer 404 (not found / not yours)
        for (method, route), (url, js, form) in TARGETED.items():
            if form is not None:
                resp = client.request(method, url, headers=hdr, data=form,
                                      files={"file": ("x.tex", b"\\documentclass{article}\\begin{document}a\\end{document}")})
            elif js is not None:
                resp = client.request(method, url, headers=hdr, json=js)
            else:
                resp = client.request(method, url, headers=hdr)
            assert resp.status_code == 404, f"[{label}] {method} {route} -> {resp.status_code} {resp.text[:200]}"
            assert secret not in resp.text, f"[{label}] secret leaked in {method} {route}"

        # 2. Every list route must not return account 1's data or secret
        for method, route in sorted(LIST_ROUTES):
            url = f"{route}?q={secret}" if route == "/api/v1/search" else route
            resp = client.request(method, url, headers=hdr)
            assert resp.status_code == 200, f"[{label}] {method} {route} -> {resp.status_code} {resp.text}"
            assert secret not in resp.text, f"[{label}] secret leaked in {method} {route}: {resp.text[:200]}"

        # 3. Press routes must refuse non-press tokens (403)
        for method, route in sorted(PRESS_ROUTES):
            url = PARAM_RE.sub("1", route)
            resp = client.request(method, url, headers=hdr)
            assert resp.status_code == 403, f"[{label}] press route {method} {route} -> {resp.status_code}"

    # 4. Admin /admin/people sees counts only, NEVER titles, paths, or secret strings
    r_people = client.get("/api/v1/admin/people", headers={"Authorization": f"Bearer {t_admin}"})
    assert r_people.status_code == 200
    assert secret not in r_people.text
    assert "Papers/secret" not in r_people.text

    # 5. Member is refused admin routes (403)
    assert client.get("/api/v1/admin/people", headers={"Authorization": f"Bearer {t_member}"}).status_code == 403
    assert client.get("/api/v1/admin/server", headers={"Authorization": f"Bearer {t_member}"}).status_code == 403


def test_shared_project_viewer_and_editor_boundaries(env: dict[str, Any]) -> None:
    client = env["client"]
    t_owner, _ = env["make_user"]("owner@example.com", name="Owner")
    t_view, u_view = env["invite_user"](t_owner, "viewer@example.com", name="Viewer")
    t_edit, _ = env["invite_user"](t_owner, "editor@example.com", name="Editor")
    ho = {"Authorization": f"Bearer {t_owner}"}
    hv = {"Authorization": f"Bearer {t_view}"}
    he = {"Authorization": f"Bearer {t_edit}"}

    fp = env["add_press"](t_owner, "Lab Machine")
    fp.put_file("~/Papers/shared/main.tex", "\\documentclass{article}\n\\input{../outside.tex}\n\\begin{document}Shared!\\end{document}\n")
    fp.put_file("~/Papers/outside.tex", "SECRET_OUTSIDE_FILE\n")
    fp.put_file("~/Papers/private/only.tex", "\\documentclass{article}\n\\begin{document}PRIVATE_DOC\\end{document}\n")
    fp.scan(["~/Papers/shared/main.tex", "~/Papers/private/only.tex"])

    projs = client.get("/api/v1/projects", headers=ho).json()["projects"]
    shared_p = next(p for p in projs if "shared" in (p["path"] or ""))
    priv_p = next(p for p in projs if "private" in (p["path"] or ""))

    client.post(f"/api/v1/projects/{shared_p['id']}/shares", headers=ho, json={"email": "viewer@example.com", "role": "viewer"})
    client.post(f"/api/v1/projects/{shared_p['id']}/shares", headers=ho, json={"email": "editor@example.com", "role": "editor"})

    # Viewer can read shared project, cannot see private project, cannot see ../outside.tex, cannot edit/build
    assert client.get(f"/api/v1/projects/{shared_p['id']}", headers=hv).status_code == 200
    assert client.get(f"/api/v1/projects/{priv_p['id']}", headers=hv).status_code == 404
    vid = shared_p["main_version_id"]
    files = client.get(f"/api/v1/versions/{vid}/files", headers=hv).json()["files"]
    assert all(not f["path"].startswith("../") for f in files)
    assert client.get(f"/api/v1/versions/{vid}/file?path=../outside.tex", headers=hv).status_code == 404
    # Viewer cannot edit or build
    r_file = client.get(f"/api/v1/versions/{vid}/file?path=main.tex", headers=hv).json()
    assert r_file["read_only"] is True
    assert client.put(f"/api/v1/versions/{vid}/file", headers=hv,
                      json={"path": "main.tex", "text": "x", "base_sha": r_file["sha"]}).status_code == 403
    assert client.post(f"/api/v1/versions/{vid}/build", headers=hv, json={}).status_code == 403
    # Viewer does not see owner's computer in /computers
    assert client.get("/api/v1/computers", headers=hv).json()["computers"] == []

    # Editor can edit and build, still cannot see ../outside.tex or private project
    assert client.get(f"/api/v1/versions/{vid}/file?path=../outside.tex", headers=he).status_code == 404
    r_edit = client.put(f"/api/v1/versions/{vid}/file", headers=he,
                        json={"path": "main.tex", "text": "\\documentclass{article}\\begin{document}Edited!\\end{document}\n",
                              "base_sha": r_file["sha"]})
    assert r_edit.status_code == 200, r_edit.text
    assert client.post(f"/api/v1/versions/{vid}/build", headers=he, json={}).status_code == 200
    # Unshare removes access
    assert client.delete(f"/api/v1/projects/{shared_p['id']}/shares/{u_view['id']}", headers=ho).status_code == 200
    assert client.get(f"/api/v1/projects/{shared_p['id']}", headers=hv).status_code == 404
