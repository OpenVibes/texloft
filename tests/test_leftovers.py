"""Tests for texloft_server.tex.leftovers."""

from texloft_server.tex import leftovers


def test_exts_and_split_longest_match():
    assert "synctex.gz" in leftovers.EXTS
    assert "fdb_latexmk" in leftovers.EXTS
    assert "run.xml" in leftovers.EXTS
    assert "synctex(busy)" in leftovers.EXTS
    assert "bbl" in leftovers.EXTS

    assert leftovers.split("paper.synctex.gz") == ("paper", "synctex.gz")
    assert leftovers.split("paper.synctex") == ("paper", "synctex")
    assert leftovers.split("paper.synctex(busy)") == ("paper", "synctex(busy)")
    assert leftovers.split("paper.fdb_latexmk") == ("paper", "fdb_latexmk")
    assert leftovers.split("paper.run.xml") == ("paper", "run.xml")
    assert leftovers.split("my.paper.v2.aux") == ("my.paper.v2", "aux")
    assert leftovers.split(".aux") == (None, None)
    assert leftovers.split("paper.pdf") == (None, None)
    assert leftovers.split("paper.tex") == (None, None)


def test_scan_folder_matches_only_root_stems_and_rules():
    names = [
        "main.tex",
        "main.pdf",
        "main.aux",
        "main.log",
        "main.synctex.gz",
        "main.fdb_latexmk",
        "main.run.xml",
        "main.bbl",
        "other.aux",
        "notes.log",
        "_minted-main",
        "_minted-other",
        "fig1.eps",
        "fig1-eps-converted-to.pdf",
        "fig2.EPS",
        "fig2-eps-converted-to.pdf",
        "orphan-eps-converted-to.pdf",
    ]
    found = leftovers.scan_folder(names, {"main"}, has_bib=lambda stem: stem == "main")
    by_name = {x["name"]: x for x in found}

    assert set(by_name) == {
        "main.aux",
        "main.log",
        "main.synctex.gz",
        "main.fdb_latexmk",
        "main.run.xml",
        "main.bbl",
        "_minted-main",
        "fig1-eps-converted-to.pdf",
        "fig2-eps-converted-to.pdf",
    }
    assert by_name["main.synctex.gz"] == {"name": "main.synctex.gz", "ext": "synctex.gz", "stem": "main"}
    assert by_name["_minted-main"] == {"name": "_minted-main", "ext": "_minted", "stem": "main"}
    assert by_name["fig1-eps-converted-to.pdf"] == {
        "name": "fig1-eps-converted-to.pdf",
        "ext": "eps-converted-to.pdf",
        "stem": "fig1",
    }
    assert "main.pdf" not in by_name
    assert "other.aux" not in by_name
    assert "_minted-other" not in by_name
    assert "orphan-eps-converted-to.pdf" not in by_name


def test_scan_folder_keeps_bbl_when_bib_missing():
    names = ["paper.tex", "paper.aux", "paper.bbl"]
    found = leftovers.scan_folder(names, {"paper"}, has_bib=lambda _stem: False)
    assert [x["name"] for x in found] == ["paper.aux"]


def test_files_people_wrote_are_not_leftovers():
    made = leftovers.looks_made
    assert made("log", b"This is pdfTeX, Version 3.141592653-2.6-1.40.26 (TeX Live 2025)\n")
    assert made("log", b"This is LuaHBTeX, Version 1.22.0\n")
    assert not made("log", b"epoch 1 loss 0.31\n")
    assert made("out", b"\\BOOKMARK [1][-]{section.1}{Intro}{}% 1\n")
    assert made("out", b"")
    assert not made("out", b"speed 42 ms\n")
    assert made("ist", b"% makeindex style file created by the glossaries package\n")
    assert not made("ist", b"headings_flag 1\nheading_prefix \"{\\\\bf \"\n")
    assert made("aux", b"\\relax \n\\providecommand")
    assert not made("aux", b"column,a,b\n")
    assert made("ilg", b"This is makeindex, version 2.17\n")
    assert made("synctex.gz", b"\x1f\x8b\x08") and made("fls", b"PWD /x\n")
