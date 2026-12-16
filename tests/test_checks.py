"""Tests for texloft_server.checks."""

from texloft_server.checks import run

EXPECTED_IDS = [
    "missing-files",
    "undefined-refs",
    "undefined-cites",
    "uncited",
    "duplicate-entries",
    "preprints",
    "overfull",
    "fonts",
    "todos",
    "page-limit",
    "blind",
    "paper-size",
    "unused-figures",
    "stale-pdf",
]


def _clean_ctx():
    return {
        "info": {
            "labels": [{"name": "sec:intro", "path": "main.tex", "line": 10}],
            "refs": [{"name": "sec:intro", "path": "main.tex", "line": 22}],
            "todos": [],
            "authors": ["Mira Solberg"],
            "class_options": ["a4paper"],
        },
        "texts": {
            "main.tex": "\\documentclass[a4paper]{article}\n\\section{Intro}\\label{sec:intro}\nSee \\ref{sec:intro}.\n"
        },
        "files": [
            {"path": "main.tex", "kind": "root", "state": "used", "used_by": []},
            {"path": "fig.png", "kind": "figure", "state": "used", "used_by": [{"path": "main.tex", "line": 12}]},
        ],
        "references": {
            "entries": [
                {"key": "solberg2024", "cited": 1, "preprint": False, "duplicate_of": None, "path": "refs.bib", "line": 1}
            ],
            "missing": [],
            "totals": {"entries": 1, "cited": 1, "uncited": 0, "missing": 0, "preprints": 0, "duplicates": 0},
        },
        "problems": [],
        "pages": 6,
        "page_limit": 8,
        "blind": False,
        "authors": ["Mira Solberg"],
        "fonts": [{"name": "CMR10", "type": "Type 1", "embedded": True}],
        "page_size": "595 x 842 pts (A4)",
        "pdf_info": {"Author": "Mira Solberg"},
        "pdf": "fresh",
    }


def test_all_checks_pass():
    res = run(_clean_ctx())
    assert res["built"] is True
    ids = [it["id"] for it in res["items"]]
    assert ids == EXPECTED_IDS
    assert res["totals"] == {"error": 0, "warning": 0, "info": 0, "ok": 14}


def test_every_failure_mode():
    ctx = {
        "info": {
            "labels": [{"name": "sec:one", "path": "main.tex", "line": 5}],
            "refs": [{"name": "sec:missing", "path": "main.tex", "line": 18}],
            "todos": [{"path": "main.tex", "line": 20, "text": "Finish table"}],
            "authors": ["Mira Solberg"],
            "class_options": ["a4paper"],
        },
        "texts": {
            "main.tex": (
                "\\documentclass[a4paper]{article}\n"
                "\\author{Mira Solberg}\n"
                "\\section{Intro}\n"
                "As shown in our previous work, Mira Solberg measured tides.\n"
                "% FIXME: tighten paragraph\n"
                "See Section ?? for details.\n"
                "\\section*{Acknowledgments}\n"
                "Funded by the Coastal Board.\n"
            )
        },
        "files": [
            {"path": "missing_fig.png", "kind": "figure", "state": "missing", "used_by": [{"path": "main.tex", "line": 9}]},
            {"path": "old_plot.png", "kind": "figure", "state": "unused", "used_by": []},
        ],
        "references": {
            "entries": [
                {"key": "e1", "cited": 1, "preprint": True, "duplicate_of": None, "path": "refs.bib", "line": 1},
                {"key": "e2", "cited": 0, "preprint": False, "duplicate_of": "e1", "path": "refs.bib", "line": 10},
            ],
            "missing": [
                {"key": "c1", "used_by": [{"path": "main.tex", "line": 11}]},
                {"key": "c2", "used_by": [{"path": "main.tex", "line": 12}]},
                {"key": "c3", "used_by": [{"path": "main.tex", "line": 13}]},
            ],
        },
        "problems": [
            {"level": "badbox", "path": "main.tex", "line": 30, "message": "Overfull \\hbox (14.2pt too wide)", "over_pt": 14.2},
            {"level": "badbox", "path": "main.tex", "line": 35, "message": "Overfull \\hbox (2.1pt too wide)", "over_pt": 2.1},
        ],
        "pages": 10,
        "page_limit": 8,
        "blind": True,
        "authors": ["Mira Solberg"],
        "fonts": [
            {"name": "CMR10", "type": "Type 1", "embedded": True},
            {"name": "Helvetica", "type": "Type 1", "embedded": False},
        ],
        "page_size": "612 x 792 pts (letter)",
        "pdf_info": {"Author": "Mira Solberg"},
        "pdf": "stale",
    }

    res = run(ctx)
    by_id = {it["id"]: it for it in res["items"]}

    assert by_id["missing-files"]["level"] == "error"
    assert by_id["undefined-refs"]["level"] == "warning"
    assert by_id["undefined-cites"]["title"] == "3 citations have no entry in the .bib"
    assert by_id["uncited"]["level"] == "info"
    assert by_id["duplicate-entries"]["level"] == "warning"
    assert by_id["preprints"]["level"] == "warning"
    assert by_id["overfull"]["level"] == "warning"
    assert "1 overfull box" in by_id["overfull"]["title"]  # only >5pt counts
    assert by_id["fonts"]["level"] == "warning"
    assert by_id["todos"]["level"] == "warning"
    assert len(by_id["todos"]["where"]) >= 3
    assert by_id["page-limit"]["level"] == "error"
    assert "2 over" in by_id["page-limit"]["title"]
    assert by_id["blind"]["level"] == "error"
    assert "PDF metadata" in by_id["blind"]["detail"]
    assert by_id["paper-size"]["level"] == "warning"
    assert by_id["unused-figures"]["level"] == "info"
    assert by_id["stale-pdf"]["level"] == "warning"

    assert sum(res["totals"].values()) == len(EXPECTED_IDS)


def test_unbuilt_document():
    ctx = {
        "info": {},
        "texts": {},
        "files": [],
        "references": {"entries": [], "missing": []},
        "problems": None,
        "pages": None,
        "page_limit": 6,
        "blind": False,
        "authors": [],
        "fonts": None,
        "page_size": None,
        "pdf_info": None,
        "pdf": "missing",
    }
    res = run(ctx)
    assert res["built"] is False
    by_id = {it["id"]: it for it in res["items"]}
    assert by_id["overfull"]["level"] == "info"
    assert by_id["fonts"]["level"] == "info"
    assert by_id["paper-size"]["level"] == "info"
    assert by_id["stale-pdf"]["level"] == "info"
    assert by_id["page-limit"]["level"] == "info"


def test_texlive_shipped_example_images_not_missing():
    ctx = _clean_ctx()
    ctx["files"] = [
        {"path": "main.tex", "kind": "root", "state": "used", "used_by": []},
        {"path": "example-image", "kind": "figure", "state": "missing", "used_by": [{"path": "main.tex", "line": 10}]},
        {"path": "example-image-a.png", "kind": "figure", "state": "missing", "used_by": [{"path": "main.tex", "line": 12}]},
        {"path": "figures/example-image-16x9.pdf", "kind": "figure", "state": "missing", "used_by": [{"path": "main.tex", "line": 14}]},
        {"path": "example-grid-100x100pt", "kind": "figure", "state": "missing", "used_by": [{"path": "main.tex", "line": 16}]},
    ]
    res = run(ctx)
    by_id = {it["id"]: it for it in res["items"]}
    assert by_id["missing-files"]["level"] == "ok"

    # Real missing figure alongside example-image still gets reported alone
    ctx["files"].append(
        {"path": "real_missing.png", "kind": "figure", "state": "missing", "used_by": [{"path": "main.tex", "line": 20}]}
    )
    res2 = run(ctx)
    by_id2 = {it["id"]: it for it in res2["items"]}
    assert by_id2["missing-files"]["level"] == "error"
    assert by_id2["missing-files"]["title"] == "1 missing file"
    assert "real_missing.png" in by_id2["missing-files"]["detail"]

