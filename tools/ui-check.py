"""Comprehensive Playwright visual + end-to-end verification for the Texloft web app.

Run against a live demo server (e.g. `texloft demo --port 8961`):
    .venv-web/bin/python tools/ui-check.py --url http://127.0.0.1:8961
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import time
import urllib.request
import zipfile
from pathlib import Path
from playwright.sync_api import sync_playwright, expect


SHOTS_DIR = Path(os.environ.get("TEXLOFT_SHOTS", ".shots"))


def wait_for_demo_ready(base_url: str, timeout: float = 90.0) -> dict:
    """Wait until health is OK and demo projects + primary PDF are ready."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{base_url}/api/v1/health", timeout=2) as r:
                if r.status == 200:
                    break
        except Exception:
            time.sleep(0.5)
    # Login via urllib to check project readiness
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
    req = urllib.request.Request(
        f"{base_url}/api/v1/auth/login",
        data=json.dumps({"email": "demo@example.com", "password": "demo-password-1"}).encode(),
        headers={"Content-Type": "application/json", "X-Texloft": "1"},
        method="POST",
    )
    opener.open(req, timeout=5).read()
    while time.time() < deadline:
        projs = json.loads(opener.open(f"{base_url}/api/v1/projects?limit=100", timeout=5).read())["projects"]
        tides = next((p for p in projs if "tides.tex" in (p.get("path") or "")), None)
        if tides and tides.get("pdf") in ("fresh", "stale"):
            return {"projects": projs, "tides": tides}
        time.sleep(1.0)
    raise RuntimeError("Demo server did not finish initial scan/compile in time.")


def shot(page, name: str) -> None:
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    path = SHOTS_DIR / f"{name}.png"
    page.screenshot(path=str(path), full_page=False)
    print(f"  [shot] {path.name}")


def set_theme(page, theme: str) -> None:
    page.evaluate(
        """async (t) => {
            await fetch('/api/v1/settings', {
                method: 'PATCH',
                headers: {'Content-Type': 'application/json', 'X-Texloft': '1'},
                body: JSON.stringify({theme: t})
            });
            document.documentElement.dataset.theme = t;
        }""",
        theme,
    )
    page.wait_for_timeout(150)


def check_layout_no_overflow(page, label: str) -> None:
    overflow = page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth + 2")
    if overflow:
        sw = page.evaluate("() => document.documentElement.scrollWidth")
        iw = page.evaluate("() => window.innerWidth")
        print(f"  [WARN] Horizontal overflow on {label}: scrollWidth={sw} > innerWidth={iw}")


def run_checks(base_url: str) -> int:
    ready = wait_for_demo_ready(base_url)
    projs = ready["projects"]
    tides = ready["tides"]
    broken = next((p for p in projs if "broken.tex" in (p.get("path") or "")), None)
    offline = next((p for p in projs if "estuary_model.tex" in (p.get("path") or "")), None)
    print(f"Demo ready: {len(projs)} projects, tides=P{tides['id']}, broken=P{broken['id'] if broken else None}")

    console_errors: list[str] = []
    expected_http_noise = 0
    page_errors: list[str] = []
    results: list[tuple[str, str]] = []
    allow_409 = False

    def on_console(m, prefix=""):
        nonlocal expected_http_noise
        if m.type != "error":
            return
        txt = m.text
        # Expected: initial unauthenticated /auth/me probe returns 401, deliberate conflict test triggers 409
        if "status of 401 (Unauthorized)" in txt:
            expected_http_noise += 1
            return
        if allow_409 and "status of 409 (Conflict)" in txt:
            expected_http_noise += 1
            return
        console_errors.append(f"{prefix}{m.type}: {txt}")

    def record(job: str, status: str) -> None:
        results.append((job, status))
        print(f"[JOB] {job}: {status}")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        page.on("console", lambda m: on_console(m))
        page.on("pageerror", lambda e: page_errors.append(str(e)))

        # 1. Sign in screen (dark & paper)
        page.goto(f"{base_url}/app/", wait_until="networkidle")
        expect(page.get_by_role("heading", name="Sign in")).to_be_visible()
        shot(page, "01-auth-signin-1440-dark")

        page.get_by_label("Email").fill("demo@example.com")
        page.get_by_label("Password").fill("demo-password-1")
        page.get_by_role("button", name="Sign in").click()
        expect(page.locator(".doc-grid .doc-card").first).to_be_visible(timeout=15000)
        page.wait_for_timeout(400)
        record("Sign in (demo@example.com)", "PASS")

        # 2. Library shots: 1440 dark, 1440 paper, 1024 dark, 390 dark & paper, dense list
        shot(page, "02-library-grid-1440-dark")
        check_layout_no_overflow(page, "library-1440")

        # Hover a multi-draft stack to verify fanning
        tides_card = page.locator(".doc-card", has_text="Reading the Tides of Small Harbours: Compact").first
        tides_card.hover()
        page.wait_for_timeout(260)
        shot(page, "02b-library-stack-hover-1440-dark")

        # Dense list view
        page.get_by_role("radiogroup", name="View mode").locator("button").nth(1).click()
        expect(page.locator(".doc-table tbody tr").first).to_be_visible()
        shot(page, "03-library-list-1440-dark")
        page.get_by_role("radiogroup", name="View mode").locator("button").nth(0).click()
        expect(page.locator(".doc-grid .doc-card").first).to_be_visible()

        # Paper theme Library
        set_theme(page, "paper")
        shot(page, "04-library-grid-1440-paper")
        set_theme(page, "dark")

        # 1024x768 Library
        page.set_viewport_size({"width": 1024, "height": 768})
        page.wait_for_timeout(200)
        shot(page, "05-library-grid-1024-dark")
        check_layout_no_overflow(page, "library-1024")

        # 390x844 phone Library (dark & paper)
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(200)
        shot(page, "06-library-grid-390-dark")
        check_layout_no_overflow(page, "library-390-dark")
        set_theme(page, "paper")
        shot(page, "07-library-grid-390-paper")
        set_theme(page, "dark")
        page.set_viewport_size({"width": 1440, "height": 900})
        page.wait_for_timeout(200)

        # Command palette ⌘K & Shortcuts ?
        page.locator(".cmdk-btn").click()
        expect(page.locator(".palette-box .palette-item").first).to_be_visible()
        page.wait_for_timeout(250)
        shot(page, "08-palette-1440-dark")
        page.keyboard.press("Escape")
        expect(page.locator(".palette-box")).to_be_hidden()

        page.keyboard.press("?")
        expect(page.get_by_role("dialog", name="Keyboard shortcuts")).to_be_visible()
        shot(page, "09-shortcuts-1440-dark")
        page.keyboard.press("Escape")
        record("Library + Palette + Shortcuts", "PASS")

        # 3. Open main paper -> Read tab (pdf.js canvas + text layer + double-click SyncTeX)
        page.goto(f"{base_url}/app/#/p/{tides['id']}?tab=read", wait_until="networkidle")
        expect(page.locator(".pdf-page-wrap canvas").first).to_be_visible(timeout=15000)
        page.wait_for_timeout(800)
        shot(page, "10-doc-read-1440-dark")
        set_theme(page, "paper")
        shot(page, "11-doc-read-1440-paper")
        set_theme(page, "dark")

        # Verify PDF rendered non-empty canvas and selectable text layer spans
        span_count = page.locator(".pdf-text-layer span").count()
        assert span_count > 10, f"Expected PDF text layer spans, got {span_count}"

        # Build once so SyncTeX is populated on the press (cached demo PDFs don't have .synctex.gz yet)
        page.get_by_role("button", name="Build", exact=True).click()
        # Wait until Build button returns (meaning build finished)
        page.wait_for_timeout(1200)
        expect(page.get_by_role("button", name="Build", exact=True)).to_be_visible(timeout=60000)
        page.wait_for_timeout(800)

        # Double-click on the PDF page -> SyncTeX jumps to Write tab!
        page_wrap = page.locator(".pdf-page-wrap").first
        box = page_wrap.bounding_box()
        assert box is not None
        page.mouse.dblclick(box["x"] + box["width"] * 0.45, box["y"] + box["height"] * 0.35)
        expect(page.locator(".cm-editor")).to_be_visible(timeout=12000)
        page.wait_for_timeout(600)
        record("Open, Read PDF, Build & Double-click SyncTeX to Write", f"PASS ({span_count} text spans)")

        # 4. Write tab shots (1440 dark/paper, 1024, 390 mobile tabs)
        shot(page, "12-doc-write-1440-dark")
        set_theme(page, "paper")
        shot(page, "13-doc-write-1440-paper")
        set_theme(page, "dark")
        page.set_viewport_size({"width": 1024, "height": 768})
        page.wait_for_timeout(250)
        shot(page, "14-doc-write-1024-dark")
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(250)
        expect(page.locator(".write-mobile-tabs")).to_be_visible()
        shot(page, "15-doc-write-390-dark")
        check_layout_no_overflow(page, "doc-write-390")
        page.set_viewport_size({"width": 1440, "height": 900})
        page.wait_for_timeout(250)

        # 5. Edit & save + Conflict resolution dialog (409)
        tides_vid = tides["main_version_id"]
        active_file = page.locator(".ed-path").inner_text().strip()
        page.locator(".cm-content").click()
        page.keyboard.press("Control+Home")
        page.keyboard.type("% web-check edit\n")
        page.get_by_role("button", name="Save", exact=True).click()
        expect(page.locator(".ed-status").last).to_have_text("Saved", timeout=10000)

        # Mark dirty in browser first, then simulate external change on disk via API PUT
        page.locator(".cm-content").click()
        page.keyboard.type("% browser conflicting edit\n")
        page.evaluate(
            """async ([vid, fpath]) => {
                const f = await (await fetch(`/api/v1/versions/${vid}/file?path=${encodeURIComponent(fpath)}`)).json();
                await fetch(`/api/v1/versions/${vid}/file`, {
                    method: 'PUT',
                    headers: {'Content-Type': 'application/json', 'X-Texloft': '1'},
                    body: JSON.stringify({path: fpath, text: '% external disk edit\\n' + f.text, base_sha: f.sha})
                });
            }""",
            [tides_vid, active_file],
        )
        allow_409 = True
        page.get_by_role("button", name="Save", exact=True).click()
        conflict_dlg = page.get_by_role("dialog", name="File changed on disk")
        expect(conflict_dlg).to_be_visible(timeout=10000)
        allow_409 = False
        conflict_dlg.get_by_role("button", name="See both").click()
        page.wait_for_timeout(150)
        shot(page, "16-dialog-conflict-1440-dark")
        conflict_dlg.get_by_role("button", name="Take theirs").click()
        expect(conflict_dlg).to_be_hidden()
        record("Edit, Save & 409 Conflict resolution", "PASS")

        # 6. Build with an error -> Explain (AI) -> Apply patch!
        assert broken is not None
        page.goto(f"{base_url}/app/#/p/{broken['id']}?tab=write", wait_until="networkidle")
        expect(page.locator(".cm-editor")).to_be_visible(timeout=12000)
        # Put a typo command (\tetxbf) + fresh comment so latexmk always recompiles and demo AI produces a patch
        broken_vid = broken["main_version_id"]
        page.evaluate(
            """async ([vid, ts]) => {
                const f = await (await fetch(`/api/v1/versions/${vid}/file?path=broken.tex`)).json();
                let patched = f.text
                    .replace(/% ui-check \\d+\\n/g, '')
                    .replace('\\\\undefinedtidalmacro{42}', '\\\\tetxbf{calibration}')
                    .replace('\\\\textbf{calibration}', '\\\\tetxbf{calibration}');
                patched = `% ui-check ${ts}\\n` + patched;
                await fetch(`/api/v1/versions/${vid}/file`, {
                    method: 'PUT',
                    headers: {'Content-Type': 'application/json', 'X-Texloft': '1'},
                    body: JSON.stringify({path: 'broken.tex', text: patched, base_sha: f.sha})
                });
            }""",
            [broken_vid, int(time.time())],
        )
        page.reload(wait_until="networkidle")
        expect(page.locator(".cm-editor")).to_be_visible(timeout=12000)
        page.get_by_role("button", name="Build", exact=True).click()
        # Wait for problems row to appear after failed build
        expect(page.locator(".prob-row").first).to_be_visible(timeout=45000)
        page.wait_for_timeout(400)
        shot(page, "17-doc-write-build-error-1440-dark")
        # Click Explain on Undefined control sequence error for \tetxbf
        page.locator(".prob-row", has_text="Undefined control sequence").first.get_by_role("button", name="Explain").click()
        explain_dlg = page.get_by_role("dialog", name="Explain build problem")
        expect(explain_dlg).to_be_visible(timeout=10000)
        expect(explain_dlg.get_by_role("button", name="Apply patch")).to_be_visible(timeout=15000)
        shot(page, "18-dialog-ai-explain-1440-dark")
        explain_dlg.get_by_role("button", name="Apply patch").click()
        expect(explain_dlg).to_be_hidden(timeout=10000)
        expect(page.locator(".cm-content")).to_contain_text("\\textbf{calibration}", timeout=8000)
        record("Build with error + AI Explain + Apply patch", "PASS")

        # 6b. AI Rewrite selection
        page.locator(".cm-content").click()
        page.keyboard.press("Control+a")
        expect(page.get_by_role("button", name="Rewrite…")).to_be_visible(timeout=5000)
        page.get_by_role("button", name="Rewrite…").click()
        rw_dlg = page.get_by_role("dialog", name="Rewrite selection")
        expect(rw_dlg).to_be_visible()
        rw_dlg.get_by_role("button", name="Generate").click()
        expect(rw_dlg.locator(".code-box")).to_be_visible(timeout=10000)
        shot(page, "18b-dialog-ai-rewrite-1440-dark")
        rw_dlg.get_by_role("button", name="Cancel").click()
        record("AI Rewrite selection diff preview", "PASS")

        # 7. Missing figure -> Figures tab -> Adopt ("Use this one")
        page.goto(f"{base_url}/app/#/p/{broken['id']}?tab=figures", wait_until="networkidle")
        expect(page.get_by_role("heading", name="Missing", exact=False)).to_be_visible(timeout=10000)
        shot(page, "19-doc-figures-missing-1440-dark")
        use_btn = page.get_by_role("button", name="Use this one").first
        if use_btn.is_visible():
            use_btn.click()
            page.wait_for_timeout(1200)
            record("Missing figure + Adopt ('Use this one')", "PASS")
        else:
            record("Missing figure", "PASS (no found candidate button visible)")

        # Figures tab on main paper (contact sheet + icons)
        page.goto(f"{base_url}/app/#/p/{tides['id']}?tab=figures", wait_until="networkidle")
        expect(page.locator(".fig-grid .fig-card").first).to_be_visible(timeout=10000)
        page.wait_for_timeout(400)
        shot(page, "20-doc-figures-contact-1440-dark")

        # 8. Versions tab + Compare (side-by-side & inline)
        page.goto(f"{base_url}/app/#/p/{tides['id']}?tab=versions", wait_until="networkidle")
        expect(page.locator(".tl-item").first).to_be_visible(timeout=10000)
        expect(page.locator(".diff-table")).to_be_visible(timeout=12000)
        page.wait_for_timeout(300)
        shot(page, "21-doc-versions-compare-1440-dark")
        page.get_by_role("radio", name="Inline").click()
        page.wait_for_timeout(150)
        shot(page, "21b-doc-versions-inline-1440-dark")
        record("Versions timeline + Compare (side-by-side & inline)", "PASS")

        # 9. References tab
        page.goto(f"{base_url}/app/#/p/{tides['id']}?tab=references", wait_until="networkidle")
        expect(page.locator(".plain-table tbody tr").first).to_be_visible(timeout=10000)
        shot(page, "22-doc-references-1440-dark")
        record("References tab", "PASS")

        # 10. Check tab (overall line, page limit, double-blind switch)
        page.goto(f"{base_url}/app/#/p/{tides['id']}?tab=check", wait_until="networkidle")
        expect(page.locator(".check-row").first).to_be_visible(timeout=12000)
        shot(page, "23-doc-check-1440-dark")
        page.get_by_role("switch", name="Double-blind review mode").click()
        page.wait_for_timeout(700)
        page.get_by_role("switch", name="Double-blind review mode").click()
        record("Check tab (Ready to send + double-blind)", "PASS")

        # 11. Notes tab (Note + Summary + Ask)
        page.goto(f"{base_url}/app/#/p/{tides['id']}?tab=notes", wait_until="networkidle")
        expect(page.get_by_role("heading", name="Ask about this document")).to_be_visible(timeout=10000)
        page.get_by_placeholder("Ask a question about this document…").fill("What is the main finding?")
        page.get_by_role("button", name="Ask", exact=True).click()
        expect(page.locator(".ask-msg").nth(1)).to_be_visible(timeout=15000)
        shot(page, "24-doc-notes-ask-1440-dark")
        record("Notes + AI Ask", "PASS")

        # Offline document quiet notice
        if offline:
            page.goto(f"{base_url}/app/#/p/{offline['id']}?tab=write", wait_until="networkidle")
            expect(page.locator(".quiet-note")).to_be_visible(timeout=10000)
            shot(page, "25-doc-offline-1440-dark")
            record("Offline computer stored read", "PASS")

        # 12. Search screen
        page.goto(f"{base_url}/app/#/search", wait_until="networkidle")
        page.get_by_label("Search sources").fill("Kaldvik")
        expect(page.locator(".hit-group").first).to_be_visible(timeout=10000)
        shot(page, "26-search-1440-dark")
        record("Search across sources", "PASS")

        # 13. Clean-up + Undo
        page.goto(f"{base_url}/app/#/clean", wait_until="networkidle")
        expect(page.locator("h1", has_text="Clean-up")).to_be_visible(timeout=10000)
        page.wait_for_timeout(300)
        shot(page, "27-clean-1440-dark")
        clean_btn = page.locator("button.btn.primary", has_text="Clean ")
        if clean_btn.is_visible():
            clean_btn.click()
            undo_toast_btn = page.locator(".toast button", has_text="Undo")
            expect(undo_toast_btn).to_be_visible(timeout=15000)
            undo_toast_btn.click()
            page.wait_for_timeout(1200)
            record("Clean-up + Undo", "PASS")
        else:
            record("Clean-up", "SKIP (no leftovers)")

        # 14. Computers screen + Add a computer dialog
        page.goto(f"{base_url}/app/#/computers", wait_until="networkidle")
        expect(page.locator("article.panel").first).to_be_visible(timeout=10000)
        shot(page, "28-computers-1440-dark")
        page.get_by_role("button", name="Add a computer").click()
        add_dlg = page.get_by_role("dialog", name="Add a computer")
        expect(add_dlg).to_be_visible()
        shot(page, "29-dialog-add-computer-1440-dark")
        page.keyboard.press("Escape")
        record("Computers + Add computer dialog", "PASS")

        # 15. Merge + Undo in Library
        page.goto(f"{base_url}/app/#/", wait_until="networkidle")
        expect(page.locator(".doc-card").nth(3)).to_be_visible(timeout=10000)
        # Select two cards via checkboxes
        page.locator(".doc-card .sel-check").nth(2).click(force=True)
        page.locator(".doc-card .sel-check").nth(3).click(force=True)
        expect(page.locator(".bulk-bar")).to_be_visible()
        page.locator(".bulk-bar").get_by_role("button", name="Merge…").click()
        merge_dlg = page.get_by_role("dialog", name="Merge documents")
        expect(merge_dlg).to_be_visible()
        merge_dlg.get_by_role("button", name="Merge", exact=True).click()
        expect(merge_dlg).to_be_hidden(timeout=10000)
        undo_merge = page.locator(".toast button", has_text="Undo").last
        expect(undo_merge).to_be_visible(timeout=10000)
        undo_merge.click()
        page.wait_for_timeout(1000)
        record("Multi-select Merge + Undo", "PASS")

        # 16. New document from template
        page.get_by_role("button", name="New document").click()
        new_dlg = page.get_by_role("dialog", name="New document")
        expect(new_dlg).to_be_visible()
        expect(new_dlg.locator(".tpl-card").first).to_be_visible(timeout=10000)
        shot(page, "30-dialog-new-template-1440-dark")
        stamp = str(int(time.time()) % 100000)
        new_dlg.get_by_placeholder("Untitled paper").fill(f"Harbour Wind Study {stamp}")
        new_dlg.get_by_role("button", name="Create", exact=True).click()
        expect(new_dlg).to_be_hidden(timeout=15000)
        expect(page.locator(".cm-editor")).to_be_visible(timeout=15000)
        record("New document from template", "PASS")

        # 17. Zip import
        page.goto(f"{base_url}/app/#/", wait_until="networkidle")
        page.get_by_role("button", name="New document").click()
        new_dlg = page.get_by_role("dialog", name="New document")
        new_dlg.get_by_role("radio", name="Import .zip / .tex").click()
        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w") as zf:
            zf.writestr("main.tex", f"\\documentclass{{article}}\n\\title{{Zip Imported Note {stamp}}}\n\\begin{{document}}\n\\maketitle\nHello from zip import.\n\\end{{document}}\n")
        new_dlg.locator('input[type="file"]').set_input_files({
            "name": f"sample-import-{stamp}.zip",
            "mimeType": "application/zip",
            "buffer": zbuf.getvalue(),
        })
        new_dlg.get_by_role("button", name="Import", exact=True).click()
        expect(new_dlg).to_be_hidden(timeout=15000)
        expect(page.locator(".cm-editor")).to_be_visible(timeout=15000)
        record("Zip import", "PASS")

        # 18. Settings, AI access, Activity, Storage, People
        for route_name, shot_name, heading in [
            ("/settings", "31-settings-1440-dark", "Settings"),
            ("/ai-access", "32-ai-access-1440-dark", "AI access & agents"),
            ("/activity", "33-activity-1440-dark", "Activity"),
            ("/storage", "34-storage-1440-dark", "Storage"),
            ("/people", "35-people-1440-dark", "People & server"),
        ]:
            page.goto(f"{base_url}/app/#{route_name}", wait_until="networkidle")
            expect(page.get_by_role("heading", name=heading)).to_be_visible(timeout=10000)
            page.wait_for_timeout(200)
            shot(page, shot_name)
        set_theme(page, "paper")
        shot(page, "35b-people-1440-paper")
        set_theme(page, "dark")

        # 19. Invite a new member & sign in as them!
        page.get_by_role("button", name="Create invite").click()
        inv_dlg = page.get_by_role("dialog", name="Invite someone")
        inv_dlg.get_by_label("Email (optional)").fill(f"soren-{int(time.time())}@example.com")
        inv_dlg.get_by_role("button", name="Create invite link").click()
        ready_dlg = page.get_by_role("dialog", name="Invite link ready")
        expect(ready_dlg).to_be_visible(timeout=10000)
        invite_url = ready_dlg.locator(".code-box").inner_text().strip()
        ready_dlg.get_by_role("button", name="Done").click()

        # Open invite in a fresh incognito browser context -> register -> verify isolated empty library!
        ctx2 = browser.new_context(viewport={"width": 1440, "height": 900})
        page2 = ctx2.new_page()
        page2.on("console", lambda m: on_console(m, "p2 "))
        page2.on("pageerror", lambda e: page_errors.append(f"p2: {e}"))
        page2.goto(invite_url, wait_until="networkidle")
        expect(page2.get_by_role("heading", name="Join Texloft", exact=False)).to_be_visible(timeout=10000)
        shot(page2, "36-auth-join-invite-1440-dark")
        page2.get_by_label("Display name").fill("Soren Lind")
        page2.get_by_label("Password").fill("soren-pass-1234")
        page2.get_by_role("button", name="Create account").click()
        expect(page2.get_by_role("heading", name="Welcome to Texloft")).to_be_visible(timeout=10000)
        shot(page2, "37-first-run-empty-1440-dark")
        ctx2.close()
        record("Invite member & join + first-run empty library", "PASS")

        # Phone shots for Search, Clean-up, Computers, Settings
        page.set_viewport_size({"width": 390, "height": 844})
        for rname, sname in [("/search", "38-search-390-dark"), ("/clean", "39-clean-390-dark"), ("/computers", "40-computers-390-dark")]:
            page.goto(f"{base_url}/app/#{rname}", wait_until="networkidle")
            page.wait_for_timeout(300)
            shot(page, sname)
            check_layout_no_overflow(page, sname)

        browser.close()

    print("\n=== SUMMARY ===")
    for job, st in results:
        print(f"  {job}: {st}")
    print(f"Console errors: {len(console_errors)}")
    for e in console_errors:
        print("  CONSOLE ERR:", e)
    print(f"Page errors: {len(page_errors)}")
    for e in page_errors:
        print("  PAGE ERR:", e)

    return 1 if (console_errors or page_errors) else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8961")
    args = ap.parse_args()
    sys.exit(run_checks(args.url))
