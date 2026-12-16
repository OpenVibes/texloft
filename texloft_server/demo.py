"""Demo server: `texloft demo --port 8951`.

Creates two accounts (demo@example.com / demo-password-1 as owner, ines@example.com / demo-password-1 as member),
writes `demo_docs.write_demo()` into a temporary home, starts a real in-process `Press` ("Studio desk") on it,
adds a second offline computer ("Old laptop") with stored projects, populates Ines's own library, shares one
project between them, decorates shelves/statuses/deadlines/tags/notes, and (when TeX is installed) compiles the
documents in the background with a content-keyed cache under `~/.cache/texloft-demo/`.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import shutil
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from . import demo_docs
from .blobs import sha256
from .config import Settings
from .core import Core
from .db import Actor, jdump, jload
from .tex import parse
from .tex.press import Press

DEMO_OWNER_EMAIL = "demo@example.com"
DEMO_MEMBER_EMAIL = "ines@example.com"
DEMO_PASSWORD = "demo-password-1"


def _cache_dir() -> Path:
    for p in (Path.home() / ".cache" / "texloft-demo", Path(tempfile.gettempdir()) / "texloft-demo-cache"):
        try:
            p.mkdir(parents=True, exist_ok=True)
            return p
        except OSError:
            continue
    return Path(tempfile.gettempdir())


def _demo_ai_mode() -> str:
    raw = os.environ.get("TEXLOFT_DEMO_AI", "fake").strip().lower()
    return raw if raw in ("off", "fake", "real") else "fake"


def _seed_offline_project(core: Core, cid: int, uid: int, abs_root: str, tex: str, days_ago: float) -> None:
    now = time.time() - days_ago * 86400.0
    data = tex.encode("utf-8")
    h = core.blobs.put(data, "source")
    dir_, root = abs_root.rsplit("/", 1)
    files = [{"path": root, "abs": abs_root, "kind": "root", "size": len(data), "mtime": now, "sha": h,
              "state": "used", "used_by": []}]
    c = core.db.one("SELECT * FROM computers WHERE id=?", (cid,))
    if not c:
        return
    core.ingest.upsert(c, [{
        "path": abs_root, "dir": dir_, "root": root, "mtime": now,
        "closure_sha": hashlib.sha256(f"{root}:{h}".encode()).hexdigest(),
        "files": files, "pdf": None, "git": None, "texroot_by": "class",
    }])


def _seed_old_laptop(core: Core, uid: int) -> int:
    lib = core.lib(uid)
    c, _ = core.add_computer(lib, Actor("Demo", "cli", uid), "Old laptop", "mac", ["~/Papers", "~/Notes"])
    cid = c["id"]
    core.db.x("UPDATE computers SET press_version=?, last_seen=? WHERE id=?",
              ("0.1.0", time.time() - 14 * 86400, cid))
    _seed_offline_project(
        core, cid, uid, "~/Papers/estuary-notes/estuary_model.tex",
        "\\documentclass{article}\n"
        "\\title{Salt-Wedge Mixing in Stratified Fjords}\n"
        "\\author{Maren Solberg}\n"
        "\\begin{document}\n\\maketitle\n"
        "\\begin{abstract}A one-dimensional two-layer box model for winter stratification in narrow northern fjords.\\end{abstract}\n"
        "\\section{Governing Balance}\n"
        "Freshwater runoff enters at the head while dense coastal water intrudes along the sill.\n"
        "\\section{Sensitivity to Wind}\n"
        "Down-fjord gales deepen the pycnocline by three to five metres over a single tidal cycle.\n"
        "\\end{document}\n",
        days_ago=19,
    )
    _seed_offline_project(
        core, cid, uid, "~/Notes/field-checklist/mooring_checklist.tex",
        "\\documentclass{article}\n"
        "\\title{Autumn Mooring Deployment Checklist}\n"
        "\\author{Maren Solberg}\n"
        "\\begin{document}\n\\maketitle\n"
        "\\section{Deck Preparation}\n"
        "Verify acoustic release battery voltage, pressure-case O-rings and anchor weight shackles before sailing.\n"
        "\\section{Recovery Log}\n"
        "Record UTC splash time, GPS coordinates and bottom depth from the ship echosounder.\n"
        "\\end{document}\n",
        days_ago=34,
    )
    return cid


def _seed_ines_library(core: Core, ines_id: int) -> None:
    lib = core.lib(ines_id)
    c, _ = core.add_computer(lib, Actor("Ines", "cli", ines_id), "Ines laptop", "linux", ["~/Research"])
    cid = c["id"]
    core.db.x("UPDATE computers SET press_version=?, last_seen=? WHERE id=?",
              ("0.1.0", time.time() - 3 * 86400, cid))
    _seed_offline_project(
        core, cid, ines_id, "~/Research/kelp-acoustics/kelp_backscatter.tex",
        "\\documentclass{article}\n"
        "\\title{Acoustic Backscatter from Subtidal Kelp Canopies}\n"
        "\\author{Ines Lindholm}\n"
        "\\begin{document}\n\\maketitle\n"
        "\\begin{abstract}Multi-frequency sonar measurements separate kelp gas bladders from rocky seabed returns.\\end{abstract}\n"
        "\\section{Survey Transects}\n"
        "Twelve coastal transects were surveyed at 120 kHz and 200 kHz during slack water.\n"
        "\\section{Canopy Height Estimates}\n"
        "Echo-envelope thresholds match diver quadrat measurements within 0.25 metres.\n"
        "\\end{document}\n",
        days_ago=5,
    )
    _seed_offline_project(
        core, cid, ines_id, "~/Research/methods-note/sonar_calibration.tex",
        "\\documentclass{article}\n"
        "\\title{Sphere Calibration Procedure for Split-Beam Sonar}\n"
        "\\author{Ines Lindholm}\n"
        "\\begin{document}\n\\maketitle\n"
        "\\section{Target Suspension}\n"
        "Suspend the 38.1 mm tungsten-carbide reference sphere 6 metres below the transducer face.\n"
        "\\end{document}\n",
        days_ago=12,
    )
    core.updater.run(ines_id)
    projs = core.db.q("SELECT id FROM projects WHERE user_id=? ORDER BY id", (ines_id,))
    if projs:
        core.projects.update(lib, projs[0]["id"], {
            "status": "drafting",
            "deadline": (dt.date.today() + dt.timedelta(days=24)).isoformat(),
            "tags": ["acoustics", "kelp"],
            "starred": True,
        }, Actor("Ines", "cli", ines_id), log=False)


def _decorate_owner_library(core: Core, owner_id: int, member_email: str) -> None:
    lib = core.lib(owner_id)
    actor = Actor("Maren Solberg", "cli", owner_id)
    today = dt.date.today()

    shelves = {}
    for name, color in (
        ("Active papers", "#9ADCF0"),
        ("Thesis", "#7FD69A"),
        ("Teaching", "#E9C46A"),
        ("Archive", "#8C979F"),
    ):
        shelves[name] = core.projects.add_shelf(lib, {"name": name, "color": color}, actor)["id"]

    projs = core.db.q("SELECT * FROM projects WHERE user_id=?", (owner_id,))
    shared_done = False

    for p in projs:
        mv = core.db.one("SELECT * FROM versions WHERE id=?", (p["main_version_id"] or 0,))
        path = (mv["path"] if mv else "").lower()
        updates: dict[str, Any] = {}
        if "tides.tex" in path and "slides" not in path:
            updates = {
                "status": "review",
                "deadline": (today + dt.timedelta(days=11)).isoformat(),
                "venue": "Journal of Coastal Fluid Mechanics",
                "page_limit": 12,
                "tags": ["kaldvik", "tides", "harbour"],
                "starred": True,
                "shelf_ids": [shelves["Active papers"]],
                "note": "Reviewer 2 asked for a clearer explanation of the entrance-channel drag coefficient before camera-ready.",
            }
            if not shared_done:
                core.projects.share(lib, p["id"], member_email, "editor", actor)
                shared_done = True
        elif "thesis.tex" in path:
            updates = {
                "status": "drafting",
                "deadline": (today + dt.timedelta(days=48)).isoformat(),
                "venue": "Nordic Maritime University",
                "tags": ["thesis", "coastal"],
                "starred": True,
                "shelf_ids": [shelves["Thesis"]],
                "note": "Chapter 4 figures updated; still polishing Appendix A calibration table.",
            }
        elif "tides_slides" in path:
            updates = {
                "status": "drafting",
                "deadline": (today + dt.timedelta(days=18)).isoformat(),
                "venue": "Nordic Oceanography Workshop",
                "tags": ["talk", "kaldvik"],
                "shelf_ids": [shelves["Active papers"]],
            }
        elif "proposal" in path:
            updates = {
                "status": "submitted",
                "deadline": (today + dt.timedelta(days=30)).isoformat(),
                "venue": "North Sea Research Council",
                "page_limit": 8,
                "tags": ["grant", "sensors"],
                "shelf_ids": [shelves["Active papers"]],
            }
        elif "buoy_telemetry" in path:
            updates = {
                "status": "drafting",
                "deadline": (today + dt.timedelta(days=21)).isoformat(),
                "tags": ["telemetry", "buoys"],
                "shelf_ids": [shelves["Active papers"]],
            }
        elif "lecture04" in path or "flume_lab" in path:
            updates = {
                "status": "published",
                "tags": ["course", "fluids"],
                "shelf_ids": [shelves["Teaching"]],
            }
        elif "cheat-sheet" in path:
            updates = {
                "status": "accepted",
                "tags": ["reference", "latex"],
                "shelf_ids": [shelves["Teaching"]],
            }
        elif "estuary_model" in path or "mooring_checklist" in path:
            updates = {
                "status": "archived",
                "tags": ["old-laptop"],
                "shelf_ids": [shelves["Archive"]],
            }
        elif "solberg_cv" in path or "cover_letter" in path:
            updates = {"status": "drafting", "tags": ["personal"]}
        if updates:
            core.projects.update(lib, p["id"], updates, actor, log=False)


def _compile_cached(core: Core, owner_id: int, stop: threading.Event) -> None:
    """Compile demo documents in the background, caching PDFs & covers by closure_sha in ~/.cache/texloft-demo/."""
    if not shutil.which("pdflatex"):
        return
    cache = _cache_dir()
    rows = core.db.q(
        "SELECT v.* FROM versions v JOIN projects p ON p.main_version_id=v.id "
        "WHERE v.user_id=? AND v.removed=0 ORDER BY v.id",
        (owner_id,),
    )
    for v in rows:
        if stop.is_set():
            return
        if not core.hub.online(v["computer_id"]):
            continue
        if "broken.tex" in (v["path"] or "").lower():
            continue
        key = v["closure_sha"] or hashlib.sha256(f"{v['id']}:{v['path']}".encode()).hexdigest()
        entry_dir = cache / key[:32]
        pdf_file = entry_dir / "out.pdf"
        meta_file = entry_dir / "meta.json"
        cov_file = entry_dir / "cover.webp"

        if pdf_file.is_file() and meta_file.is_file():
            try:
                pdf_bytes = pdf_file.read_bytes()
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
                psha = core.blobs.put(pdf_bytes, "pdf")
                core.db.x(
                    "UPDATE versions SET pdf_sha=?, pdf_at=?, pdf_pages=? WHERE id=?",
                    (psha, max(time.time(), float(v["mtime"] or 0) + 1), meta.get("pages"), v["id"]),
                )
                core.ingest.set_refs(v["id"])
                if cov_file.is_file():
                    core.blobs.put_thumb(psha, "cover", cov_file.read_bytes(), "image/webp")
                else:
                    core.covers.want(psha)
                if v["project_id"]:
                    core.updater.project_changed(v["project_id"])
                continue
            except Exception:  # noqa: BLE001
                pass

        # Real compile via the in-process press!
        try:
            b = core.builds.request(v, Actor("Demo", "press", owner_id), trigger="auto")
            fut = core.builds.done.get(b["id"])
            if fut is not None:
                fut.result(timeout=120)
            done = core.db.one("SELECT * FROM builds WHERE id=?", (b["id"],))
            if done and done["status"] == "ok" and done["pdf_sha"]:
                # Wait briefly for PDF upload
                for _ in range(50):
                    if core.blobs.has(done["pdf_sha"]):
                        break
                    time.sleep(0.1)
                pdf_bytes = core.blobs.get(done["pdf_sha"])
                if pdf_bytes:
                    entry_dir.mkdir(parents=True, exist_ok=True)
                    pdf_file.write_bytes(pdf_bytes)
                    meta_file.write_text(json.dumps({"pages": done["pages"], "engine": done["engine"]}), encoding="utf-8")
                    cov = core.blobs.thumb(done["pdf_sha"], "cover")
                    if cov:
                        cov_file.write_bytes(cov[0])
        except Exception:  # noqa: BLE001
            continue


def setup_demo(core: Core, demo_home: Path) -> dict[str, Any]:
    """Seed accounts, offline computers, and write the demo LaTeX tree to `demo_home`."""
    owner = core.auth.register(DEMO_OWNER_EMAIL, DEMO_PASSWORD, "Maren Solberg")
    raw_inv, _ = core.auth.create_invite(owner["id"], DEMO_MEMBER_EMAIL, "member", 7)
    member = core.auth.register(DEMO_MEMBER_EMAIL, DEMO_PASSWORD, "Ines Lindholm", invite=raw_inv)

    lib = core.lib(owner["id"])
    studio, press_token = core.add_computer(lib, Actor("Maren Solberg", "cli", owner["id"]), "Studio desk", "linux", ["~"])
    _seed_old_laptop(core, owner["id"])
    _seed_ines_library(core, member["id"])

    demo_home.mkdir(parents=True, exist_ok=True)
    demo_docs.write_demo(demo_home)

    return {
        "owner": owner,
        "member": member,
        "studio": studio,
        "press_token": press_token,
        "demo_home": demo_home,
    }


def run_demo(host: str = "127.0.0.1", port: int = 8951) -> int:
    """Start the demo server and an in-process Press on a temp home until interrupted."""
    import uvicorn

    from .app import create_app

    ai_mode = _demo_ai_mode()
    work = Path(tempfile.mkdtemp(prefix="texloft-demo-"))
    demo_home = work / "home"
    press_state = work / "press-state"
    stop_ev = threading.Event()
    press: Press | None = None

    settings = Settings(
        data=work / "data",
        bind=host,
        port=port,
        ai=ai_mode != "off",
        demo_ai=ai_mode,
        run_background=True,
    )
    app = create_app(settings)
    core: Core = app.state.core
    info = setup_demo(core, demo_home)

    def _boot_press() -> None:
        nonlocal press
        server_url = f"http://127.0.0.1:{port}"
        # Wait until uvicorn is accepting connections
        import urllib.request
        for _ in range(100):
            if stop_ev.is_set():
                return
            try:
                urllib.request.urlopen(f"{server_url}/api/v1/health", timeout=1).read()
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.1)
        press = Press(server_url, info["press_token"], home=str(demo_home), state_dir=str(press_state))
        press.poll_wait = 5
        press.start()
        for _ in range(100):
            if press.computer or stop_ev.is_set():
                break
            time.sleep(0.1)
        if stop_ev.is_set():
            return
        press.scan("first")
        core.updater.wait(60)
        _decorate_owner_library(core, info["owner"]["id"], DEMO_MEMBER_EMAIL)
        core.updater.wait(30)
        _compile_cached(core, info["owner"]["id"], stop_ev)

    boot = threading.Thread(target=_boot_press, name="texloft-demo-boot", daemon=True)
    boot.start()

    print(
        f"Texloft demo running at http://{host}:{port}\n"
        f"  Owner:  {DEMO_OWNER_EMAIL} / {DEMO_PASSWORD}\n"
        f"  Member: {DEMO_MEMBER_EMAIL} / {DEMO_PASSWORD}\n"
        f"  AI:     {ai_mode} (set TEXLOFT_DEMO_AI=off|fake|real)\n"
        f"  Temp:   {work}",
        flush=True,
    )
    try:
        uvicorn.run(app, host=host, port=port, proxy_headers=False, timeout_keep_alive=60)
    finally:
        stop_ev.set()
        if press is not None:
            press.stop()
        shutil.rmtree(work, ignore_errors=True)
    return 0
