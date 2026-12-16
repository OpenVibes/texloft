"""Comprehensive tests for texloft_server.tex.press and texloft_server.tex.bundle."""

import ast
import os
import pathlib
import plistlib
import shutil
import stat
import subprocess
import sys
import threading
import time

import pytest

from texloft_server.tex import bundle, logparse, press
from tests.presskit import FakeServer, MiniHttpServer, make_fake_bin, make_sample_tree, write_png, write_tiny_pdf

HAS_TEX = bool(shutil.which("pdflatex") and shutil.which("latexmk"))
HAS_LATEXDIFF = bool(HAS_TEX and shutil.which("latexdiff"))
HAS_PDFTOCAIRO = bool(HAS_TEX and (shutil.which("pdftocairo") or shutil.which("dvisvgm")))


def _make_press(tmp_path, fake=None, tools=None, *, roots=None, config_extra=None):
    home = tmp_path / "home"
    state = tmp_path / "state"
    home.mkdir(parents=True, exist_ok=True)
    state.mkdir(parents=True, exist_ok=True)
    srv = fake or FakeServer(roots=roots or ["~"], config_extra=config_extra)
    p = press.Press("http://100.64.0.1:8950", srv.token, home=str(home), state_dir=str(state),
                    transport=srv.transport, tools=tools)
    p.hello()
    return p, srv, home, state


# ---------------------------------------------------------------------------- scanning & incremental


def test_scan_tree_incremental_copies_missing_found_unused_and_removed(tmp_path):
    p, srv, home, _state = _make_press(tmp_path)
    make_sample_tree(str(home))

    c1 = p.scan("first")
    # 10 projects + 1 exact Archive copy = 11 versions; subfile lec1, node_modules, .venv excluded
    assert c1["versions"] == 11
    assert c1["added"] == 11
    assert c1["sent"] == 11
    assert c1["removed"] == 0
    assert srv.scans[1]["status"] == "done"

    # Copies share identical closure_sha (even when line endings / trailing spaces differ)
    harbor = srv.versions["~/Papers/harbor/main.tex"]
    copy = srv.versions["~/Archive/harbor-copy/main.tex"]
    assert harbor["closure_sha"] == copy["closure_sha"]

    # Unused figure detected beside harbor
    unused = [f for f in harbor["files"] if f["state"] == "unused"]
    assert [f["path"] for f in unused] == ["figures/unused_chart.png"]

    # Missing figure in proposal reports `found` from the root file index
    prop = srv.versions["~/Grants/proposal2026/proposal.tex"]
    miss = [f for f in prop["files"] if f["state"] == "missing"]
    assert len(miss) == 1
    assert miss[0]["path"] == "shared_diagram.png"
    assert "~/Assets/shared_diagram.png" in miss[0]["found"]

    # Blobs and PDFs uploaded when server asked for them
    assert len(srv.blobs) >= 11
    assert len(srv.pdfs) == 1  # Talks/seminar/slides.pdf

    # Second scan with nothing changed sends 0 versions (stat-only)
    c2 = p.scan("schedule")
    assert c2["versions"] == 11
    assert c2["sent"] == 0
    assert c2["added"] == 0
    assert c2["changed"] == 0

    # Modify copy with CRLF + trailing spaces -> closure_sha STILL matches harbor!
    copy_main = home / "Archive/harbor-copy/main.tex"
    orig_text = copy_main.read_text(encoding="utf-8")
    copy_main.write_bytes(("\r\n".join(ln + "   " for ln in orig_text.splitlines()) + "\r\n").encode("utf-8"))
    c3 = p.scan("schedule")
    assert srv.versions["~/Archive/harbor-copy/main.tex"]["closure_sha"] == harbor["closure_sha"]
    assert c3["sent"] == 1  # metadata/sha changed so batch updated, normalized closure_sha stayed equal

    # Remove one root -> reported in removed
    (home / "Personal/letter/cover.tex").unlink()
    c4 = p.scan("schedule")
    assert c4["removed"] == 1
    assert "~/Personal/letter/cover.tex" not in srv.versions


def test_kpsewhich_settles_texlive_shipped_files_and_caches(tmp_path):
    log_file = tmp_path / "kpse.log"
    fake_bin = make_fake_bin(str(tmp_path / "bin"), {
        "kpsewhich": "#!/bin/sh\n"
                     f'echo "$@" >> "{log_file}"\n'
                     'for arg in "$@"; do\n'
                     '  case "$arg" in\n'
                     '    example-image-a.pdf) echo "/usr/share/texlive/texmf-dist/tex/latex/mwe/example-image-a.pdf" ;;\n'
                     '  esac\n'
                     'done\n'
                     'exit 0\n',
    })
    tools = press.Tools(path=fake_bin)
    p, srv, home, _state = _make_press(tmp_path, tools=tools)
    doc = home / "Papers/mwe"
    doc.mkdir(parents=True)
    (doc / "main.tex").write_text(
        "\\documentclass{article}\n\\usepackage{graphicx}\n\\begin{document}\n"
        "\\includegraphics{example-image-a}\n\\includegraphics{really_missing}\n\\end{document}\n",
        encoding="utf-8",
    )

    p.scan("first")
    v = srv.versions["~/Papers/mwe/main.tex"]
    missing_paths = [f["path"] for f in v["files"] if f["state"] == "missing"]
    assert missing_paths == ["really_missing"]
    # Exactly one kpsewhich invocation
    calls_1 = log_file.read_text(encoding="utf-8").splitlines()
    assert len(calls_1) == 1

    # Second scan (even after editing tex) hits the cache: no second kpsewhich call
    (doc / "main.tex").write_text(
        "\\documentclass{article}\n\\usepackage{graphicx}\n\\begin{document}\n"
        "Updated.\n\\includegraphics{example-image-a}\n\\includegraphics{really_missing}\n\\end{document}\n",
        encoding="utf-8",
    )
    p.scan("schedule")
    calls_2 = log_file.read_text(encoding="utf-8").splitlines()
    assert len(calls_2) == 1


# ---------------------------------------------------------------------------- watcher


def test_watcher_detects_external_edit_and_ignores_own_write(tmp_path):
    p, srv, home, _state = _make_press(tmp_path)
    doc = home / "Papers/watch"
    doc.mkdir(parents=True)
    main = doc / "main.tex"
    main.write_text("\\documentclass{article}\n\\begin{document}\nHello.\n\\end{document}\n", encoding="utf-8")
    p.scan("first")

    # Nothing changed -> watch_once sends nothing
    assert p.watch_once() == []
    assert srv.changed_events == []

    # Own write via cmd_write -> watch_once ignores it
    cur_sha = press.sha_file(str(main))
    (doc / "ch2.tex").write_text("\\section{Two}\nAdded.\n", encoding="utf-8")
    p.cmd_write({
        "abs": "~/Papers/watch/main.tex",
        "base_sha": cur_sha,
        "text": "\\documentclass{article}\n\\begin{document}\n\\input{ch2}\n\\end{document}\n",
    })
    assert p.watch_once() == []
    assert srv.changed_events == []

    # Subsequent full scan STILL re-parses closure and discovers ch2.tex!
    p.scan("schedule")
    paths = [f["path"] for f in srv.versions["~/Papers/watch/main.tex"]["files"]]
    assert "ch2.tex" in paths

    # External edit on disk -> watch_once detects it and posts /press/changed
    time.sleep(0.02)
    main.write_text("\\documentclass{article}\n\\begin{document}\nExternal edit \\input{ch2}\n\\end{document}\n",
                    encoding="utf-8")
    changed = p.watch_once()
    assert len(changed) == 1
    assert len(srv.changed_events) == 1
    assert srv.changed_events[0]["versions"][0]["path"] == "~/Papers/watch/main.tex"


# ---------------------------------------------------------------------------- guard & path escapes


def test_path_escapes_hidden_git_and_symlinks_refused(tmp_path):
    p, _srv, home, state = _make_press(tmp_path, roots=["~/Papers", "~/.hidden-root"])
    papers = home / "Papers"
    papers.mkdir(parents=True)
    (papers / "ok.tex").write_text("hi\n", encoding="utf-8")
    outside = tmp_path / "secret.txt"
    outside.write_text("nope\n", encoding="utf-8")
    os.symlink(str(outside), str(papers / "escape_link.tex"))
    gitdir = papers / ".git"
    gitdir.mkdir()
    (gitdir / "config").write_text("[core]\n", encoding="utf-8")
    (papers / ".env").write_text("KEY=1\n", encoding="utf-8")

    # Outside via ..
    with pytest.raises(press.PressError) as e1:
        p.cmd_read({"abs": "~/Papers/../../secret.txt"})
    assert e1.value.code == "outside"

    # Outside via symlink
    with pytest.raises(press.PressError) as e2:
        p.cmd_read({"abs": "~/Papers/escape_link.tex"})
    assert e2.value.code == "outside"

    # Absolute path outside roots
    with pytest.raises(press.PressError) as e3:
        p.cmd_read({"abs": str(outside)})
    assert e3.value.code == "outside"

    # .git and hidden files inside a root
    with pytest.raises(press.PressError) as e4:
        p.cmd_read({"abs": "~/Papers/.git/config"})
    assert e4.value.code == "hidden"

    with pytest.raises(press.PressError) as e5:
        p.cmd_read({"abs": "~/Papers/.env"})
    assert e5.value.code == "hidden"

    # State dir itself (if inside home and roots=["~"]) is refused
    p2, _s2, h2, st2 = _make_press(tmp_path / "nested", roots=["~"])
    nested_state = h2 / ".local/share/texloft-press"
    p2.state_dir = str(nested_state)
    p2.guard = press.Guard(str(h2), str(nested_state))
    p2.guard.set_roots(["~"])
    nested_state.mkdir(parents=True)
    (nested_state / "state.json").write_text("{}", encoding="utf-8")
    with pytest.raises(press.PressError) as e6:
        p2.guard.check("~/.local/share/texloft-press/state.json")
    assert e6.value.code in ("outside", "hidden")

    # Explicit hidden root itself IS allowed
    hroot = home / ".hidden-root"
    hroot.mkdir()
    (hroot / "doc.tex").write_text("allowed\n", encoding="utf-8")
    data, _meta = p.cmd_read({"abs": "~/.hidden-root/doc.tex"})
    assert data == b"allowed\n"


# ---------------------------------------------------------------------------- file commands


def test_read_write_mode_conflict_move_copy_folders_make_project(tmp_path):
    p, _srv, home, _state = _make_press(tmp_path)
    d = home / "Papers/edit"
    d.mkdir(parents=True)
    f1 = d / "main.tex"
    f1.write_text("v1\n", encoding="utf-8")
    os.chmod(f1, 0o640)

    # read
    raw, meta = p.cmd_read({"abs": "~/Papers/edit/main.tex"})
    assert raw == b"v1\n"
    assert meta["sha"] == press.sha_bytes(b"v1\n")

    # write keeps mode and updates sha
    w1 = p.cmd_write({"abs": "~/Papers/edit/main.tex", "base_sha": meta["sha"], "text": "v2\n"})
    assert w1["sha"] == press.sha_bytes(b"v2\n")
    assert stat.S_IMODE(os.stat(f1).st_mode) == 0o640

    # write conflict returns code="changed" with current sha & text
    with pytest.raises(press.PressError) as ce:
        p.cmd_write({"abs": "~/Papers/edit/main.tex", "base_sha": meta["sha"], "text": "stale\n"})
    assert ce.value.code == "changed"
    assert ce.value.data["sha"] == w1["sha"]
    assert ce.value.data["text"] == "v2\n"

    # write create=True creates parent folder, refuses when already exists
    p.cmd_write({"abs": "~/Papers/edit/sub/new.tex", "base_sha": None, "text": "hello\n", "create": True})
    assert (d / "sub/new.tex").read_text(encoding="utf-8") == "hello\n"
    with pytest.raises(press.PressError) as ce2:
        p.cmd_write({"abs": "~/Papers/edit/sub/new.tex", "base_sha": None, "text": "dup\n", "create": True})
    assert ce2.value.code == "changed"

    # copy creates parent folder, returns sha, never overwrites
    cp = p.cmd_copy({"abs": "~/Papers/edit/main.tex", "to": "~/Papers/edit/adopted/figs/copy.tex"})
    assert cp["sha"] == w1["sha"]
    assert (d / "adopted/figs/copy.tex").read_text(encoding="utf-8") == "v2\n"
    assert stat.S_IMODE(os.stat(d / "adopted/figs/copy.tex").st_mode) == 0o640
    with pytest.raises(press.PressError) as ce3:
        p.cmd_copy({"abs": "~/Papers/edit/main.tex", "to": "~/Papers/edit/adopted/figs/copy.tex"})
    assert ce3.value.code == "exists"

    # move works and refuses overwrite
    p.cmd_move({"abs": "~/Papers/edit/sub/new.tex", "to": "~/Papers/edit/sub/moved.tex"})
    assert not (d / "sub/new.tex").exists() and (d / "sub/moved.tex").is_file()
    with pytest.raises(press.PressError) as ce4:
        p.cmd_move({"abs": "~/Papers/edit/main.tex", "to": "~/Papers/edit/sub/moved.tex"})
    assert ce4.value.code == "exists"

    # folders hides dotfiles and SKIP_DIRS
    (d / ".hidden_dir").mkdir()
    (d / "node_modules").mkdir()
    fl = p.cmd_folders({"abs": "~/Papers/edit"})
    names = [x["name"] for x in fl["folders"]]
    assert "sub" in names and "adopted" in names
    assert ".hidden_dir" not in names and "node_modules" not in names

    # make_project creates files and refuses non-empty folder or unsafe relative paths
    mk = p.cmd_make_project({
        "abs_dir": "~/Papers/newproj",
        "files": [{"path": "main.tex", "text": "\\documentclass{article}\n\\begin{document}Hi\\end{document}\n"}],
    })
    assert mk["files"] == 1
    assert (home / "Papers/newproj/main.tex").is_file()
    with pytest.raises(press.PressError) as ce5:
        p.cmd_make_project({"abs_dir": "~/Papers/newproj", "files": [{"path": "a.tex", "text": ""}]})
    assert ce5.value.code == "exists"
    with pytest.raises(press.PressError) as ce6:
        p.cmd_make_project({"abs_dir": "~/Papers/badproj", "files": [{"path": "../escape.tex", "text": ""}]})
    assert ce6.value.code == "bad_path"


# ---------------------------------------------------------------------------- cleaning & trash


def test_cleaning_every_safety_rule_and_trash_restore_purge(tmp_path):
    # Fake git reporting that `tracked.aux` is tracked by git
    fake_bin = make_fake_bin(str(tmp_path / "bin"), {
        "git": "#!/bin/sh\n"
               'printf "paper.fls\\0"\n',
    })
    tools = press.Tools(path=fake_bin)
    p, _srv, home, state = _make_press(tmp_path, tools=tools)
    d = home / "Papers/cleanme"
    d.mkdir(parents=True)
    # Fake .git dir so _git_tracked invokes our fake git
    (d / ".git").mkdir()
    (d / ".git/HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")

    old_t = time.time() - 3600

    def mk(name, text="x", old=True):
        fp = d / name
        fp.write_text(text, encoding="utf-8")
        if old:
            os.utime(fp, (old_t, old_t))
        return fp

    # Root WITH .bib
    mk("paper.tex", "\\documentclass{article}\n\\begin{document}\n\\bibliography{refs}\n\\end{document}\n")
    mk("refs.bib", "@article{a,title={A}}\n")
    # Root WITHOUT .bib
    mk("nobib.tex", "\\documentclass{article}\n\\begin{document}\n\\bibliography{missing_refs}\n\\end{document}\n")

    # Safe leftovers
    mk("paper.aux", "\\relax aux-content")
    mk("paper.bbl", "bbl-content")
    mk("plot.eps", "%!PS")
    mk("plot-eps-converted-to.pdf", "%PDF")
    minted_dir = d / "_minted-paper"
    minted_dir.mkdir()
    mf = minted_dir / "code.pygtex"
    mf.write_text("code", encoding="utf-8")
    os.utime(mf, (old_t, old_t))
    os.utime(minted_dir, (old_t, old_t))

    # Unsafe / must be skipped
    mk("paper.pdf", "%PDF-keep")                  # PDF never cleaned
    mk("paper.fls", "INPUT paper.tex")            # git-tracked (fake git)
    mk("paper.log", "This is pdfTeX, fresh", old=False)       # modified < 10 min ago
    mk("nobib.bbl", "keep-bbl")                   # .bib missing
    mk("paper.out", "speed 42 ms")                # a person's file that shares the name
    mk("orphan.aux", "no-root-stem")              # stem doesn't match root .tex
    os.symlink(str(d / "paper.aux"), str(d / "paper.toc"))  # symlink

    outside = tmp_path / "outside.aux"
    outside.write_text("out", encoding="utf-8")
    os.utime(outside, (old_t, old_t))

    candidates = [
        "~/Papers/cleanme/paper.aux",
        "~/Papers/cleanme/paper.bbl",
        "~/Papers/cleanme/plot-eps-converted-to.pdf",
        "~/Papers/cleanme/_minted-paper",
        "~/Papers/cleanme/paper.pdf",
        "~/Papers/cleanme/paper.fls",
        "~/Papers/cleanme/paper.log",
        "~/Papers/cleanme/nobib.bbl",
        "~/Papers/cleanme/orphan.aux",
        "~/Papers/cleanme/paper.toc",
        "~/Papers/cleanme/paper.out",
        str(outside),
    ]
    res = p.cmd_clean({"paths": candidates, "reason": "button"})
    assert len(res["entries"]) == 1
    entry = res["entries"][0]
    assert set(entry["paths"]) == {
        "~/Papers/cleanme/paper.aux",
        "~/Papers/cleanme/paper.bbl",
        "~/Papers/cleanme/plot-eps-converted-to.pdf",
        "~/Papers/cleanme/_minted-paper",
    }
    skipped_map = {s["path"]: s["why"] for s in res["skipped"]}
    assert set(skipped_map) == {
        "~/Papers/cleanme/paper.pdf",
        "~/Papers/cleanme/paper.fls",
        "~/Papers/cleanme/paper.log",
        "~/Papers/cleanme/nobib.bbl",
        "~/Papers/cleanme/orphan.aux",
        "~/Papers/cleanme/paper.toc",
        "~/Papers/cleanme/paper.out",
        str(outside),
    }

    # Verify manifest has path, size, mtime, sha
    manifest = press.load_json(str(state / "trash" / str(entry["id"]) / "manifest.json"), None)
    assert manifest and len(manifest["files"]) == 4
    aux_rec = next(x for x in manifest["files"] if x["shown"].endswith("paper.aux"))
    assert aux_rec["sha"] == press.sha_bytes(b"\\relax aux-content")
    assert aux_rec["size"] == len(b"\\relax aux-content")

    # trash_list lists entry
    assert len(p.cmd_trash_list({})["entries"]) == 1

    # Put a conflicting file at paper.aux -> restore refuses to overwrite it, restores the other 3
    (d / "paper.aux").write_text("new-data", encoding="utf-8")
    rst = p.cmd_trash_restore({"id": entry["id"]})
    assert rst["restored"] == 3
    assert len(rst["skipped"]) == 1 and rst["skipped"][0]["path"].endswith("paper.aux")
    assert (d / "paper.aux").read_text(encoding="utf-8") == "new-data"
    assert (d / "paper.bbl").read_text(encoding="utf-8") == "bbl-content"
    assert (d / "_minted-paper/code.pygtex").is_file()

    # Purge remaining entry
    p.cmd_trash_purge({"id": entry["id"]})
    assert p.cmd_trash_list({})["entries"] == []

    # trash_file + purge_expired
    tf = p.cmd_trash_file({"abs": "~/Papers/cleanme/orphan.aux"})
    assert not (d / "orphan.aux").exists()
    mpath = state / "trash" / str(tf["trash_id"]) / "manifest.json"
    mdata = press.load_json(str(mpath), {})
    mdata["at"] = time.time() - 40 * 86400
    press.save_json(str(mpath), mdata)
    p.trash_purge_expired()
    assert p.cmd_trash_list({})["entries"] == []


# ---------------------------------------------------------------------------- fake TeX builds (no TeX Live needed)


def test_build_fake_tex_ok_error_timeout_cancel_and_fallback_loop(tmp_path):
    pdf_script = f"#!{sys.executable}\n" + """import os, sys, time
args = sys.argv[1:]
name = args[-1]
stem = os.path.splitext(name)[0]
mode = os.environ.get("FAKE_TEX_MODE", "ok")
if mode == "sleep":
    print("Starting slow compile...", flush=True)
    time.sleep(30)
    sys.exit(0)
if mode == "error_partial":
    print("! Undefined control sequence.\\nl.3 \\\\bogus\\nOutput written on %s.pdf (1 page)." % stem, flush=True)
    with open(stem + ".log", "w") as f:
        f.write("! Undefined control sequence.\\nl.3 \\\\bogus\\nOutput written on %s.pdf (1 page).\\n" % stem)
    with open(stem + ".pdf", "wb") as f:
        f.write(b"%PDF-1.4\\n%partial\\n%%EOF\\n")
    sys.exit(12)
# ok mode
print("Compiling %s..." % name, flush=True)
with open(stem + ".log", "w") as f:
    f.write("Output written on %s.pdf (2 pages, 100 bytes).\\n" % stem)
with open(stem + ".fls", "w") as f:
    f.write("PWD %s\\nINPUT %s\\n" % (os.getcwd(), name))
if not (mode == "uptodate" and os.path.isfile(stem + ".pdf")):
    with open(stem + ".pdf", "wb") as f:
        f.write(b"%PDF-1.4\\n%ok\\n%%EOF\\n")
sys.exit(0)
"""
    fake_bin = make_fake_bin(str(tmp_path / "bin"), {"latexmk": pdf_script})
    tools = press.Tools(path=fake_bin)
    p, srv, home, _state = _make_press(tmp_path, tools=tools)
    p.build_timeout = 1.5
    p.lane.start()
    try:
        doc = home / "Papers/fake"
        doc.mkdir(parents=True)
        (doc / "main.tex").write_text("\\documentclass{article}\n\\begin{document}Hi\\end{document}\n", encoding="utf-8")

        # 1. OK build
        os.environ["FAKE_TEX_MODE"] = "ok"
        job1 = p.lane.make_job("build", {"build_id": 1, "abs_root": "~/Papers/fake/main.tex", "engine": "pdflatex", "pdf_beside": True})
        p.lane.submit(job1)
        assert srv.wait_build(1, timeout=10)
        b1 = srv.build_finishes["1"]
        assert b1["status"] == "ok"
        assert b1["pdf"]["pages"] == 2
        assert "~/Papers/fake/main.tex" in b1["inputs"]
        assert (doc / "main.pdf").is_file()
        assert sorted(os.listdir(doc)) == ["main.pdf", "main.tex"]  # no leftovers beside source!

        # 2. Up-to-date second build (latexmk doesn't rewrite PDF) still reports ok
        os.environ["FAKE_TEX_MODE"] = "uptodate"
        job2 = p.lane.make_job("build", {"build_id": 2, "abs_root": "~/Papers/fake/main.tex", "engine": "pdflatex"})
        p.lane.submit(job2)
        assert srv.wait_build(2, timeout=10)
        assert srv.build_finishes["2"]["status"] == "ok"

        # 3. Error build with partial PDF -> status == "failed", partial PDF still uploaded
        os.environ["FAKE_TEX_MODE"] = "error_partial"
        job3 = p.lane.make_job("build", {"build_id": 3, "abs_root": "~/Papers/fake/main.tex", "engine": "pdflatex"})
        p.lane.submit(job3)
        assert srv.wait_build(3, timeout=10)
        b3 = srv.build_finishes["3"]
        assert b3["status"] == "failed"
        assert b3["pdf"] is not None
        for _ in range(50):
            if b3["pdf"]["sha"] in srv.pdfs:
                break
            time.sleep(0.05)
        assert b3["pdf"]["sha"] in srv.pdfs

        # 4. Timeout build -> kills process group and reports timeout
        os.environ["FAKE_TEX_MODE"] = "sleep"
        job4 = p.lane.make_job("build", {"build_id": 4, "abs_root": "~/Papers/fake/main.tex", "engine": "pdflatex"})
        p.lane.submit(job4)
        assert srv.wait_build(4, timeout=10)
        assert srv.build_finishes["4"]["status"] == "timeout"

        # 5. Cancel running + waiting build
        p.build_timeout = 30
        job5 = p.lane.make_job("build", {"build_id": 5, "abs_root": "~/Papers/fake/main.tex", "engine": "pdflatex"})
        job6 = p.lane.make_job("build", {"build_id": 6, "abs_root": "~/Papers/fake/main.tex", "engine": "pdflatex"})
        p.lane.submit(job5)
        time.sleep(0.15)
        p.lane.submit(job6)
        assert p.cmd_cancel({"build_id": 6})["cancelled"] is True
        assert p.cmd_cancel({"build_id": 5})["cancelled"] is True
        assert srv.wait_build(5, timeout=10)
        assert srv.wait_build(6, timeout=10)
        assert srv.build_finishes["5"]["status"] == "cancelled"
        assert srv.build_finishes["6"]["status"] == "cancelled"
    finally:
        os.environ.pop("FAKE_TEX_MODE", None)
        p.stop()

    # 6. No-latexmk fallback loop (pdflatex -> bibtex -> pdflatex rerun -> done)
    steps_log = tmp_path / "fallback_steps.log"
    fb_bin = make_fake_bin(str(tmp_path / "fb_bin"), {
        "pdflatex": f"""#!{sys.executable}
import os, sys
if "--version" in sys.argv:
    print("pdfTeX 3.14 (TeX Live 2025)")
    sys.exit(0)
stem = os.path.splitext(sys.argv[-1])[0]
logp = {str(steps_log)!r}
n = len(open(logp).readlines()) if os.path.exists(logp) else 0
open(logp, "a").write("pdflatex\\n")
open(stem + ".aux", "w").write("\\\\bibdata{{refs}}\\n")
open(stem + ".pdf", "wb").write(b"%PDF-1.4\\n%%EOF\\n")
if n < 2:
    open(stem + ".log", "w").write("LaTeX Warning: Label(s) may have changed. Rerun to get cross-references right.\\nOutput written on %s.pdf (1 page).\\n" % stem)
else:
    open(stem + ".log", "w").write("Output written on %s.pdf (1 page).\\n" % stem)
""",
        "bibtex": f"""#!{sys.executable}
open({str(steps_log)!r}, "a").write("bibtex\\n")
""",
    })
    p2, srv2, home2, _st2 = _make_press(tmp_path / "fb", tools=press.Tools(path=fb_bin))
    p2.lane.start()
    try:
        d2 = home2 / "Papers/fb"
        d2.mkdir(parents=True)
        (d2 / "paper.tex").write_text("\\documentclass{article}\n\\begin{document}Hi\\end{document}\n", encoding="utf-8")
        j = p2.lane.make_job("build", {"build_id": 10, "abs_root": "~/Papers/fb/paper.tex", "engine": "pdflatex"})
        p2.lane.submit(j)
        assert srv2.wait_build(10, timeout=10)
        assert srv2.build_finishes["10"]["status"] == "ok"
        ran = steps_log.read_text(encoding="utf-8").splitlines()
        assert ran == ["pdflatex", "bibtex", "pdflatex"]
    finally:
        p2.stop()


# ---------------------------------------------------------------------------- bwrap & guests


def test_bwrap_command_line(tmp_path):
    home = tmp_path / "home"
    (home / ".texlive2025").mkdir(parents=True)
    build_dir = tmp_path / "state/builds/abc"
    work = build_dir / "work"
    ro1 = home / "Papers/p1"
    ro2 = home / "Shared"
    cmd = press.bwrap_cmd(
        ["latexmk", "main.tex"],
        bwrap="/usr/bin/bwrap",
        home=str(home),
        build_dir=str(build_dir),
        work=str(work),
        ro_dirs=[str(ro1), str(ro2)],
    )
    assert cmd[0] == "/usr/bin/bwrap"
    assert "--unshare-all" in cmd
    assert "--die-with-parent" in cmd
    assert "--ro-bind" in cmd
    joined = " ".join(cmd)
    assert f"--tmpfs {home}" in joined
    assert f"--ro-bind-try {home}/texmf {home}/texmf" in joined
    assert f"--ro-bind-try {home}/.texlive2025 {home}/.texlive2025" in joined
    assert f"--ro-bind {ro1} {ro1}" in joined
    assert f"--ro-bind {ro2} {ro2}" in joined
    assert f"--bind {build_dir} {build_dir}" in joined
    assert f"--chdir {work}" in joined
    assert cmd[-3:] == ["--", "latexmk", "main.tex"]


def test_guests_isolation_and_sandbox_requirement(tmp_path):
    fake_bin = make_fake_bin(str(tmp_path / "bin"), {"latexmk": "#!/bin/sh\nexit 0\n"})
    tools = press.Tools(path=fake_bin)
    tools._sandbox = False
    p, _srv, home, state = _make_press(tmp_path, tools=tools)
    owner_file = home / "Papers/private.tex"
    owner_file.parent.mkdir(parents=True)
    owner_file.write_text("owner secret\n", encoding="utf-8")

    # Guest user 2 creates a project using a relative guest folder
    mk = p.cmd_make_project({
        "abs_dir": "texloft-guest/paper",
        "user": 2,
        "files": [{"path": "main.tex", "text": "\\documentclass{article}\n\\begin{document}Guest\\end{document}\n"}],
    })
    guest_main = state / "guests/2/texloft-guest/paper/main.tex"
    assert guest_main.is_file()
    assert mk["abs_dir"].endswith("/guests/2/texloft-guest/paper")

    # Guest 2 cannot read owner's file or guest 3's file
    with pytest.raises(press.PressError) as e1:
        p.cmd_read({"abs": "~/Papers/private.tex", "user": 2})
    assert e1.value.code == "outside"

    g3 = state / "guests/3/doc/a.tex"
    g3.parent.mkdir(parents=True)
    g3.write_text("g3\n", encoding="utf-8")
    with pytest.raises(press.PressError) as e2:
        p.cmd_read({"abs": str(g3), "user": 2})
    assert e2.value.code == "outside"

    # Cross-account copy is refused even when user is omitted
    with pytest.raises(press.PressError) as e3:
        p.cmd_copy({"abs": str(guest_main), "to": "~/Papers/stolen.tex"})
    assert e3.value.code == "outside"

    # Guest build refused with code="no_sandbox" when bwrap doesn't work
    with pytest.raises(press.PressError) as e4:
        p.lane.make_job("build", {"build_id": 99, "abs_root": str(guest_main), "sandbox_required": True})
    assert e4.value.code == "no_sandbox"

    # When sandbox IS available: guest gets -norc and openin_any=p / openout_any=p
    tools._sandbox = True
    job = p.lane.make_job("build", {"build_id": 100, "abs_root": str(guest_main), "sandbox_required": True})
    assert job.guest is True and job.sandboxed is True and job.user == 2
    env = p.lane.env(job, os.path.dirname(job.src))
    assert env["openin_any"] == "p" and env["openout_any"] == "p"
    cmd = press.latexmk_cmd("/usr/bin/latexmk", "pdflatex", "main.tex", "/tmp/w", shell_escape=False, guest=True)
    assert "-norc" in cmd and "-no-shell-escape" in cmd


# ---------------------------------------------------------------------------- git commands (no git init)


def test_git_metadata_log_and_show(tmp_path):
    fake_bin = make_fake_bin(str(tmp_path / "bin"), {
        "git": f"#!{sys.executable}\n" + """import sys
args = sys.argv[1:]
if "ls-files" in args:
    sys.exit(0)
if "log" in args:
    sys.stdout.write("\\x1e" + "a" * 40 + "\\x1f1700000000\\x1fAlice\\x1fInitial draft\\n12\\t3\\tmain.tex\\n")
    sys.exit(0)
if "show" in args:
    sys.stdout.write("\\\\documentclass{article}\\n")
    sys.exit(0)
sys.exit(1)
""",
    })
    tools = press.Tools(path=fake_bin)
    p, srv, home, _state = _make_press(tmp_path, tools=tools)
    repo = home / "Papers/repo"
    (repo / ".git/refs/heads").mkdir(parents=True)
    (repo / ".git/HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (repo / ".git/refs/heads/main").write_text("a" * 40 + "\n", encoding="utf-8")
    (repo / "main.tex").write_text("\\documentclass{article}\n\\begin{document}Hi\\end{document}\n", encoding="utf-8")

    p.scan("first")
    git_meta = srv.versions["~/Papers/repo/main.tex"]["git"]
    assert git_meta == {"repo": "~/Papers/repo", "branch": "main", "head": "a" * 40}

    gl = p.cmd_git_log({"abs_dir": "~/Papers/repo", "paths": ["~/Papers/repo/main.tex"], "limit": 10})
    assert len(gl["commits"]) == 1
    assert gl["commits"][0]["author"] == "Alice"
    assert gl["commits"][0]["added"] == 12 and gl["commits"][0]["removed"] == 3

    gs_bytes, gs_meta = p.cmd_git_show({"abs_dir": "~/Papers/repo", "sha": "a" * 12, "path": "main.tex"})
    assert gs_bytes == b"\\documentclass{article}\n"
    assert gs_meta["sha"] == "a" * 12


# ---------------------------------------------------------------------------- real TeX Live tests


@pytest.mark.skipif(not HAS_TEX, reason="TeX Live (pdflatex + latexmk) not installed")
def test_real_tex_build_include_synctex_pdf_check_thumb_and_no_leftovers(tmp_path):
    p, srv, home, _state = _make_press(tmp_path, config_extra={"auto_clean": "after_build"})
    doc = home / "Papers/real"
    (doc / "chapters").mkdir(parents=True)
    (doc / "figs").mkdir(parents=True)
    write_png(str(doc / "figs/dot.png"), 64, 48)
    (doc / "chapters/ch1.tex").write_text("\\section{First}\nHello from chapter one.\n", encoding="utf-8")
    (doc / "main.tex").write_text(
        "\\documentclass{article}\n\\usepackage{graphicx}\n\\begin{document}\n"
        "Main text.\n\\include{chapters/ch1}\n\\includegraphics{figs/dot.png}\n"
        "\\includegraphics{example-image-a}\n\\end{document}\n",
        encoding="utf-8",
    )
    # Pre-existing old leftover to verify auto_clean=after_build
    old_aux = doc / "main.aux"
    old_aux.write_text("\\relax\n", encoding="utf-8")
    old_t = time.time() - 3600
    os.utime(old_aux, (old_t, old_t))

    p.scan("first")
    # example-image-a settled by real kpsewhich
    v = srv.versions["~/Papers/real/main.tex"]
    assert not any(f["state"] == "missing" for f in v["files"])

    p.lane.start()
    try:
        job = p.lane.make_job("build", {
            "build_id": 101,
            "abs_root": "~/Papers/real/main.tex",
            "engine": "pdflatex",
            "pdf_beside": True,
        })
        p.lane.submit(job)
        assert srv.wait_build(101, timeout=60)
        b = srv.build_finishes["101"]
        assert b["status"] == "ok"
        assert b["pdf"]["pages"] >= 1
        assert b["leftovers_removed"] == 1
        assert not old_aux.exists()
        assert "~/Papers/real/chapters/ch1.tex" in b["inputs"]
        # Wait briefly for PDF + cover upload after finish
        for _ in range(50):
            if b["pdf"]["sha"] in srv.pdfs and (b["pdf"]["sha"], "cover") in srv.thumbs:
                break
            time.sleep(0.1)
        assert b["pdf"]["sha"] in srv.pdfs
        assert (b["pdf"]["sha"], "cover") in srv.thumbs

        # Zero leftovers beside source
        assert sorted(os.listdir(doc)) == ["chapters", "figs", "main.pdf", "main.tex"]
        assert sorted(os.listdir(doc / "chapters")) == ["ch1.tex"]

        # SyncTeX view & edit
        sv = p.cmd_synctex_view({"abs_root": "~/Papers/real/main.tex", "path": "main.tex", "line": 4})
        assert sv["page"] >= 1
        se = p.cmd_synctex_edit({"abs_root": "~/Papers/real/main.tex", "page": sv["page"],
                                 "x": sv["x"], "y": sv["y"] + sv["h"] / 2})
        assert se["path"] == "main.tex" and se["line"] >= 1

        # pdf_check
        pc = p.cmd_pdf_check({"abs_root": "~/Papers/real/main.tex"})
        assert pc["pages"] == b["pdf"]["pages"]
        assert len(pc["fonts"]) >= 1
        assert pc["page_size"]

        # thumb for PNG figure and PDF cover
        fig_bytes, fig_meta = p.cmd_thumb({"abs": "~/Papers/real/figs/dot.png", "kind": "figure"})
        assert fig_bytes.startswith(b"\x89PNG") and fig_meta["mime"] == "image/png"
        cov_bytes, cov_meta = p.cmd_thumb({"abs": "~/Papers/real/main.pdf", "kind": "cover"})
        assert len(cov_bytes) > 100 and cov_meta["mime"] in ("image/png", "image/jpeg")
    finally:
        p.stop()


@pytest.mark.skipif(not HAS_TEX, reason="TeX Live (pdflatex + latexmk) not installed")
def test_real_tex_build_error_reports_failed_with_partial_pdf(tmp_path):
    p, srv, home, _state = _make_press(tmp_path)
    doc = home / "Papers/broken"
    doc.mkdir(parents=True)
    (doc / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\nHello \\totallyundefinedcmd world.\n\\end{document}\n",
        encoding="utf-8",
    )
    p.lane.start()
    try:
        job = p.lane.make_job("build", {"build_id": 102, "abs_root": "~/Papers/broken/main.tex", "engine": "pdflatex"})
        p.lane.submit(job)
        assert srv.wait_build(102, timeout=60)
        b = srv.build_finishes["102"]
        assert b["status"] == "failed"
        assert b["pdf"] is not None  # partial PDF still produced and reported
        parsed = logparse.parse_log(b["log"])
        assert parsed["errors"] >= 1
    finally:
        p.stop()


@pytest.mark.skipif(not HAS_LATEXDIFF, reason="TeX Live + latexdiff not installed")
def test_real_tex_latexdiff_and_icons(tmp_path):
    p, srv, home, _state = _make_press(tmp_path)
    doc = home / "Papers/diff"
    doc.mkdir(parents=True)
    (doc / "main.tex").write_text("\\documentclass{article}\n\\begin{document}New.\\end{document}\n", encoding="utf-8")

    p.lane.start()
    try:
        job = p.lane.make_job("latexdiff", {
            "build_id": 103,
            "abs_dir": "~/Papers/diff",
            "root": "main.tex",
            "engine": "pdflatex",
            "a": [{"path": "main.tex", "text": "\\documentclass{article}\n\\begin{document}Old sentence.\\end{document}\n"}],
            "b": [{"path": "main.tex", "text": "\\documentclass{article}\n\\begin{document}New sentence.\\end{document}\n"}],
        })
        p.lane.submit(job)
        assert srv.wait_build(103, timeout=60)
        b = srv.build_finishes["103"]
        assert b["status"] == "ok" and b["pdf"] is not None
    finally:
        p.stop()

    if HAS_PDFTOCAIRO:
        ic = p.cmd_icons({"package": "fontawesome5", "items": [{"command": "\\faGithub", "name": "github", "style": None}]})
        assert "\\faGithub" in ic["svgs"]
        assert "<svg" in ic["svgs"]["\\faGithub"]
        # Second call returns cached SVG immediately
        ic2 = p.cmd_icons({"package": "fontawesome5", "items": [{"command": "\\faGithub", "name": "github", "style": None}]})
        assert ic2["svgs"]["\\faGithub"] == ic["svgs"]["\\faGithub"]


# ---------------------------------------------------------------------------- HTTP transport, daemon, service, CLI, bundle


def test_http_transport_daemon_loop_crash_resilience_and_cli(tmp_path, monkeypatch):
    srv = FakeServer(token="txk_http_test")
    home = tmp_path / "home"
    state = tmp_path / "state"
    cfg_path = tmp_path / "press.json"
    (home / "Papers/httpdoc").mkdir(parents=True)
    (home / "Papers/httpdoc/main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}HTTP test.\\end{document}\n", encoding="utf-8"
    )

    with MiniHttpServer(srv) as http:
        # 1. Start Press daemon over real HTTP transport
        p = press.Press(http.url, srv.token, home=str(home), state_dir=str(state))
        p.poll_wait = 1
        p.watch_every = 60
        p.start()
        try:
            ev_read = srv.enqueue("c1", "read", {"abs": "~/Papers/httpdoc/main.tex"})
            ev_copy = srv.enqueue("c2", "copy", {"abs": "~/Papers/httpdoc/main.tex", "to": "~/Papers/httpdoc/c.tex"})
            ev_bad = srv.enqueue("c3", "unknown_cmd", {})
            assert ev_read.wait(10)
            assert ev_copy.wait(10)
            assert ev_bad.wait(10)

            assert srv.cmd_results["c1"]["ok"] is True
            assert b"HTTP test." in srv.cmd_results["c1"]["body"]
            assert srv.cmd_results["c2"]["ok"] is True
            assert srv.cmd_results["c3"]["ok"] is False and srv.cmd_results["c3"]["code"] == "unknown"

            # Daemon is still alive after an error command
            ev_ok = srv.enqueue("c4", "folders", {"abs": "~/Papers"})
            assert ev_ok.wait(10)
            assert srv.cmd_results["c4"]["ok"] is True
        finally:
            p.stop()

        # 2. CLI login / scan / status using env overrides
        monkeypatch.setenv("TEXLOFT_PRESS_HOME", str(home))
        monkeypatch.setenv("TEXLOFT_PRESS_STATE", str(state))
        monkeypatch.setenv("TEXLOFT_PRESS_CONFIG", str(cfg_path))

        assert press.main(["login", http.url, "--key", srv.token]) == 0
        assert cfg_path.is_file()
        assert stat.S_IMODE(os.stat(cfg_path).st_mode) == 0o600
        assert press.main(["scan"]) == 0
        assert "~/Papers/httpdoc/main.tex" in srv.versions
        assert press.main(["status"]) == 0


def test_service_install_and_uninstall_linux_and_mac(tmp_path):
    home = tmp_path / "home"
    home.mkdir()

    # Linux systemd user unit
    lines_l = press.install_service(home=str(home), mac=False, execute=False, script="/opt/texloft-press")
    unit = home / ".config/systemd/user/texloft-press.service"
    assert unit.is_file()
    txt = unit.read_text(encoding="utf-8")
    assert "Restart=always" in txt and "/opt/texloft-press run" in txt
    assert any("loginctl enable-linger" in ln for ln in lines_l)
    press.uninstall_service(home=str(home), mac=False, execute=False)
    assert not unit.exists()

    # macOS launchd plist
    press.install_service(home=str(home), mac=True, execute=False, script="/opt/texloft-press")
    plist = home / "Library/LaunchAgents/com.openvibes.texloft.press.plist"
    assert plist.is_file()
    with open(plist, "rb") as f:
        data = plistlib.load(f)
    assert data["Label"] == "com.openvibes.texloft.press"
    assert data["KeepAlive"] is True
    press.uninstall_service(home=str(home), mac=True, execute=False)
    assert not plist.exists()


def test_bundle_python39_ast_and_cli_version(tmp_path):
    # All tex/*.py modules must parse with Python 3.9 grammar
    tex_dir = pathlib.Path(press.__file__).parent
    for py in sorted(tex_dir.glob("*.py")):
        ast.parse(py.read_text(encoding="utf-8"), filename=str(py), feature_version=(3, 9))

    src = bundle.build()
    ast.parse(src, filename="texloft-press", feature_version=(3, 9))

    out = tmp_path / "texloft-press"
    out.write_text(src, encoding="utf-8")
    r = subprocess.run([sys.executable, str(out), "--version"], cwd=str(tmp_path), capture_output=True, text=True)
    assert r.returncode == 0
    assert r.stdout.strip().startswith("texloft-press ")


# ---------------------------------------------------------------------------- documents other people can edit


def _limited(tmp_path, body, only, **extra):
    """A real build of ~/Papers/tide/main.tex as an editor's build would run."""
    p, srv, home, _state = _make_press(tmp_path)
    doc = home / "Papers/tide"
    doc.mkdir(parents=True)
    (home / "Papers/macros.tex").write_text("\\newcommand{\\tide}{TIDEWORD}\n", encoding="utf-8")
    (home / "Papers/private.tex").write_text("PRIVATEWORD\n", encoding="utf-8")
    (doc / "main.tex").write_text("\\documentclass{article}\n\\begin{document}\n%s\n\\end{document}\n" % body, encoding="utf-8")
    p.lane.start()
    try:
        p.lane.submit(p.lane.make_job("build", {"build_id": 1, "abs_root": "~/Papers/tide/main.tex", "engine": "pdflatex",
                                                "only": only, **extra}))
        assert srv.wait_build(1, timeout=90)
        return srv.build_finishes["1"], p, srv, home
    finally:
        p.stop()


@pytest.mark.skipif(not HAS_TEX, reason="needs TeX")
def test_limited_build_reads_only_the_listed_outside_files(tmp_path):
    ok, _p, _srv, _home = _limited(tmp_path / "a", "\\input{../macros.tex}\\tide", ["~/Papers/macros.tex"])
    if ok["sandboxed"]:
        assert ok["status"] == "ok", ok["log"][-1500:]
    else:       # without bwrap TeX itself is told to stay in the build folder, which shuts those files out too
        assert ok["status"] != "ok" and "no build sandbox" in ok["log"]
    bad, _p, srv, home = _limited(tmp_path / "b", "\\input{../macros.tex}\\tide\\input{../private.tex}", ["~/Papers/macros.tex"])
    assert bad["status"] != "ok"
    assert "PRIVATEWORD" not in bad["log"]
    # An absolute path doesn't help either, nor does running a command.
    worse, _p, _srv, _home = _limited(tmp_path / "c", "\\input{%s}" % (tmp_path / "c/home/Papers/private.tex"), [])
    assert worse["status"] != "ok" and "PRIVATEWORD" not in worse["log"]
    esc, _p, _srv, _home = _limited(tmp_path / "d", "\\immediate\\write18{touch pwned}Hi", [], shell_escape=True)
    assert esc["status"] == "ok", esc["log"][-1500:]
    assert not list((tmp_path / "d").rglob("pwned"))


def test_limited_listing_ignores_files_outside_the_list(tmp_path):
    p, _srv, home, _state = _make_press(tmp_path)
    doc = home / "Papers/tide"
    doc.mkdir(parents=True)
    for n in ("macros.tex", "private.tex", "tide/main.tex"):
        (home / "Papers" / n).write_text("x\n", encoding="utf-8")
    fs = p.guard.fs(None, (str(doc), [str(home / "Papers/macros.tex")]))
    assert fs["read"](str(doc / "main.tex")) == "x\n"
    assert fs["read"](str(home / "Papers/macros.tex")) == "x\n"
    assert fs["read"](str(home / "Papers/private.tex")) is None
    assert not fs["exists"](str(home / "Papers/private.tex"))


@pytest.mark.skipif(not HAS_TEX or not press.Tools().sandbox(), reason="needs TeX and bwrap")
def test_document_in_the_home_folder_does_not_show_the_home_folder(tmp_path):
    p, srv, home, _state = _make_press(tmp_path)
    (home / "diary.txt").write_text("DIARYWORD\n", encoding="utf-8")
    (home / "part.tex").write_text("Part.\n", encoding="utf-8")
    (home / "note.tex").write_text("\\documentclass{article}\\usepackage{verbatim}\n\\begin{document}\\input{part}\n"
                                   "\\IfFileExists{%s/diary.txt}{\\typeout{SEEN}}{\\typeout{HIDDEN}}\\end{document}\n" % home, encoding="utf-8")
    p.lane.start()
    try:
        p.lane.submit(p.lane.make_job("build", {"build_id": 1, "abs_root": "~/note.tex", "engine": "pdflatex"}))
        assert srv.wait_build(1, timeout=90)
    finally:
        p.stop()
    b = srv.build_finishes["1"]
    assert b["status"] == "ok", b["log"][-1500:]
    assert b["sandboxed"] is True
    assert "HIDDEN" in b["log"] and "SEEN" not in b["log"]


@pytest.mark.skipif(not HAS_TEX, reason="needs TeX")
def test_failed_build_keeps_the_good_pdf_beside_the_source(tmp_path):
    p, srv, home, _state = _make_press(tmp_path)
    doc = home / "Papers/keep"
    doc.mkdir(parents=True)
    src = doc / "main.tex"
    p.lane.start()
    try:
        for n, body in ((1, "Good."), (2, "Bad \\undefinedthing.")):
            src.write_text("\\documentclass{article}\n\\begin{document}%s\\end{document}\n" % body, encoding="utf-8")
            p.lane.submit(p.lane.make_job("build", {"build_id": n, "abs_root": "~/Papers/keep/main.tex", "engine": "pdflatex", "pdf_beside": True}))
            assert srv.wait_build(n, timeout=90)
            if n == 1:
                good = (doc / "main.pdf").read_bytes()
        assert srv.build_finishes["2"]["status"] == "failed"
        assert (doc / "main.pdf").read_bytes() == good
    finally:
        p.stop()


def test_new_documents_are_found_between_scans(tmp_path):
    p, srv, home, _state = _make_press(tmp_path)
    a = home / "Papers/a"
    a.mkdir(parents=True)
    (a / "main.tex").write_text("\\documentclass{article}\\begin{document}a\\end{document}\n", encoding="utf-8")
    assert not p.look_for_new()            # before the first scan there's nothing to compare with
    p.scan("first")
    assert not p.look_for_new()
    (a / "main.tex").write_text("\\documentclass{article}\\begin{document}edited\\end{document}\n", encoding="utf-8")
    assert not p.look_for_new()            # edits are the watcher's
    b = home / "Papers/b"
    b.mkdir(parents=True)
    (b / "new.tex").write_text("\\documentclass{article}\\begin{document}b\\end{document}\n", encoding="utf-8")
    assert p.look_for_new()
    for _ in range(100):
        if "~/Papers/b/new.tex" in srv.versions:
            break
        time.sleep(0.05)
    assert "~/Papers/b/new.tex" in srv.versions


def test_daily_cleaning_is_reported(tmp_path):
    p, srv, home, _state = _make_press(tmp_path, config_extra={"auto_clean": "daily"})
    doc = home / "Papers/a"
    doc.mkdir(parents=True)
    (doc / "main.tex").write_text("\\documentclass{article}\\begin{document}a\\end{document}\n", encoding="utf-8")
    p.scan("first")
    old = time.time() - 3 * 86400
    for n in ("main.aux", "main.log"):
        (doc / n).write_text("\\relax\n" if n.endswith("aux") else "This is pdfTeX, Version 3\n", encoding="utf-8")
        os.utime(doc / n, (old, old))
    p.scan("schedule")
    p.tell_cleaned(p.clean({"scope": "all", "reason": "daily"}))
    assert srv.cleaned and srv.cleaned[0]["files"] >= 1
    assert not (doc / "main.aux").exists()


@pytest.mark.skipif(not HAS_TEX, reason="needs TeX")
def test_a_pdf_from_before_goes_to_the_trash_and_comes_back_under_its_date(tmp_path):
    p, srv, home, _state = _make_press(tmp_path)
    doc = home / "Papers/sent"
    doc.mkdir(parents=True)
    (doc / "main.pdf").write_bytes(b"%PDF-1.4\n% as submitted\n%%EOF\n")
    when = time.mktime((2026, 3, 4, 12, 0, 0, 0, 0, -1))
    os.utime(doc / "main.pdf", (when, when))
    p.lane.start()
    try:
        for n in (1, 2, 3):
            (doc / "main.tex").write_text("\\documentclass{article}\n\\begin{document}Draft %d\\end{document}\n" % max(n, 2), encoding="utf-8")
            p.lane.submit(p.lane.make_job("build", {"build_id": n, "abs_root": "~/Papers/sent/main.tex", "engine": "pdflatex", "pdf_beside": True}))
            assert srv.wait_build(n, timeout=90)
            assert srv.build_finishes[str(n)]["status"] == "ok"
    finally:
        p.stop()
    # Only the one that was there before went to the trash, not the press's own earlier builds.
    assert [(e["kind"], e["reason"], e["paths"]) for e in srv.cleaned] == [("pdf", "replaced", ["~/Papers/sent/main.pdf"])]
    assert b"as submitted" not in (doc / "main.pdf").read_bytes()
    got = p.cmd_trash_restore({"id": srv.cleaned[0]["id"]})
    assert got["restored"] == 1 and got["names"] == ["~/Papers/sent/main (2026-03-04).pdf"]
    assert b"as submitted" in (doc / "main (2026-03-04).pdf").read_bytes()
    assert b"as submitted" not in (doc / "main.pdf").read_bytes()


def _pdf_text(data, tmp_path):
    f = tmp_path / "out.pdf"
    f.write_bytes(data)
    return subprocess.run(["pdftotext", "-layout", str(f), "-"], capture_output=True, text=True).stdout


@pytest.mark.skipif(not HAS_TEX or not shutil.which("pdftotext"), reason="needs TeX and pdftotext")
@pytest.mark.parametrize("way", ["bibtex", "biblatex"])
def test_citations_resolve_even_with_stale_leftovers_beside_the_source(tmp_path, way):
    if way == "biblatex" and not shutil.which("biber"):
        pytest.skip("needs biber")
    p, srv, home, _state = _make_press(tmp_path)
    doc = home / "Papers/cited"
    doc.mkdir(parents=True)
    (doc / "refs.bib").write_text("@article{kelp,author={Arden, Tomas},title={On Kelp},journal={Sea},year={2019}}\n"
                                  "@book{gull,author={Okafor, Ines},title={Gulls},publisher={Shore},year={2021}}\n", encoding="utf-8")
    cites = "Kelp \\cite{kelp} and gulls \\cite{gull}. See Section~\\ref{s:end}.\\section{End}\\label{s:end}Bye.\n"
    (doc / "main.tex").write_text("\\documentclass{article}\n" + (
        "\\begin{document}%s\\bibliographystyle{plain}\\bibliography{refs}\\end{document}\n" if way == "bibtex" else
        "\\usepackage[backend=biber]{biblatex}\\addbibresource{refs.bib}\\begin{document}%s\\printbibliography\\end{document}\n") % cites,
        encoding="utf-8")
    # Leftovers of an older draft, which cited something else and used a package that isn't loaded any more.
    (doc / "main.aux").write_text("\\relax \n\\oldcommand{1}\n", encoding="utf-8")
    (doc / "main.toc").write_text("\\oldcommand{2}\n", encoding="utf-8")
    (doc / "main.bbl").write_text("\\begin{thebibliography}{1}\n\\bibitem{old} Old.\n\\end{thebibliography}\n", encoding="utf-8")
    p.lane.start()
    try:
        p.lane.submit(p.lane.make_job("build", {"build_id": 1, "abs_root": "~/Papers/cited/main.tex"}))
        assert srv.wait_build(1, timeout=120)
    finally:
        p.stop()
    b = srv.build_finishes["1"]
    assert b["status"] == "ok", b["log"][-3000:]
    text = _pdf_text(srv.pdfs[b["pdf"]["sha"]], tmp_path)
    assert "[?]" not in text and "??" not in text and "Arden" in text and "Gulls" in text and "Old." not in text
    last = logparse.parse_log(b["last_log"])
    assert [x["message"] for x in last["problems"] if "undefined" in x["message"]] == []
    # The folder itself wasn't touched.
    assert "old" in (doc / "main.bbl").read_text(encoding="utf-8")


@pytest.mark.skipif(not HAS_TEX or not shutil.which("pdftotext"), reason="needs TeX and pdftotext")
def test_a_bbl_without_its_bib_is_still_used(tmp_path):
    p, srv, home, _state = _make_press(tmp_path)
    doc = home / "Papers/arxiv"
    doc.mkdir(parents=True)
    (doc / "main.tex").write_text("\\documentclass{article}\\begin{document}Kelp \\cite{kelp}.\\bibliographystyle{plain}"
                                  "\\bibliography{gone}\\end{document}\n", encoding="utf-8")
    (doc / "main.bbl").write_text("\\begin{thebibliography}{1}\n\\bibitem{kelp} Arden on kelp.\n\\end{thebibliography}\n", encoding="utf-8")
    p.lane.start()
    try:
        p.lane.submit(p.lane.make_job("build", {"build_id": 1, "abs_root": "~/Papers/arxiv/main.tex", "engine": "pdflatex"}))
        assert srv.wait_build(1, timeout=120)
    finally:
        p.stop()
    b = srv.build_finishes["1"]
    assert b["pdf"], b["log"][-2000:]
    text = _pdf_text(srv.pdfs[b["pdf"]["sha"]], tmp_path)
    assert "Arden on kelp" in text and "[?]" not in text


@pytest.mark.skipif(not HAS_TEX or not shutil.which("makeglossaries") or not shutil.which("pdftotext"), reason="needs TeX and makeglossaries")
def test_glossaries_are_made(tmp_path):
    p, srv, home, _state = _make_press(tmp_path)
    doc = home / "Papers/gloss"
    doc.mkdir(parents=True)
    (doc / "main.tex").write_text("\\documentclass{article}\\usepackage[acronym]{glossaries}\\makeglossaries\n"
                                  "\\newacronym{uhf}{UHF}{ultra high frequency}\\newglossaryentry{seiche}{name=seiche,description={a standing wave}}\n"
                                  "\\begin{document}The \\gls{uhf} link saw a \\gls{seiche}.\\printglossaries\\end{document}\n", encoding="utf-8")
    p.lane.start()
    try:
        p.lane.submit(p.lane.make_job("build", {"build_id": 1, "abs_root": "~/Papers/gloss/main.tex", "engine": "pdflatex"}))
        assert srv.wait_build(1, timeout=120)
    finally:
        p.stop()
    b = srv.build_finishes["1"]
    assert b["status"] == "ok", b["log"][-3000:]
    assert "standing wave" in _pdf_text(srv.pdfs[b["pdf"]["sha"]], tmp_path)


@pytest.mark.skipif(not HAS_TEX, reason="needs TeX")
def test_building_a_broken_document_again_shows_its_errors_again(tmp_path):
    p, srv, home, _state = _make_press(tmp_path)
    doc = home / "Papers/broken"
    doc.mkdir(parents=True)
    (doc / "main.tex").write_text("\\documentclass{article}\n\\begin{document}\nHi \\tetxbf{x}\n\\end{document}\n", encoding="utf-8")
    p.lane.start()
    try:
        for n in (1, 2):
            p.lane.submit(p.lane.make_job("build", {"build_id": n, "abs_root": "~/Papers/broken/main.tex", "engine": "pdflatex"}))
            assert srv.wait_build(n, timeout=120)
            b = srv.build_finishes[str(n)]
            got = logparse.parse_log(b["last_log"])
            assert b["status"] == "failed" and got["errors"] == 1 and got["problems"][0]["line"] == 3
    finally:
        p.stop()


def test_ignore_takes_names_relative_and_whole_paths(tmp_path):
    p, _srv, home, _state = _make_press(tmp_path)
    for n in ("Papers/a", "Papers/old-a", "Work/skip/deep", "Work/keep", "Else/where"):
        d = home / n
        d.mkdir(parents=True)
        (d / "main.tex").write_text("\\documentclass{article}\n\\begin{document}x\\end{document}\n", encoding="utf-8")
    w = press.Walk().run([str(home)], ["old-*", "~/Work/skip/", "Else/where"], home=str(home))
    assert sorted(os.path.relpath(t[0], str(home)) for t in w.tex) == ["Papers/a/main.tex", "Work/keep/main.tex"]


def test_a_command_sent_twice_runs_once(tmp_path):
    p, srv, _home, _state = _make_press(tmp_path)
    ran, answers = [], []
    p.handle = lambda typ, args: ran.append(typ) or {"n": len(ran)}
    ok = {"v": False}

    def answer(cmd_id, good, data, *rest):
        if not ok["v"]:
            raise OSError("no network")
        answers.append((cmd_id, data))
    p.api.answer = answer
    p.quick.submit = lambda fn, *a: fn(*a)
    cmd = {"id": "c1", "type": "scan", "args": {}}
    p.dispatch(cmd)
    ok["v"] = True
    p.dispatch(cmd)
    p.dispatch({"id": "c2", "type": "scan", "args": {}})
    assert len(ran) == 2 and answers == [("c1", {"n": 1}), ("c2", {"n": 2})]
