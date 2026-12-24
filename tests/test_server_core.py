"""Core server tests: accounts, CSRF/keys, ingest & grouping, edits & conflicts, builds & problems,
timeline/compare/restore, checks, references, cleaning & trash, exports & safe zip import, share links,
search, storage, undo and AI (fake mode)."""

from __future__ import annotations

import io
import time
import zipfile
from datetime import datetime
from typing import Any

from conftest import SAMPLE_PDF, make_png


def _wait_build(client, headers: dict[str, str], bid: int) -> dict[str, Any]:
    for _ in range(150):
        b = client.get(f"/api/v1/builds/{bid}", headers=headers).json()["build"]
        if b["status"] not in ("queued", "running"):
            return b
        time.sleep(0.02)
    raise AssertionError(f"build {bid} did not finish")


def test_accounts_auth_csrf_keys_throttle_and_admin(env: dict[str, Any]) -> None:
    client = env["client"]

    assert client.get("/api/v1/health").json()["app"] == "texloft"
    assert client.get("/api/v1/auth/state").json()["needs_owner"] is True

    # Short password refused
    r_bad = client.post("/api/v1/auth/register", json={"email": "owner@example.com", "password": "short"})
    assert r_bad.status_code == 422

    # First account becomes owner and sets txs cookie
    r = client.post("/api/v1/auth/register", json={"email": "owner@example.com", "password": "owner-password-1", "name": "Owner"})
    assert r.status_code == 200
    assert r.json()["user"]["role"] == "owner"
    tok = r.json()["token"]
    assert tok.startswith("txs_")
    assert client.cookies.get("txs") == tok

    # Cookie write without X-Texloft: 1 is rejected (403); with it succeeds
    assert client.patch("/api/v1/auth/me", json={"name": "New Name"}).status_code == 403
    assert client.patch("/api/v1/auth/me", headers={"X-Texloft": "1"}, json={"name": "New Name"}).status_code == 200
    client.cookies.clear()

    h = {"Authorization": f"Bearer {tok}"}

    # Registration requires invite now
    assert client.post("/api/v1/auth/register", json={"email": "x@example.com", "password": "valid-password-1"}).status_code == 403

    # Read-only API key: GET ok, write 403 with exact message
    rk = client.post("/api/v1/keys", headers=h, json={"name": "Reader", "scope": "read"}).json()
    assert rk["token"].startswith("txk_")
    hr = {"Authorization": f"Bearer {rk['token']}"}
    assert client.get("/api/v1/projects", headers=hr).status_code == 200
    rw = client.post("/api/v1/shelves", headers=hr, json={"name": "Nope"})
    assert rw.status_code == 403
    assert "read-only" in rw.json()["detail"].lower()
    # Keys cannot manage other keys
    fk = client.post("/api/v1/keys", headers=h, json={"name": "Writer", "scope": "full"}).json()
    assert client.get("/api/v1/keys", headers={"Authorization": f"Bearer {fk['token']}"}).status_code == 403

    # Login throttling: 5 failures -> 429
    for _ in range(5):
        assert client.post("/api/v1/auth/login", json={"email": "owner@example.com", "password": "wrong-password-1"}).status_code == 401
    assert client.post("/api/v1/auth/login", json={"email": "owner@example.com", "password": "wrong-password-1"}).status_code == 429

    # Invite, reset link, disable and delete member
    inv = client.post("/api/v1/admin/invites", headers=h, json={"email": "m@example.com", "role": "member"}).json()
    assert client.get(f"/api/v1/auth/invite/{inv['token']}").json()["role"] == "member"
    tm, um = env["make_user"]("m@example.com", invite=inv["token"])
    rst = client.post(f"/api/v1/admin/people/{um['id']}/reset-link", headers=h).json()
    rr = client.post("/api/v1/auth/reset", json={"token": rst["token"], "password": "reset-password-2"})
    assert rr.status_code == 200
    client.cookies.clear()
    # Old session tm invalidated after password reset
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tm}"}).status_code == 401

    assert client.patch(f"/api/v1/admin/people/{um['id']}", headers=h, json={"disabled": True}).status_code == 200
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {rr.json()['token']}"}).status_code == 401
    assert client.request("DELETE", f"/api/v1/admin/people/{um['id']}", headers=h,
                          json={"confirm_email": "m@example.com"}).status_code == 200


def test_ingest_grouping_edits_conflicts_builds_timeline_compare_restore(env: dict[str, Any]) -> None:
    client = env["client"]
    tok, _ = env["make_user"]("researcher@example.com", name="Dr. Researcher")
    h = {"Authorization": f"Bearer {tok}"}

    fp = env["add_press"](tok, "Workstation")
    v1_tex = (
        "\\documentclass{article}\n"
        "\\title{Coastal Wave Dynamics}\n"
        "\\author{A. Researcher}\n"
        "\\begin{document}\n\\maketitle\n"
        "\\section{Introduction}\n"
        "We measure tidal wave propagation in coastal harbours using acoustic gauges.\n"
        "See \\cite{smith2024} and \\ref{sec:method}.\n"
        "\\section{Methods}\\label{sec:method}\n"
        "Our gauge network samples pressure at 20 Hz across six stations.\n"
        "\\includegraphics{figs/map.png}\n"
        "\\bibliography{refs}\n"
        "\\end{document}\n"
    )
    v2_tex = v1_tex.replace("six stations.", "eight stations with telemetry.\n% TODO check calibration\n")
    bib_tex = (
        "@article{smith2024,\n"
        "  title={Harbour Wave Spectra},\n"
        "  author={Smith, J.},\n"
        "  journal={arXiv preprint arXiv:2401.00001},\n"
        "  year={2024}\n"
        "}\n"
        "@article{unused2020,\n"
        "  title={Unused Note},\n"
        "  author={Doe, A.},\n"
        "  journal={Oceanography},\n"
        "  year={2020}\n"
        "}\n"
    )
    now = time.time()
    fp.put_file("~/Papers/waves/waves_draft1.tex", v1_tex, mtime=now - 3600)
    fp.put_file("~/Papers/waves/waves.tex", v2_tex, mtime=now - 60)
    fp.put_file("~/Papers/waves/refs.bib", bib_tex, mtime=now - 60)
    fp.put_file("~/Papers/waves/figs/map.png", make_png(), mtime=now - 60)
    fp.put_file("~/Papers/waves/figs/unused.png", make_png((180, 40, 40)), mtime=now - 60)
    fp.put_file("~/Papers/waves/waves.aux", b"aux-bytes", mtime=now - 7200)
    fp.scan(
        ["~/Papers/waves/waves_draft1.tex", "~/Papers/waves/waves.tex"],
        leftovers=[{"path": "~/Papers/waves/waves.aux", "size": 9, "mtime": now - 7200, "ext": "aux", "stem": "waves"}],
    )

    # Grouping puts both versions into one project
    projs = client.get("/api/v1/projects", headers=h).json()["projects"]
    assert len(projs) == 1
    pid = projs[0]["id"]
    detail = client.get(f"/api/v1/projects/{pid}", headers=h).json()
    assert len(detail["versions"]) == 2
    main_id = detail["project"]["main_version_id"]
    old_id = next(v["id"] for v in detail["versions"] if v["id"] != main_id)

    # Read file (live), save edit, and verify conflict detection
    rf = client.get(f"/api/v1/versions/{main_id}/file?path=waves.tex", headers=h).json()
    assert rf["live"] is True
    new_text = rf["text"].replace("eight stations", "ten stations")
    ws = client.put(f"/api/v1/versions/{main_id}/file", headers=h,
                    json={"path": "waves.tex", "text": new_text, "base_sha": rf["sha"], "message": "More stations"})
    assert ws.status_code == 200, ws.text
    state_key = ws.json()["state_key"]
    assert state_key.startswith("s")

    # Stale base_sha -> 409 changed with current sha & text
    rc = client.put(f"/api/v1/versions/{main_id}/file", headers=h,
                    json={"path": "waves.tex", "text": "stale", "base_sha": rf["sha"]})
    assert rc.status_code == 409
    assert rc.json()["code"] == "changed"
    assert rc.json()["sha"] == ws.json()["sha"]

    # Build succeeds, stores PDF & cover, enables SyncTeX
    rb = client.post(f"/api/v1/versions/{main_id}/build", headers=h, json={})
    assert rb.status_code == 200
    b = _wait_build(client, h, rb.json()["build"]["id"])
    assert b["status"] == "ok"
    assert b["pdf_url"]

    # Signed PDF URL works without auth header and supports Range + ETag
    r_pdf = client.get(b["pdf_url"])
    assert r_pdf.status_code == 200
    assert r_pdf.content.startswith(b"%PDF-")
    etag = r_pdf.headers["etag"]
    assert client.get(b["pdf_url"], headers={"If-None-Match": etag}).status_code == 304
    r_rng = client.get(b["pdf_url"], headers={"Range": "bytes=0-7"})
    assert r_rng.status_code == 206
    assert r_rng.content == b"%PDF-1.4"

    # Version cover & PDF
    v_det = client.get(f"/api/v1/versions/{main_id}", headers=h).json()["version"]
    assert v_det["cover_url"]
    assert client.get(v_det["cover_url"]).status_code == 200

    # SyncTeX both ways
    assert client.get(f"/api/v1/versions/{main_id}/synctex/edit?page=1&x=72&y=144", headers=h).json()["line"] == 12
    assert client.get(f"/api/v1/versions/{main_id}/synctex/view?path=waves.tex&line=12", headers=h).json()["page"] == 1

    # References & checks
    refs = client.get(f"/api/v1/versions/{main_id}/references", headers=h).json()
    assert refs["totals"]["entries"] == 2
    assert refs["totals"]["preprints"] == 1
    assert refs["totals"]["uncited"] == 1
    chk = client.get(f"/api/v1/versions/{main_id}/checks", headers=h).json()
    by_id = {it["id"]: it for it in chk["items"]}
    assert by_id["preprints"]["level"] == "warning"
    assert by_id["todos"]["level"] == "warning"
    assert by_id["unused-figures"]["level"] == "info"

    # Timeline, compare, latexdiff PDF, and restore
    tl = client.get(f"/api/v1/projects/{pid}/timeline", headers=h).json()["moments"]
    keys = [m["key"] for m in tl]
    assert f"v{main_id}" in keys and f"v{old_id}" in keys and state_key in keys
    cmp = client.get(f"/api/v1/projects/{pid}/compare?a=v{old_id}&b=v{main_id}", headers=h).json()
    assert cmp["hunks"]
    assert cmp["stats"]["words_added"] > 0
    cmp_b = client.post(f"/api/v1/projects/{pid}/compare/pdf", headers=h, json={"a": f"v{old_id}", "b": f"v{main_id}"}).json()["build"]
    cmp_done = _wait_build(client, h, cmp_b["id"])
    assert cmp_done["status"] == "ok" and cmp_done["pdf_url"]

    # Restore earlier version into main
    rr = client.post(f"/api/v1/projects/{pid}/restore", headers=h, json={"key": f"v{old_id}"})
    assert rr.status_code == 200
    assert "six stations" in client.get(f"/api/v1/versions/{main_id}/file?path=waves.tex", headers=h).json()["text"]

    # Export sources & arXiv zip (flattens figs/map.png -> map.png and strips comments)
    rz = client.get(f"/api/v1/versions/{main_id}/export?what=arxiv", headers=h)
    assert rz.status_code == 200
    with zipfile.ZipFile(io.BytesIO(rz.content)) as zf:
        names = zf.namelist()
        assert any(n.endswith("/map.png") and "/figs/" not in n for n in names), names
        tex_entry = next(n for n in names if n.endswith("/waves.tex"))
        exported_tex = zf.read(tex_entry).decode()
        assert "figs/map.png" not in exported_tex
        assert "map.png" in exported_tex

    # Share link public page & PDF
    sl = client.post(f"/api/v1/versions/{main_id}/share", headers=h, json={"days": 7}).json()
    assert client.get(sl["url_path"]).status_code == 200
    assert client.get(sl["url_path"] + "/pdf").status_code == 200
    assert client.get(f"/api/v1/projects/{pid}/links", headers=h).json()["links"][0]["opens"] == 1
    assert client.delete(f"/api/v1/links/{sl['id']}", headers=h).status_code == 200
    assert client.get(sl["url_path"]).status_code == 404

    # Search FTS5 with marks
    sr = client.get("/api/v1/search?q=acoustic", headers=h).json()
    assert sr["hits"] and sr["hits"][0]["marks"]

    # Leftovers clean + undo brings them back
    lo = client.get("/api/v1/leftovers", headers=h).json()
    assert lo["totals"]["files"] == 1
    cl = client.post("/api/v1/leftovers/clean", headers=h, json={"computer_id": fp.cid, "confirm": True}).json()
    assert len(cl["entries"]) == 1
    assert client.get("/api/v1/leftovers", headers=h).json()["totals"]["files"] == 0
    acts = client.get("/api/v1/activity", headers=h).json()["activity"]
    clean_act = next(a for a in acts if a["action"] == "clean")
    assert clean_act["can_undo"] is True
    assert client.post(f"/api/v1/activity/{clean_act['id']}/undo", headers=h, json={}).status_code == 200
    assert client.get("/api/v1/leftovers", headers=h).json()["totals"]["files"] == 1

    # Failed build produces parsed problems and AI explain returns a validated patch
    fp.fail_build = True
    bf = client.post(f"/api/v1/versions/{main_id}/build", headers=h, json={}).json()["build"]
    bf_done = _wait_build(client, h, bf["id"])
    assert bf_done["status"] == "failed"
    assert bf_done["problems"]
    ex = client.post("/api/v1/ai/explain", headers=h, json={"build_id": bf_done["id"], "problem": 0})
    assert ex.status_code == 200 and ex.json()["explanation"]

    # AI rewrite & ask & summarize (fake mode)
    rw = client.post("/api/v1/ai/rewrite", headers=h,
                     json={"version_id": main_id, "path": "waves.tex", "text": "This is very really good \\cite{smith2024}.",
                           "instruction": "tighten"})
    assert rw.status_code == 200 and "\\cite{smith2024}" in rw.json()["text"]
    ask = client.post("/api/v1/ai/ask", headers=h, json={"project_id": pid, "question": "How fast do gauges sample?"})
    assert ask.status_code == 200 and ask.json()["places"]
    sm = client.post(f"/api/v1/projects/{pid}/summarize", headers=h)
    assert sm.status_code == 200 and sm.json()["project"]["summary"]

    # Split and undo split
    sp = client.post(f"/api/v1/projects/{pid}/split", headers=h, json={"version_ids": [old_id], "title": "Split Draft"})
    assert sp.status_code == 200
    assert len(client.get("/api/v1/projects", headers=h).json()["projects"]) == 2
    split_act = next(a for a in client.get("/api/v1/activity", headers=h).json()["activity"] if a["action"] == "project.split")
    assert client.post(f"/api/v1/activity/{split_act['id']}/undo", headers=h, json={}).status_code == 200
    assert len(client.get("/api/v1/projects", headers=h).json()["projects"]) == 1

    # Storage & home & settings
    assert client.get("/api/v1/home", headers=h).json()["counts"]["projects"] == 1
    assert client.get("/api/v1/storage", headers=h).json()["server"]["total"] > 0
    assert client.patch("/api/v1/settings", headers=h, json={"theme": "paper", "editor": {"vim": True}}).json()["theme"] == "paper"


def test_drafts_keep_their_own_dates_when_they_share_a_bibliography(env: dict[str, Any]) -> None:
    """A bibliography touched today makes every PDF stale, but the old draft is still the old one."""
    client = env["client"]
    tok, _ = env["make_user"]("shared-bib@example.com")
    h = {"Authorization": f"Bearer {tok}"}
    fp = env["add_press"](tok, "Desk")
    day = 86400.0
    now = time.time()
    body = ("\\documentclass{article}\n\\title{Coastal Wave Dynamics}\n\\author{A. Researcher}\n\\begin{document}\n"
            "\\maketitle\n\\section{Introduction}\nWe measure tidal waves in coastal harbours with acoustic gauges \\cite{a}.\n"
            "\\section{Methods}\nOur network samples pressure across %s stations.\n\\bibliography{refs}\n\\end{document}\n")
    fp.put_file("~/Papers/w/waves.tex", body % "nine", mtime=now - 2 * day)
    fp.put_file("~/Papers/w/waves_old.tex", body % "six", mtime=now - 30 * day)
    fp.put_file("~/Papers/w/refs.bib", "@article{a, title={T}, author={B}, journal={J}, year={2020}}\n", mtime=now - 60)
    fp.scan(["~/Papers/w/waves.tex", "~/Papers/w/waves_old.tex"])

    p = client.get("/api/v1/projects", headers=h).json()["projects"][0]
    d = client.get(f"/api/v1/projects/{p['id']}", headers=h).json()
    by = {v["root"]: v for v in d["versions"]}
    assert len(by) == 2 and d["project"]["main_version_id"] == by["waves.tex"]["id"]
    age = {r: now - datetime.fromisoformat(v["modified_at"].replace("Z", "+00:00")).timestamp() for r, v in by.items()}
    assert abs(age["waves.tex"] - 2 * day) < 5 and abs(age["waves_old.tex"] - 30 * day) < 5
    assert now - datetime.fromisoformat(p["updated_at"].replace("Z", "+00:00")).timestamp() < 120
    tl = client.get(f"/api/v1/projects/{p['id']}/timeline", headers=h).json()
    moments = [m for m in (tl.get("moments") or tl.get("items") or []) if m["type"] == "version"]
    assert [m["version_id"] for m in moments] == [by["waves.tex"]["id"], by["waves_old.tex"]["id"]]


def test_a_stack_has_the_main_version_on_top_then_newest_to_oldest(env: dict[str, Any]) -> None:
    """Drafts that came through git all carry one date, so their numbers have to say which is newer."""
    client = env["client"]
    tok, _ = env["make_user"]("stack@example.com")
    h = {"Authorization": f"Bearer {tok}"}
    fp = env["add_press"](tok, "Desk")
    now = time.time()
    body = ("\\documentclass{article}\n\\title{Coastal Wave Dynamics}\n\\author{A. Researcher}\n\\begin{document}\n"
            "\\maketitle\n\\section{Introduction}\nWe measure tidal waves in coastal harbours with acoustic gauges.\n"
            "\\section{Methods}\nOur network samples pressure across %s stations.\n\\end{document}\n")
    names = ["waves_draft1.tex", "waves_draft2.tex", "waves_draft10.tex", "waves.tex"]
    for i, n in enumerate(names):
        fp.put_file(f"~/Papers/w/{n}", body % ("six", "seven", "eight", "nine")[i], mtime=now - 3600)
    fp.scan([f"~/Papers/w/{n}" for n in names])
    pid = client.get("/api/v1/projects", headers=h).json()["projects"][0]["id"]

    def stack() -> list[str]:
        return [v["root"] for v in client.get(f"/api/v1/projects/{pid}", headers=h).json()["versions"]]

    assert stack() == ["waves.tex", "waves_draft10.tex", "waves_draft2.tex", "waves_draft1.tex"]
    second = next(v["id"] for v in client.get(f"/api/v1/projects/{pid}", headers=h).json()["versions"] if v["root"] == "waves_draft2.tex")
    client.post(f"/api/v1/projects/{pid}/main", headers=h, json={"version_id": second})
    assert stack()[0] == "waves_draft2.tex"


def test_import_zip_safety_and_new_from_template(env: dict[str, Any]) -> None:
    client = env["client"]
    tok, _ = env["make_user"]("importer@example.com")
    h = {"Authorization": f"Bearer {tok}"}
    fp = env["add_press"](tok, "Laptop")

    # Templates list & create from built-in template
    tmpls = client.get("/api/v1/templates", headers=h).json()["templates"]
    assert any(t["id"] == "article" for t in tmpls)
    r_new = client.post("/api/v1/projects", headers=h,
                        json={"title": "Fresh Article", "computer_id": fp.cid, "template_id": "article"})
    assert r_new.status_code == 200, r_new.text
    assert r_new.json()["project"]["title"] == "Fresh Article"

    # Unsafe zip with ".." path -> 422
    bad_buf = io.BytesIO()
    with zipfile.ZipFile(bad_buf, "w") as zf:
        zf.writestr("../escape.tex", "\\documentclass{article}\\begin{document}x\\end{document}")
    r_bad = client.post("/api/v1/projects/import", headers=h, data={"computer_id": str(fp.cid)},
                        files={"file": ("bad.zip", bad_buf.getvalue(), "application/zip")})
    assert r_bad.status_code == 422

    # Unsafe zip with symlink -> 422
    link_buf = io.BytesIO()
    with zipfile.ZipFile(link_buf, "w") as zf:
        zi = zipfile.ZipInfo("link.tex")
        zi.external_attr = (0o120777 << 16)
        zf.writestr(zi, "/etc/passwd")
    r_link = client.post("/api/v1/projects/import", headers=h, data={"computer_id": str(fp.cid)},
                         files={"file": ("link.zip", link_buf.getvalue(), "application/zip")})
    assert r_link.status_code == 422

    # Good zip succeeds
    ok_buf = io.BytesIO()
    with zipfile.ZipFile(ok_buf, "w") as zf:
        zf.writestr("paper/main.tex", "\\documentclass{article}\\title{Zipped Paper}\\begin{document}Hello!\\end{document}")
    r_ok = client.post("/api/v1/projects/import", headers=h, data={"computer_id": str(fp.cid)},
                       files={"file": ("paper.zip", ok_buf.getvalue(), "application/zip")})
    assert r_ok.status_code == 200, r_ok.text
    assert r_ok.json()["project"]["title"] == "Zipped Paper"


def test_offline_fallback_and_removed_version(env: dict[str, Any]) -> None:
    client = env["client"]
    core = env["core"]
    tok, _ = env["make_user"]("offline@example.com")
    h = {"Authorization": f"Bearer {tok}"}
    fp = env["add_press"](tok, "Old Laptop")
    fp.put_file("~/Notes/note.tex", "\\documentclass{article}\\begin{document}Stored copy text.\\end{document}\n")
    fp.scan(["~/Notes/note.tex"])

    projs = client.get("/api/v1/projects", headers=h).json()["projects"]
    vid = projs[0]["main_version_id"]

    # Take computer offline
    core.hub.forget(fp.cid)
    rf = client.get(f"/api/v1/versions/{vid}/file?path=note.tex", headers=h)
    assert rf.status_code == 200
    assert rf.json()["live"] is False
    assert rf.json()["read_only"] is True
    assert "Stored copy text" in rf.json()["text"]

    # Writes return 423 offline
    rw = client.put(f"/api/v1/versions/{vid}/file", headers=h,
                    json={"path": "note.tex", "text": "x", "base_sha": rf.json()["sha"]})
    assert rw.status_code == 423
    assert rw.json()["code"] == "offline"
    assert client.post(f"/api/v1/versions/{vid}/build", headers=h, json={}).status_code == 423

    # Bring online and mark version removed -> still kept in library with removed=True
    fp.hello()
    fp.scan([], removed=["~/Notes/note.tex"])
    v = client.get(f"/api/v1/versions/{vid}", headers=h).json()["version"]
    assert v["removed"] is True


def test_landing_press_bundle_adopt_and_sse_isolation(env: dict[str, Any], tmp_path) -> None:
    import subprocess
    import sys

    client = env["client"]
    core = env["core"]

    # Landing page and icon
    r_land = client.get("/")
    assert r_land.status_code == 200
    assert "Every draft" in r_land.text and "/app/" in r_land.text
    assert client.get("/icon-256.png").status_code == 200
    assert client.get("/favicon.png").status_code == 200

    # /press.py returns bundled standalone script
    r_press = client.get("/press.py")
    assert r_press.status_code == 200
    assert "text/x-python" in r_press.headers["content-type"]
    bundled = tmp_path / "press_standalone.py"
    bundled.write_text(r_press.text, encoding="utf-8")
    proc = subprocess.run([sys.executable, str(bundled), "--version"], capture_output=True, text=True, timeout=15)
    assert proc.returncode == 0, proc.stderr
    assert "0.2.0" in proc.stdout

    # Adopt missing file from `found` + undo
    t1, u1 = env["make_user"]("adopt@example.com")
    t2, u2 = env["invite_user"](t1, "other@example.com")
    h1 = {"Authorization": f"Bearer {t1}"}
    fp = env["add_press"](t1, "Desk")
    fp.put_file("~/Papers/doc/main.tex", "\\documentclass{article}\n\\begin{document}\n\\includegraphics{missing.png}\n\\end{document}\n")
    fp.put_file("~/SharedFigs/missing.png", make_png((10, 200, 10)))
    fp.scan(["~/Papers/doc/main.tex"])
    projs = client.get("/api/v1/projects", headers=h1).json()["projects"]
    vid = projs[0]["main_version_id"]
    # Simulate press having populated `found` for the missing figure
    import json
    files = json.loads(core.db.val("SELECT files FROM versions WHERE id=?", (vid,)))
    for f in files:
        if f["path"] == "missing.png":
            f["found"] = ["~/SharedFigs/missing.png"]
    core.db.x("UPDATE versions SET files=? WHERE id=?", (json.dumps(files), vid))

    # Rejects arbitrary source not in `found`
    r_skip = client.post(f"/api/v1/versions/{vid}/files/adopt", headers=h1,
                         json={"items": [{"path": "missing.png", "from": "~/Papers/doc/main.tex"}]})
    assert r_skip.status_code == 200
    assert len(r_skip.json()["skipped"]) == 1 and not r_skip.json()["files"]

    # Adopts listed source and can undo
    r_ad = client.post(f"/api/v1/versions/{vid}/files/adopt", headers=h1,
                       json={"items": [{"path": "missing.png", "from": "~/SharedFigs/missing.png"}]})
    assert r_ad.status_code == 200, r_ad.text
    assert len(r_ad.json()["files"]) == 1
    assert "~/Papers/doc/missing.png" in fp.fs

    acts = client.get("/api/v1/activity", headers=h1).json()["activity"]
    ad_act = next(a for a in acts if a["action"] == "file.adopt")
    assert client.post(f"/api/v1/activity/{ad_act['id']}/undo", headers=h1, json={}).status_code == 200
    assert "~/Papers/doc/missing.png" not in fp.fs

    # Bus/SSE isolation: subscriber for u2 never receives events published to u1
    sub1 = core.bus.subscribe(u1["id"])
    sub2 = core.bus.subscribe(u2["id"])
    try:
        core.bus._deliver({u1["id"]}, {"type": "project.changed", "project_id": 1})
        assert not sub1.queue.empty()
        assert sub2.queue.empty()
    finally:
        core.bus.unsubscribe(sub1)
        core.bus.unsubscribe(sub2)



def test_one_sitting_is_one_entry_and_the_start_is_kept(env: dict[str, Any]) -> None:
    """Autosave writes every pause to disk, but the history shows one edit, and undo goes back to before it."""
    client = env["client"]
    tok, _ = env["make_user"]("sitting@example.com")
    h = {"Authorization": f"Bearer {tok}"}
    fp = env["add_press"](tok, "Desk")
    start = "\\documentclass{article}\n\\title{Gauge Notes}\n\\begin{document}\nWe count waves by the pier.\n\\end{document}\n"
    fp.put_file("~/Papers/g/gauge.tex", start, mtime=time.time() - 86400)
    fp.scan(["~/Papers/g/gauge.tex"])
    pid = client.get("/api/v1/projects", headers=h).json()["projects"][0]["id"]
    vid = client.get(f"/api/v1/projects/{pid}", headers=h).json()["project"]["main_version_id"]

    def save(text: str, sha: str, **extra: Any) -> dict[str, Any]:
        r = client.put(f"/api/v1/versions/{vid}/file", headers=h, json={"path": "gauge.tex", "text": text, "base_sha": sha, **extra})
        assert r.status_code == 200, r.text
        return r.json()

    def moments() -> list[tuple[str, str]]:
        got = client.get(f"/api/v1/projects/{pid}/timeline", headers=h).json()["moments"]
        return [(m["title"], m["key"]) for m in got if m["type"] == "state"]

    def saves() -> list[dict[str, Any]]:
        return [a for a in client.get("/api/v1/activity", headers=h).json()["activity"] if a["action"] == "file.save"]

    sha = client.get(f"/api/v1/versions/{vid}/file?path=gauge.tex", headers=h).json()["sha"]
    one = save(start.replace("pier", "old pier"), sha)
    two = save(start.replace("pier", "old stone pier"), one["sha"])
    three = save(start.replace("pier", "old stone pier at dusk"), two["sha"])
    assert one["state_key"] == two["state_key"] == three["state_key"]
    assert [t for t, _ in moments()] == ["Edited", "Before editing here"]
    assert len(saves()) == 1 and saves()[0]["detail"]["added"] == 4
    assert save(start.replace("pier", "old stone pier at dusk"), three["sha"])["state_key"] == three["state_key"]  # no change, no entry

    four = save(start.replace("pier", "wall"), three["sha"], message="Use the wall")        # a named save stands alone
    assert len(saves()) == 2 and four["state_key"] != three["state_key"]
    assert client.post(f"/api/v1/activity/{saves()[0]['id']}/undo", headers=h, json={}).status_code == 200
    assert client.post(f"/api/v1/activity/{saves()[1]['id']}/undo", headers=h, json={}).status_code == 200
    assert fp.fs["~/Papers/g/gauge.tex"].decode() == start


def test_every_change_has_words_for_people() -> None:
    """Whatever the code logs as an action has a plain name in the apps."""
    import re
    from pathlib import Path

    import texloft_server
    from texloft_server.store.activity import WORDS

    found = {"project.merge", "project.accept", "clean", "undo"}
    for f in Path(texloft_server.__file__).parent.rglob("*.py"):
        for call in re.findall(r"activity\.log\((.{0,160})", f.read_text(), re.S):
            found |= set(re.findall(r'"((?:file|project|shelf|link|computer|suggestion|version|trash|pdf)\.[a-z]+)"', call.split('{"')[0]))
        found |= set(re.findall(r'actor, "(project\.(?:create|import))"\)', f.read_text()))
    assert len(found) > 20 and found <= set(WORDS), found - set(WORDS)


def test_a_command_lost_with_its_connection_is_sent_again():
    import asyncio

    from texloft_server.hub import Hub

    async def go():
        hub = Hub()
        dead = asyncio.create_task(hub.poll(1, 5))          # the press that is about to be killed
        await asyncio.sleep(0.05)
        hub.hello(1)                                        # its replacement
        live = asyncio.create_task(hub.poll(1, 5))
        await asyncio.sleep(0.05)
        fut = hub.send(1, "scan", {})
        assert await dead == []
        got = await live
        assert [c["type"] for c in got] == ["scan"]
        hub.hello(1)                                        # it never answered: the connection dropped again
        assert await hub.poll(1, 0) == got
        assert hub.resolve(1, got[0]["id"], True, {"ok": 1}) and fut.result(0).data == {"ok": 1}
        hub.hello(1)
        assert await hub.poll(1, 0) == []                   # answered, so never again
    asyncio.run(go())
