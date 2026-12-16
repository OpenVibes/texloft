"""Tests for texloft_server.demo_docs and built-in templates."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import time

import pytest

from texloft_server.bib import parse_bib, references
from texloft_server.demo_docs import write_demo
from texloft_server.grouping import Doc, Rules, group

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "texloft_server" / "templates"
EXPECTED_TEMPLATES = {
    "article",
    "ieee-paper",
    "thesis",
    "slides",
    "cv",
    "letter",
    "lecture-notes",
    "report",
}

_LEFTOVER_EXTS = (
    "aux", "log", "fls", "fdb_latexmk", "synctex.gz",
    "out", "toc", "lof", "lot", "bbl", "blg", "nav", "snm",
)
_CITE_RE = re.compile(r"\\cite[a-z]*\*?(?:\[[^\]]*\])*\{([^}]+)\}")
_TITLE_RE = re.compile(r"\\title(?:\[[^\]]*\])?\{((?:[^{}]|\{[^{}]*\})*)\}")
_CLASS_RE = re.compile(r"\\documentclass(?:\[[^\]]*\])?\{([^}]+)\}")


def _sha_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _extract_title(text: str) -> str:
    m = _TITLE_RE.search(text)
    if not m:
        return ""
    return re.sub(r"\\[A-Za-z]+\*?|[{}\\]", " ", m.group(1)).strip()


def _extract_class(text: str) -> str:
    m = _CLASS_RE.search(text)
    return m.group(1).strip() if m else ""


def test_write_demo_structure_mtimes_leftovers_and_bib(tmp_path: Path):
    now = time.time()
    write_demo(tmp_path)

    for top in ("Papers", "Thesis", "Teaching", "Personal", "Archive"):
        assert (tmp_path / top).is_dir()

    # Main paper + drafts 1..6 + v3backup + exact Archive copy
    tides_dir = tmp_path / "Papers" / "tides"
    assert (tides_dir / "tides.tex").is_file()
    for i in range(1, 7):
        assert (tides_dir / f"tides_draft{i}.tex").is_file()
    assert (tides_dir / "v3backup" / "tides.tex").is_file()
    assert (tides_dir / "figures" / "harbour_bathymetry.png").stat().st_size > 5000
    assert (tides_dir / "figures" / "sensor_waveform.png").stat().st_size > 5000

    # Exact byte-for-byte copy in Archive/tides-old-laptop/
    arch_dir = tmp_path / "Archive" / "tides-old-laptop"
    assert _sha_file(tides_dir / "tides.tex") == _sha_file(arch_dir / "tides.tex")
    assert _sha_file(tides_dir / "tides_draft3.tex") == _sha_file(arch_dir / "tides_draft3.tex")

    # Leftovers present beside tides, thesis, slides, lecture notes
    for ext in ("aux", "log", "fls", "fdb_latexmk", "synctex.gz", "out", "bbl", "blg"):
        lp = tides_dir / f"tides.{ext}"
        assert lp.is_file() and lp.stat().st_size > 50
    assert (tmp_path / "Thesis" / "coastal-dissertation" / "thesis.toc").is_file()

    # Believable modification times over the last 60 days
    all_files = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert len(all_files) >= 50
    for p in all_files:
        age_days = (now - p.stat().st_mtime) / 86400.0
        assert 0.0 <= age_days <= 62.0, f"{p} has unexpected mtime age {age_days:.1f} days"

    # Drafts grow monotonically in size from draft1 to final
    sizes = [(tides_dir / f"tides_draft{i}.tex").stat().st_size for i in range(1, 7)]
    sizes.append((tides_dir / "tides.tex").stat().st_size)
    assert sizes[0] < sizes[2] < sizes[4] < sizes[-1]

    # Bibliography counts for tides paper: 14 entries, 2 preprints, 1 duplicate, 2 uncited
    entries = parse_bib((tides_dir / "refs.bib").read_text(encoding="utf-8"), "refs.bib")
    tex = (tides_dir / "tides.tex").read_text(encoding="utf-8")
    cites = []
    for lineno, line in enumerate(tex.splitlines(), start=1):
        for m in _CITE_RE.finditer(line):
            for key in m.group(1).split(","):
                cites.append({"key": key.strip(), "path": "tides.tex", "line": lineno})
    ref_summary = references(entries, cites)
    assert ref_summary["totals"] == {
        "entries": 14,
        "cited": 12,
        "uncited": 2,
        "missing": 0,
        "preprints": 2,
        "duplicates": 1,
    }


def test_demo_docs_grouping_shapes(tmp_path: Path):
    """Verify grouping produces expected clusters, copies, variants, and merge suggestion."""
    write_demo(tmp_path)

    paths = [
        "Papers/tides/tides_draft1.tex",
        "Papers/tides/tides_draft2.tex",
        "Papers/tides/tides_draft3.tex",
        "Papers/tides/tides_draft4.tex",
        "Papers/tides/tides_draft5.tex",
        "Papers/tides/tides_draft6.tex",
        "Papers/tides/tides.tex",
        "Papers/tides/v3backup/tides.tex",
        "Archive/tides-old-laptop/tides.tex",
        "Archive/tides-old-laptop/tides_draft3.tex",
        "Papers/tides-slides/tides_slides.tex",
        "Teaching/cheat-sheets/cheat-sheet-classic.tex",
        "Teaching/cheat-sheets/cheat-sheet-compact.tex",
        "Teaching/cheat-sheets/cheat-sheet-slate.tex",
        "Teaching/cheat-sheets/cheat-sheet-blueprint.tex",
        "Papers/buoy-drift/early_notes.tex",
        "Papers/buoy-drift/buoy_telemetry.tex",
    ]
    docs: list[Doc] = []
    id_by_rel: dict[str, int] = {}
    for idx, rel in enumerate(paths, start=1):
        p = tmp_path / rel
        txt = p.read_text(encoding="utf-8")
        cls = _extract_class(txt)
        kind = "slides" if cls == "beamer" else ("cheatsheet" if "cheat-sheet" in rel else "paper")
        id_by_rel[rel] = idx
        docs.append(
            Doc(
                id=idx,
                computer_id=1,
                path=rel,
                closure_sha=_sha_file(p),
                modified_at=p.stat().st_mtime,
                title=_extract_title(txt),
                authors=["Mira Solberg"],
                kind=kind,
                document_class=cls,
                text=txt,
                words=len(txt.split()),
            )
        )

    res = group(docs, Rules())

    # 1. Tides drafts + final + v3backup in one cluster, Archive copies folded
    tides_main = id_by_rel["Papers/tides/tides.tex"]
    tides_c = next(c for c in res.clusters if tides_main in c["doc_ids"])
    assert tides_c["main"] == tides_main
    assert id_by_rel["Papers/tides/v3backup/tides.tex"] in tides_c["doc_ids"]
    assert tides_c["labels"][id_by_rel["Papers/tides/v3backup/tides.tex"]] == "Backup of v3"
    assert id_by_rel["Archive/tides-old-laptop/tides.tex"] in tides_c["copies"][tides_main]
    assert id_by_rel["Archive/tides-old-laptop/tides.tex"] not in tides_c["doc_ids"]
    assert id_by_rel["Papers/tides-slides/tides_slides.tex"] not in tides_c["doc_ids"]

    # 2. Four cheat-sheet styles form one variant cluster
    cs_id = id_by_rel["Teaching/cheat-sheets/cheat-sheet-classic.tex"]
    cs_c = next(c for c in res.clusters if cs_id in c["doc_ids"])
    assert len(cs_c["doc_ids"]) == 4
    assert all(r == "variant" for r in cs_c["relations"].values())

    # 3. Buoy paper + early_notes produce a merge suggestion
    early_id = id_by_rel["Papers/buoy-drift/early_notes.tex"]
    buoy_id = id_by_rel["Papers/buoy-drift/buoy_telemetry.tex"]
    assert any(set(s["doc_ids"]) == {early_id, buoy_id} for s in res.suggestions)


def test_builtin_templates_metadata():
    found = {p.name for p in TEMPLATES_DIR.iterdir() if p.is_dir()}
    assert found == EXPECTED_TEMPLATES
    orders = []
    for name in sorted(EXPECTED_TEMPLATES):
        tdir = TEMPLATES_DIR / name
        meta = json.loads((tdir / "template.json").read_text(encoding="utf-8"))
        for key in ("name", "description", "kind", "engine", "order"):
            assert key in meta
        assert (tdir / "main.tex").is_file()
        main_src = (tdir / "main.tex").read_text(encoding="utf-8")
        assert "{{title}}" in main_src and "{{author}}" in main_src
        orders.append(meta["order"])
    assert sorted(orders) == list(range(1, 9))


def _compile_tex(src: Path, work: Path, engine: str = "pdflatex") -> tuple[int, str, int | None, float]:
    if work.exists():
        shutil.rmtree(work)
    shutil.copytree(src.parent, work)
    for ext in _LEFTOVER_EXTS:
        for lf in work.glob(f"*.{ext}"):
            lf.unlink()
    flag = {"pdflatex": "-pdf", "xelatex": "-xelatex", "lualatex": "-lualatex"}[engine]
    proc = subprocess.run(
        ["latexmk", flag, "-interaction=nonstopmode", "-halt-on-error", src.name],
        cwd=work,
        capture_output=True,
        text=True,
        timeout=120,
    )
    log_path = work / f"{src.stem}.log"
    log = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else proc.stdout
    overfulls = [float(m.group(1)) for m in re.finditer(r"Overfull \\[hv]box \((\d+(?:\.\d+)?)pt", log)]
    max_ov = max(overfulls) if overfulls else 0.0
    pages: int | None = None
    pdf = work / f"{src.stem}.pdf"
    if pdf.exists() and shutil.which("pdfinfo"):
        info = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
        m = re.search(r"Pages:\s+(\d+)", info)
        if m:
            pages = int(m.group(1))
    return proc.returncode, log, pages, max_ov


@pytest.mark.skipif(shutil.which("latexmk") is None, reason="TeX Live / latexmk not installed")
def test_compile_all_demo_docs_and_templates(tmp_path: Path):
    demo_root = tmp_path / "demo"
    write_demo(demo_root)
    build_root = tmp_path / "builds"

    specs = [
        ("Papers/tides/tides_draft1.tex", "pdflatex", (1, 1)),
        ("Papers/tides/tides_draft2.tex", "pdflatex", (1, 3)),
        ("Papers/tides/tides_draft3.tex", "pdflatex", (2, 4)),
        ("Papers/tides/tides_draft4.tex", "pdflatex", (2, 4)),
        ("Papers/tides/tides_draft5.tex", "pdflatex", (3, 5)),
        ("Papers/tides/tides_draft6.tex", "pdflatex", (4, 6)),
        ("Papers/tides/tides.tex", "pdflatex", (4, 6)),
        ("Papers/tides/v3backup/tides.tex", "pdflatex", (2, 4)),
        ("Thesis/coastal-dissertation/thesis.tex", "pdflatex", (15, 22)),
        ("Papers/tides-slides/tides_slides.tex", "pdflatex", (10, 10)),
        ("Personal/cv/solberg_cv.tex", "pdflatex", (1, 2)),
        ("Teaching/spectral-notes/lecture04_harmonics.tex", "pdflatex", (2, 4)),
        ("Teaching/lab-report/flume_lab_report.tex", "pdflatex", (2, 4)),
        ("Teaching/cheat-sheets/cheat-sheet-classic.tex", "pdflatex", (1, 1)),
        ("Teaching/cheat-sheets/cheat-sheet-compact.tex", "pdflatex", (1, 1)),
        ("Teaching/cheat-sheets/cheat-sheet-slate.tex", "pdflatex", (1, 1)),
        ("Teaching/cheat-sheets/cheat-sheet-blueprint.tex", "pdflatex", (1, 1)),
        ("Personal/proposal/harbour_network_proposal.tex", "pdflatex", (2, 4)),
        ("Personal/cover-letter/cover_letter.tex", "pdflatex", (1, 1)),
        ("Personal/typography-essay/nordic_coast_monograph.tex", "xelatex", (1, 3)),
        ("Papers/buoy-drift/early_notes.tex", "pdflatex", (1, 3)),
        ("Papers/buoy-drift/buoy_telemetry.tex", "pdflatex", (2, 4)),
    ]

    for rel, eng, (min_p, max_p) in specs:
        src = demo_root / rel
        work = build_root / rel.replace("/", "__").replace(".tex", "")
        rc, log, pages, max_ov = _compile_tex(src, work, engine=eng)
        assert rc == 0, f"{rel} failed to compile:\n{log[-1000:]}"
        assert max_ov <= 10.0, f"{rel} has overfull box {max_ov:.1f}pt (>10pt)"
        assert not re.search(
            r"There were undefined (?:references|citations)|Citation `[^']+' on page .* undefined|Reference `[^']+' on page .* undefined",
            log,
        ), f"{rel} has undefined references/citations"
        if pages is not None:
            assert min_p <= pages <= max_p, f"{rel} produced {pages} pages (expected {min_p}..{max_p})"

    # Broken document must fail to compile
    broken_rc, _broken_log, _p, _ov = _compile_tex(
        demo_root / "Papers" / "broken-notes" / "broken.tex",
        build_root / "broken",
    )
    assert broken_rc != 0

    # All 8 built-in templates compile cleanly with placeholders substituted
    for name in sorted(EXPECTED_TEMPLATES):
        tdir = TEMPLATES_DIR / name
        meta = json.loads((tdir / "template.json").read_text(encoding="utf-8"))
        tcopy = tmp_path / "tpl_src" / name
        shutil.copytree(tdir, tcopy)
        for tex_f in tcopy.rglob("*.tex"):
            txt = tex_f.read_text(encoding="utf-8")
            txt = txt.replace("{{title}}", f"Sample {meta['name']}")
            txt = txt.replace("{{author}}", "Mira Solberg")
            tex_f.write_text(txt, encoding="utf-8")
        rc, log, _pages, max_ov = _compile_tex(
            tcopy / "main.tex", build_root / f"tpl_{name}", engine=meta["engine"]
        )
        assert rc == 0, f"template {name} failed:\n{log[-1000:]}"
        assert max_ov <= 10.0, f"template {name} overfull {max_ov:.1f}pt"
        assert not re.search(
            r"There were undefined (?:references|citations)|Citation `[^']+' on page .* undefined|Reference `[^']+' on page .* undefined",
            log,
        ), f"template {name} has undefined references/citations"
