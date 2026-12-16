"""Demo integration test: runs `setup_demo`, real `demo_docs.write_demo()` and real `Press.scan()` in-process
over TestClient (no network, no TeX required) and verifies grouping, shelves, sharing and member isolation."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from texloft_server.app import create_app
from texloft_server.config import Settings
from texloft_server.demo import (
    DEMO_MEMBER_EMAIL,
    DEMO_OWNER_EMAIL,
    DEMO_PASSWORD,
    _decorate_owner_library,
    setup_demo,
)
from texloft_server.tex.press import Press


def test_demo_setup_with_real_press_no_tex(tmp_path: Path) -> None:
    work = tmp_path / "demo"
    settings = Settings(data=work / "data", ai=True, demo_ai="fake", run_background=False)
    app = create_app(settings)
    core = app.state.core
    info = setup_demo(core, work / "home")

    with TestClient(app) as client:
        # Custom transport routing Press HTTP calls directly into FastAPI TestClient
        def transport(method: str, url: str, data: bytes | None, headers: dict[str, str], timeout: float):
            path = url.split("://", 1)[1].split("/", 1)[1]
            r = client.request(method, "/" + path, content=data, headers=headers)
            return r.status_code, dict(r.headers), r.content

        press = Press(
            "http://testserver",
            info["press_token"],
            home=str(work / "home"),
            state_dir=str(work / "press-state"),
            transport=transport,
        )
        press.hello()
        press.scan("first")
        assert core.updater.wait(30)
        _decorate_owner_library(core, info["owner"]["id"], DEMO_MEMBER_EMAIL)
        assert core.updater.wait(15)

        # Owner logs in
        ro = client.post("/api/v1/auth/login", json={"email": DEMO_OWNER_EMAIL, "password": DEMO_PASSWORD})
        assert ro.status_code == 200
        ho = {"Authorization": f"Bearer {ro.json()['token']}"}
        client.cookies.clear()

        # Computers: Studio desk (online) + Old laptop (offline)
        comps = client.get("/api/v1/computers", headers=ho).json()["computers"]
        by_name = {c["name"]: c for c in comps}
        assert "Studio desk" in by_name and by_name["Studio desk"]["online"] is True
        assert "Old laptop" in by_name and by_name["Old laptop"]["online"] is False

        # Projects grouped properly (tides drafts grouped together, cheat-sheets as variants, etc.)
        projs = client.get("/api/v1/projects", headers=ho).json()["projects"]
        assert len(projs) >= 10
        tides = next(p for p in projs if "tides.tex" in (p["path"] or ""))
        assert tides["versions_count"] >= 5
        assert tides["status"] == "review"
        assert tides["deadline"] is not None
        assert tides["shared_with"] == 1

        # Shelves populated
        shelves = client.get("/api/v1/shelves", headers=ho).json()["shelves"]
        assert {s["name"] for s in shelves} >= {"Active papers", "Thesis", "Teaching", "Archive"}

        # Member (Ines) sees ONLY her own library + the 1 shared project, never Maren's private ones
        rm = client.post("/api/v1/auth/login", json={"email": DEMO_MEMBER_EMAIL, "password": DEMO_PASSWORD})
        assert rm.status_code == 200
        hm = {"Authorization": f"Bearer {rm.json()['token']}"}
        client.cookies.clear()

        ines_projs = client.get("/api/v1/projects", headers=hm).json()["projects"]
        own_ines = [p for p in ines_projs if p["role"] == "owner"]
        shared_ines = [p for p in ines_projs if p["role"] != "owner"]
        assert len(own_ines) == 2
        assert len(shared_ines) == 1
        assert shared_ines[0]["id"] == tides["id"]

        # Maren's thesis is 404 for Ines
        thesis = next(p for p in projs if "thesis.tex" in (p["path"] or ""))
        assert client.get(f"/api/v1/projects/{thesis['id']}", headers=hm).status_code == 404
