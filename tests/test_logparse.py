"""Tests for texloft_server.tex.logparse."""

from texloft_server.tex import logparse


def test_unwrap_79_column_lines():
    # Build a synthetic wrapped log where every line is <= 79 bytes
    long_line = "LaTeX Warning: Reference `sec:very-long-label-name-that-gets-wrapped-at-79' on input line 42."
    wrapped = long_line[:79] + "\n" + long_line[79:] + "\nOutput written on main.pdf (3 pages, 12345 bytes).\n"
    res = logparse.parse_log(wrapped)
    assert res["pages"] == 3
    assert res["warnings"] == 1
    assert "sec:very-long-label-name-that-gets-wrapped-at-79" in res["problems"][0]["message"]


def test_unwrap_leaves_already_long_logs_alone():
    line = "A" * 100
    assert logparse.unwrap(line + "\nshort") == [line, "short"]


def test_file_stack_bang_errors_and_excerpts():
    log = """This is pdfTeX, Version 3.141592653
(./main.tex
(./sections/intro.tex
! Undefined control sequence.
l.17 We use \\boguscmd
                      here.
! Missing $ inserted.
<inserted text>
                $
l.22 x_1 + y_2
)
(./sections/methods.tex
! LaTeX Error: Environment foo undefined.
l.8 \\begin{foo}
)
Output written on main.pdf (4 pages, 54321 bytes).
"""
    res = logparse.parse_log(log)
    assert res["pages"] == 4
    assert res["errors"] == 3
    probs = res["problems"]
    assert probs[0]["path"] == "sections/intro.tex"
    assert probs[0]["line"] == 17
    assert "Undefined control sequence" in probs[0]["message"]
    assert "spelling" in (probs[0]["hint"] or "").lower()
    assert "\\boguscmd" in (probs[0]["excerpt"] or "")

    assert probs[1]["path"] == "sections/intro.tex"
    assert probs[1]["line"] == 22
    assert "maths" in (probs[1]["hint"] or "").lower()

    assert probs[2]["path"] == "sections/methods.tex"
    assert probs[2]["line"] == 8
    assert "Environment foo undefined" in probs[2]["message"]


def test_file_line_error_and_missing_packages_and_root_dir_stripping():
    log = """(/home/demo/paper/main.tex
/home/demo/paper/main.tex:12: LaTeX Error: File `nonexistent.sty' not found.
/home/demo/paper/ch1.tex:30: Package hyperref Error: Wrong DVI mode driver option `dvips'.
(hyperref)                because pdfTeX or LuaTeX is running in PDF mode.
/usr/share/texlive/texmf-dist/tex/latex/base/article.cls:5: LaTeX Error: Option clash for package xcolor.
No pages of output.
"""
    res = logparse.parse_log(log, root_dir="/home/demo/paper")
    assert res["pages"] == 0
    assert res["missing_packages"] == ["nonexistent"]
    assert res["errors"] == 3
    assert res["problems"][0]["path"] == "main.tex"
    assert res["problems"][0]["line"] == 12
    assert res["problems"][1]["path"] == "ch1.tex"
    assert res["problems"][1]["package"] == "hyperref"
    assert "Wrong DVI mode" in res["problems"][1]["message"]
    assert "PDF mode" in res["problems"][1]["message"]
    # Path outside root_dir is dropped (None) and line cleared
    assert res["problems"][2]["path"] is None
    assert res["problems"][2]["line"] is None
    assert "twice" in (res["problems"][2]["hint"] or "").lower()


def test_warnings_info_and_badboxes():
    log = """(./main.tex
LaTeX Warning: Citation `knuth84' on page 1 undefined on input line 14.

Package natbib Warning: Citation `smith20' on page 2 undefined on input line 33.

LaTeX Warning: Label(s) may have changed. Rerun to get cross-references right.

Package hyperref Info: Link coloring OFF on input line 9.

Overfull \\hbox (12.34pt too wide) in paragraph at lines 45--48
[]\\OT1/cmr/m/n/10 A very long unbreakable token in the paragraph

Underfull \\vbox (badness 10000) has occurred while \\output is active
)
Output written on main.pdf (2 pages).
"""
    res = logparse.parse_log(log)
    assert res["pages"] == 2
    assert res["warnings"] == 2
    assert res["badboxes"] == 2
    levels = [p["level"] for p in res["problems"]]
    assert "info" in levels  # Label(s) may have changed
    # Package Info lines are skipped
    assert not any("Link coloring OFF" in p["message"] for p in res["problems"])
    cite_warn = next(p for p in res["problems"] if "knuth84" in p["message"])
    assert cite_warn["line"] == 14
    assert cite_warn["path"] == "main.tex"
    over = next(p for p in res["problems"] if p["level"] == "badbox" and p["over_pt"] is not None)
    assert over["over_pt"] == 12.34
    assert over["line"] == 45
    assert "12.3 pt" in (over["hint"] or "")
    assert "unbreakable" in (over["excerpt"] or "")


def test_write_beside_source_and_common_hints():
    log = """(./main.tex
! I can't write on file `sections/ch1.aux'.
! LaTeX Error: \\begin{itemize} on input line 5 ended by \\end{enumerate}.
! LaTeX Error: Something's wrong--perhaps a missing \\item.
! Package minted Error: You must invoke LaTeX with the -shell-escape flag.
)
"""
    res = logparse.parse_log(log)
    assert res["errors"] == 4
    hints = [p["hint"] or "" for p in res["problems"]]
    assert "write beside the source" in hints[0].lower()
    assert "\\begin/\\end" in hints[1]
    assert "\\item" in hints[2]
    assert "shell escape" in hints[3].lower()


def test_quoted_filenames_with_spaces_in_stack():
    log = """("./my paper.tex"
! Undefined control sequence.
l.9 \\oops
)
"""
    res = logparse.parse_log(log)
    assert res["errors"] == 1
    assert res["problems"][0]["path"] == "my paper.tex"
    assert res["problems"][0]["line"] == 9


def test_bibliography_mistakes_have_a_file_and_a_line():
    got = logparse.parse_bib("This is BibTeX, Version 0.99d\nI was expecting a `,' or a `}'---line 12 of file refs.bib\n : \n"
                             "Warning--string name \"jan\" is undefined\n--line 4 of file refs.bib\n"
                             "[310] Utils.pm:411> ERROR - BibTeX subsystem: /tmp/biber_tmp_x/refs.bib_2.utf8, line 31, syntax error: found \"year\"\n"
                             "ERROR - Cannot find 'gone.bib'!\n")
    assert [(p["level"], p["path"], p["line"]) for p in got] == [("error", "refs.bib", 12), ("error", "refs.bib", 31), ("error", None, None)]


def test_ignored_errors_are_warnings():
    got = logparse.parse_log("./sec.tex:17: ignored error: Infinite glue shrinkage found in box being split [6]) (./next.tex\n"
                             "Output written on main.pdf (2 pages, 100 bytes).\n")
    assert got["errors"] == 0 and got["warnings"] == 1
    assert got["problems"][0]["message"] == "Infinite glue shrinkage found in box being split" and got["problems"][0]["line"] == 17
