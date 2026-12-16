"""What other people can reach: editors, guests on a lent computer, share links, limits, and what the press may claim."""

from __future__ import annotations

import gzip
import json
import time
from typing import Any

from conftest import SAMPLE_PDF, make_png

from texloft_server.blobs import sha256

DOC = "\\documentclass{article}\n\\title{%s}\n\\begin{document}\n%s\n\\end{document}\n"


def _h(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}"}


def _project(client, h, part: str) -> dict[str, Any]:
    ps = client.get("/api/v1/projects?parts=1", headers=h).json()["projects"]
    return next(p for p in ps if part in (p["path"] or ""))


def _done(client, h, bid: int) -> dict[str, Any]:
    for _ in range(200):
        b = client.get(f"/api/v1/builds/{bid}", headers=h).json()["build"]
        if b["status"] not in ("queued", "running"):
            return b
        time.sleep(0.02)
    raise AssertionError("build did not finish")


def _share(client, h, pid: int, email: str, role: str):
    return client.post(f"/api/v1/projects/{pid}/shares", headers=h, json={"email": email, "role": role})


def test_editor_builds_see_only_what_was_there_when_shared(env: dict[str, Any]) -> None:
    client = env["client"]
    t1, _ = env["make_user"]("maya@example.com")
    t2, _ = env["invite_user"](t1, "leo@example.com")
    h1, h2 = _h(t1), _h(t2)
    fp = env["add_press"](t1)
    fp.put_file("~/Papers/tide/main.tex", DOC % ("Tide", "\\input{../macros.tex}\nText."))
    fp.put_file("~/Papers/macros.tex", "\\newcommand{\\tide}{T}\n")
    fp.put_file("~/Papers/private.tex", "private words\n")
    fp.scan(["~/Papers/tide/main.tex"])
    p = _project(client, h1, "tide")
    vid = p["main_version_id"]

    _done(client, h1, client.post(f"/api/v1/versions/{vid}/build", headers=h1, json={}).json()["build"]["id"])
    assert [c for c in fp.commands if c["type"] == "build"][-1]["args"]["only"] is None

    assert _share(client, h1, p["id"], "leo@example.com", "editor").status_code == 200
    _done(client, h2, client.post(f"/api/v1/versions/{vid}/build", headers=h2, json={}).json()["build"]["id"])
    assert [c for c in fp.commands if c["type"] == "build"][-1]["args"]["only"] == ["~/Papers/macros.tex"]

    # The editor adds an \input of another outside file: the list doesn't grow, even after a scan and re-sharing.
    cur = client.get(f"/api/v1/versions/{vid}/file?path=main.tex", headers=h2).json()
    r = client.put(f"/api/v1/versions/{vid}/file", headers=h2, json={
        "path": "main.tex", "text": DOC % ("Tide", "\\input{../macros.tex}\\input{../private.tex}"), "base_sha": cur["sha"]})
    assert r.status_code == 200, r.text
    fp.scan(["~/Papers/tide/main.tex"])
    _share(client, h1, p["id"], "leo@example.com", "editor")
    _done(client, h2, client.post(f"/api/v1/versions/{vid}/build", headers=h2, json={}).json()["build"]["id"])
    assert [c for c in fp.commands if c["type"] == "build"][-1]["args"]["only"] == ["~/Papers/macros.tex"]

    # The document's questions and outline don't show an editor the outside text either.
    got = client.post("/api/v1/ai/ask", headers=h2, json={"project_id": p["id"], "question": "private words?"})
    assert got.status_code == 200, got.text
    assert "private words" not in json.dumps(got.json().get("sources") or got.json().get("places") or [])
    assert all("../" not in json.dumps(s) for s in got.json().get("sources") or [])


def test_loose_documents_cannot_be_edited_by_others(env: dict[str, Any]) -> None:
    client = env["client"]
    t1, _ = env["make_user"]("maya@example.com")
    t2, _ = env["invite_user"](t1, "leo@example.com")
    h1, h2 = _h(t1), _h(t2)
    fp = env["add_press"](t1, roots=["~", "~/Papers"])
    fp.put_file("~/Downloads/loose.tex", DOC % ("Loose sheet", "Alpha beta gamma."))
    fp.put_file("~/Papers/rooted.tex", DOC % ("Rooted sheet", "Delta epsilon zeta."))
    fp.scan(["~/Downloads/loose.tex", "~/Papers/rooted.tex"])
    for part in ("loose", "rooted"):
        p = _project(client, h1, part)
        r = _share(client, h1, p["id"], "leo@example.com", "editor")
        assert r.status_code == 422 and "loose" in r.json()["detail"]
        assert _share(client, h1, p["id"], "leo@example.com", "viewer").status_code == 200
    # A loose version that lands in a project which already has an editor stays the owner's to edit.
    p = _project(client, h1, "loose")
    env["core"].db.x("UPDATE shares SET role='editor' WHERE project_id=?", (p["id"],))
    r = client.put(f"/api/v1/versions/{p['main_version_id']}/file", headers=h2,
                   json={"path": "x.tex", "text": "x", "base_sha": None, "create": True})
    assert r.status_code == 403
    assert client.get(f"/api/v1/versions/{p['main_version_id']}", headers=h2).status_code == 200


def test_links_and_found_files_are_the_owners(env: dict[str, Any]) -> None:
    client = env["client"]
    t1, _ = env["make_user"]("maya@example.com")
    t2, _ = env["invite_user"](t1, "leo@example.com")
    h1, h2 = _h(t1), _h(t2)
    fp = env["add_press"](t1)
    fp.put_file("~/Papers/reef/main.tex", DOC % ("Reef", "\\includegraphics{map.png}"))
    fp.scan(["~/Papers/reef/main.tex"], pdfs={"~/Papers/reef/main.tex": SAMPLE_PDF})
    core = env["core"]
    p = _project(client, h1, "reef")
    vid = p["main_version_id"]
    files = json.loads(core.db.val("SELECT files FROM versions WHERE id=?", (vid,)))
    for f in files:
        if f["state"] == "missing":
            f["found"] = ["~/Private/map.png"]
    core.db.x("UPDATE versions SET files=? WHERE id=?", (json.dumps(files), vid))
    _share(client, h1, p["id"], "leo@example.com", "editor")
    assert "~/Private/map.png" in client.get(f"/api/v1/versions/{vid}/files", headers=h1).text
    assert "~/Private/map.png" not in client.get(f"/api/v1/versions/{vid}/files", headers=h2).text
    assert client.post(f"/api/v1/versions/{vid}/share", headers=h2, json={}).status_code == 403
    assert client.post(f"/api/v1/versions/{vid}/share", headers=h1, json={}).status_code == 200


def test_a_press_speaks_only_for_accounts_that_keep_projects_there(env: dict[str, Any]) -> None:
    client, core = env["client"], env["core"]
    t1, _ = env["make_user"]("maya@example.com")
    t2, u2 = env["invite_user"](t1, "leo@example.com")
    h1, h2 = _h(t1), _h(t2)
    fp = env["add_press"](t1)
    fp.put_file("~/Papers/planted/main.tex", DOC % ("Planted", "x"))
    fp.scan(["~/Papers/planted/main.tex"], user=u2["id"])
    assert client.get("/api/v1/projects", headers=h2).json()["projects"] == []
    assert client.get("/api/v1/projects", headers=h1).json()["projects"] == []

    # Lent: Leo makes a project there, and from then on it is his and his alone.
    assert client.patch(f"/api/v1/computers/{fp.cid}", headers=h1, json={"lent": True}).status_code == 200
    made = client.post("/api/v1/projects", headers=h2, json={"title": "Leo's notes", "computer_id": fp.cid, "template_id": "article"})
    assert made.status_code == 200, made.text
    guest = next(x for x in fp.fs if "/guests/" in x and x.endswith(".tex"))
    fp.scan([guest], user=u2["id"])
    mine = client.get("/api/v1/projects", headers=h2).json()["projects"]
    assert len(mine) == 1
    assert client.get(f"/api/v1/projects/{mine[0]['id']}", headers=h1).status_code == 404

    # Not lent any more: readable, not writable, not buildable.
    assert client.patch(f"/api/v1/computers/{fp.cid}", headers=h1, json={"lent": False}).status_code == 200
    vid = mine[0]["main_version_id"]
    got = client.get(f"/api/v1/versions/{vid}/file?path={guest.rsplit('/', 1)[1]}", headers=h2)
    assert got.status_code == 200
    for r in (client.put(f"/api/v1/versions/{vid}/file", headers=h2,
                         json={"path": guest.rsplit("/", 1)[1], "text": "x", "base_sha": got.json()["sha"]}),
              client.post(f"/api/v1/versions/{vid}/build", headers=h2, json={})):
        assert r.status_code == 423 and r.json()["code"] == "not_lent", r.text
    assert core.db.val("SELECT COUNT(*) FROM versions WHERE user_id=?", (u2["id"],)) == 1


def test_quota_keeps_new_content_on_the_computer(env: dict[str, Any]) -> None:
    client, core = env["client"], env["core"]
    t1, _ = env["make_user"]("maya@example.com")
    t2, u2 = env["invite_user"](t1, "leo@example.com")
    h1, h2 = _h(t1), _h(t2)
    fp = env["add_press"](t2, "Leo's laptop")
    fp.put_file("~/a/main.tex", DOC % ("Big", "words " * 250_000))
    fp.scan(["~/a/main.tex"])
    assert client.patch(f"/api/v1/admin/people/{u2['id']}", headers=h1, json={"quota_mb": 1}).status_code == 200
    core._used.clear()
    late = DOC % ("Late", "A second paper, quite different, about kelp.")
    fp.put_file("~/b/main.tex", late)
    r = client.post("/api/v1/press/scans", headers=fp.headers, json={"trigger": "button"}).json()
    f = {"path": "main.tex", "abs": "~/b/main.tex", "kind": "root", "state": "used", "size": len(late), "mtime": 1.0,
         "sha": sha256(late.encode()), "used_by": []}
    got = client.post(f"/api/v1/press/scans/{r['scan_id']}/batch", headers=fp.headers, json={"versions": [
        {"path": "~/b/main.tex", "dir": "~/b", "root": "main.tex", "mtime": 1.0, "closure_sha": "b" * 64, "files": [f]}]}).json()
    assert f["sha"] in got["need_blobs"]
    put = client.put(f"/api/v1/press/blobs/{f['sha']}", headers=fp.headers, content=late.encode())
    assert put.status_code == 422 and "storage limit" in put.json()["detail"]
    client.post(f"/api/v1/press/scans/{r['scan_id']}/finish", headers=fp.headers, json={"status": "done"})
    assert core.updater.wait(15)
    # It's in the library all the same, and opens from the computer while that is on.
    p = _project(client, h2, "/b")
    t = client.get(f"/api/v1/versions/{p['main_version_id']}/file?path=main.tex", headers=h2).json()
    assert t["live"] is True and "kelp" in t["text"]


def test_automatic_cleaning_is_listed_and_can_be_undone(env: dict[str, Any]) -> None:
    client = env["client"]
    t1, _ = env["make_user"]("maya@example.com")
    h1 = _h(t1)
    fp = env["add_press"](t1)
    fp.put_file("~/Papers/kelp/main.tex", DOC % ("Kelp", "x"))
    fp.scan(["~/Papers/kelp/main.tex"], leftovers=[{"path": "~/Papers/kelp/main.aux", "size": 9, "mtime": 1.0, "ext": "aux", "stem": "main"}])
    fp.trash["auto1"] = [("~/Papers/kelp/main.aux", b"leftovers")]
    e = {"id": "auto1", "at": time.time(), "files": 1, "bytes": 9, "reason": "daily", "paths": ["~/Papers/kelp/main.aux"],
         "expires_at": time.time() + 9e5, "kind": "leftovers"}
    for _ in range(2):      # telling twice doesn't list it twice
        assert client.post("/api/v1/press/cleaned", headers=fp.headers, json={"entries": [e]}).status_code == 200
    trash = client.get("/api/v1/trash", headers=h1).json()
    rows = trash.get("entries") or trash.get("items") or trash.get("trash")
    assert len(rows) == 1 and rows[0]["files"] == 1
    assert client.get("/api/v1/leftovers", headers=h1).json()["totals"]["files"] == 0
    act = next(a for a in client.get("/api/v1/activity", headers=h1).json()["activity"] if a["action"] == "clean")
    assert client.post(f"/api/v1/activity/{act['id']}/undo", headers=h1, json={}).status_code == 200
    assert "~/Papers/kelp/main.aux" in fp.fs


def test_drawings_and_templates_stay_out_of_the_way(env: dict[str, Any]) -> None:
    client = env["client"]
    t1, _ = env["make_user"]("maya@example.com")
    h1 = _h(t1)
    fp = env["add_press"](t1)
    fp.put_file("~/Papers/flow/main.tex", "\\documentclass{article}\n\\title{Flow}\n\\begin{document}\n"
                                          "\\includegraphics{fig/pipe.pdf}\nA paper about flow in pipes.\n\\end{document}\n")
    fp.put_file("~/Papers/flow/fig/pipe.tex", "\\documentclass[tikz]{standalone}\n\\begin{document}\n"
                                              "\\begin{tikzpicture}\\draw (0,0)--(1,1);\\end{tikzpicture}\n\\end{document}\n")
    fp.put_file("~/Papers/flow/fig/pipe.pdf", SAMPLE_PDF)
    fp.scan(["~/Papers/flow/main.tex", "~/Papers/flow/fig/pipe.tex"])
    seen = client.get("/api/v1/projects", headers=h1).json()["projects"]
    assert [p["title"] for p in seen] == ["Flow"]
    part = _project(client, h1, "fig")
    assert part["kind"] == "figure" and part["part_of"] == {"project_id": seen[0]["id"], "title": "Flow"}
    assert client.get("/api/v1/home", headers=h1).json()["counts"]["projects"] == 1
    # A drawing has nothing to read, so no model is asked to describe it.
    env["core"].ai.summarize(part["id"])
    assert client.get(f"/api/v1/projects/{part['id']}", headers=h1).json()["project"]["summary"] is None
    r = client.post(f"/api/v1/projects/{part['id']}/summarize", headers=h1, json={})
    assert r.status_code == 422 and "too little text" in r.text
    client.patch(f"/api/v1/projects/{seen[0]['id']}", headers=h1, json={"kind": "template"})
    got = client.get("/api/v1/projects", headers=h1).json()
    assert got["projects"] == [] and got["facets"]["kinds"]["template"] == 1
    assert len(client.get("/api/v1/projects?kind=template", headers=h1).json()["projects"]) == 1


def test_stored_pictures_cannot_run_scripts(env: dict[str, Any]) -> None:
    client = env["client"]
    t1, _ = env["make_user"]("maya@example.com")
    h1 = _h(t1)
    fp = env["add_press"](t1)
    fp.put_file("~/Papers/svg/main.tex", DOC % ("Svg", "x"))
    fp.put_file("~/Papers/svg/evil.svg", "<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>")
    fp.put_file("~/Papers/svg/ok.png", make_png())
    fp.scan(["~/Papers/svg/main.tex"])
    vid = _project(client, h1, "svg")["main_version_id"]
    r = client.get(f"/api/v1/versions/{vid}/raw?path=evil.svg", headers=h1)
    assert r.status_code == 200 and "sandbox" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"
    sha = sha256(make_png())
    bad = client.put(f"/api/v1/press/thumbs/{sha}?kind=figure", headers={**fp.headers, "Content-Type": "text/html"}, content=b"<script>")
    assert bad.status_code == 422


def test_saving_without_the_old_hash_never_overwrites_blind(env: dict[str, Any]) -> None:
    client = env["client"]
    t1, _ = env["make_user"]("maya@example.com")
    h1 = _h(t1)
    fp = env["add_press"](t1)
    fp.put_file("~/Papers/blind/main.tex", DOC % ("Blind", "one"))
    fp.scan(["~/Papers/blind/main.tex"])
    vid = _project(client, h1, "blind")["main_version_id"]
    fp.put_file("~/Papers/blind/main.tex", DOC % ("Blind", "two, typed on the computer itself"))
    r = client.put(f"/api/v1/versions/{vid}/file", headers=h1, json={"path": "main.tex", "text": "three", "base_sha": None})
    assert r.status_code == 409 and "two, typed" in r.json()["text"]
    assert b"two, typed" in fp.fs["~/Papers/blind/main.tex"]


def test_size_caps_hold_without_a_content_length(env: dict[str, Any]) -> None:
    client = env["client"]
    t1, _ = env["make_user"]("maya@example.com")

    def chunks():
        for _ in range(40):
            yield b" " * (1 << 20)

    r = client.post("/api/v1/shelves", headers={**_h(t1), "Content-Type": "application/json"}, content=chunks())
    assert r.status_code == 413
    fp = env["add_press"](t1)
    bomb = gzip.compress(b" " * (300 << 20), 1)
    r = client.post("/api/v1/press/changed", headers={**fp.headers, "Content-Encoding": "gzip", "Content-Type": "application/json"}, content=bomb)
    assert r.status_code == 422


def test_a_finished_build_has_its_pdf_and_a_late_one_is_announced(env: dict[str, Any], monkeypatch) -> None:
    client, core = env["client"], env["core"]
    t1, _ = env["make_user"]("maya@example.com")
    h1 = _h(t1)
    fp = env["add_press"](t1)
    fp.put_file("~/Papers/late/main.tex", DOC % ("Late", "x"))
    fp.scan(["~/Papers/late/main.tex"])
    vid = _project(client, h1, "late")["main_version_id"]
    seen: list[tuple[str, bool]] = []
    publish = core.bus.publish

    def spy(uids, ev):
        if str(ev.get("type", "")).startswith("build.finished"):
            seen.append((ev["build"]["status"], bool(ev["build"]["pdf_url"])))
        return publish(uids, ev)

    monkeypatch.setattr(core.bus, "publish", spy)
    _done(client, h1, client.post(f"/api/v1/versions/{vid}/build", headers=h1, json={}).json()["build"]["id"])
    assert seen == [("ok", True)]
    fp.late_pdf = True
    bid = client.post(f"/api/v1/versions/{vid}/build", headers=h1, json={}).json()["build"]["id"]
    for _ in range(100):
        if len(seen) == 3:
            break
        time.sleep(0.02)
    assert seen[1:] == [("ok", False), ("ok", True)]
    assert client.get(f"/api/v1/builds/{bid}", headers=h1).json()["build"]["pdf_url"]


def test_a_replaced_pdf_shows_in_the_trash_of_its_project(env: dict[str, Any]) -> None:
    client = env["client"]
    t1, _ = env["make_user"]("maya@example.com")
    h1 = _h(t1)
    fp = env["add_press"](t1)
    fp.put_file("~/Papers/sent/main.tex", DOC % ("Sent", "x"))
    fp.scan(["~/Papers/sent/main.tex"])
    fp.trash["p1"] = [("~/Papers/sent/main (2026-03-04).pdf", b"%PDF old")]
    client.post("/api/v1/press/cleaned", headers=fp.headers, json={"entries": [
        {"id": "p1", "at": time.time(), "files": 1, "bytes": 8, "reason": "replaced", "kind": "pdf", "paths": ["~/Papers/sent/main.pdf"]}]})
    e = client.get("/api/v1/trash", headers=h1).json()["entries"][0]
    assert (e["kind"], e["reason"], e["project_id"]) == ("pdf", "replaced", _project(client, h1, "sent")["id"])
    a = client.get("/api/v1/activity", headers=h1).json()["activity"][0]
    assert a["action"] == "pdf.replace" and a["can_undo"] is True
    assert client.post(f"/api/v1/trash/{e['id']}/restore", headers=h1, json={}).json()["restored"] == 1
    assert client.get("/api/v1/trash", headers=h1).json()["entries"] == []
