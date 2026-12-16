"""Tests for texloft_server.bib."""

from texloft_server.bib import is_preprint, parse_bib, references


def test_parse_basic_and_accents_and_macros():
    bib = r"""
@string{jce = "Journal of Coastal " # "Engineering"}
@comment{This should be ignored completely @article{fake, title={Nope}}}
@preamble{"\newcommand{\noop}[1]{}"}

@article{solberg2025tides,
  author = {Solberg, Mira and {\O}sterg{\aa}rd, S{\o}ren and M{\"u}ller, J{\"u}rgen and others},
  title = {{Harbour} Dynamics in {\'E}tretat -- A New Study},
  journal = jce,
  month = oct,
  year = 2025,
  doi = {https://doi.org/10.1234/jce.2025.01},
  url = {https://example.com/tides}
}
"""
    entries = parse_bib(bib, "refs.bib")
    assert len(entries) == 1
    e = entries[0]
    assert e["key"] == "solberg2025tides"
    assert e["type"] == "article"
    assert e["title"] == "Harbour Dynamics in Étretat \u2013 A New Study"
    assert "Mira Solberg" in e["authors"]
    assert "Søren Østergård" in e["authors"]
    assert "Jürgen Müller" in e["authors"]
    assert e["authors"].endswith("et al.")
    assert e["venue"] == "Journal of Coastal Engineering"
    assert e["year"] == "2025"
    assert e["fields"]["month"] == "October"
    assert e["doi"] == "10.1234/jce.2025.01"
    assert e["url"] == "https://example.com/tides"
    assert e["path"] == "refs.bib"
    assert e["line"] == 6


def test_unbalanced_entries_skipped_and_oneline_entries():
    bib = """
@article{broken1,
  title = {This brace is never closed
  author = {Nobody}

@article{good1, title={First Good Entry}, author={Arden, Tomas}, year={2024}} @book{good2, title={Second On Same Line}, author={Okafor, Ines}, year={2023}}

@misc{broken2, title = "unterminated quote
"""
    entries = parse_bib(bib, "messy.bib")
    keys = [e["key"] for e in entries]
    assert keys == ["good1", "good2"]
    assert entries[0]["title"] == "First Good Entry"
    assert entries[1]["title"] == "Second On Same Line"


def test_crossref_and_nested_braces_and_concat():
    bib = """
@proceedings{coastal2024,
  title = {Proceedings of the {North} {Sea} Symposium},
  year = {2024},
  publisher = "Harbour " # "Press"
}

@inproceedings{arden2024buoy,
  author = {Tomas Arden},
  title = {Low-Cost {Wave} Sensors with {Nested {Braces}}},
  crossref = {coastal2024}
}
"""
    entries = parse_bib(bib, "proc.bib")
    assert len(entries) == 2
    paper = entries[1]
    assert paper["title"] == "Low-Cost Wave Sensors with Nested Braces"
    assert paper["year"] == "2024"
    assert paper["venue"] == "Proceedings of the North Sea Symposium"
    assert paper["fields"]["publisher"] == "Harbour Press"


def test_is_preprint_cases():
    bib = """
@misc{pure_arxiv,
  author = {Mira Solberg},
  title = {Draft Tides},
  eprint = {2501.00123},
  archivePrefix = {arXiv},
  year = {2025}
}
@article{published_with_arxiv,
  author = {Mira Solberg},
  title = {Published Tides},
  journal = {Journal of Harbour Science},
  eprint = {2405.09876},
  archivePrefix = {arXiv},
  year = {2024}
}
@inproceedings{conf_with_arxiv_url,
  author = {Tomas Arden},
  title = {Conference Paper},
  booktitle = {Proceedings of CoastalTech},
  url = {https://arxiv.org/abs/2402.00001},
  year = {2024}
}
@article{corr_preprint,
  author = {Ines Okafor},
  title = {CoRR Paper},
  journal = {CoRR},
  volume = {abs/2403.11111},
  year = {2024}
}
@misc{biorxiv_doi,
  author = {Ines Okafor},
  title = {Marine Algae},
  doi = {10.1101/2024.01.01.123456},
  year = {2024}
}
@misc{publisher_doi_with_arxiv_url,
  author = {Ines Okafor},
  title = {Published with DOI},
  doi = {10.1109/OCEAN.2024.555},
  url = {https://arxiv.org/abs/2401.00002},
  year = {2024}
}
@unpublished{unpub,
  author = {Mira Solberg},
  title = {Notes},
  note = {Under review}
}
"""
    by_key = {e["key"]: e for e in parse_bib(bib, "p.bib")}
    assert is_preprint(by_key["pure_arxiv"]) is True
    assert is_preprint(by_key["published_with_arxiv"]) is False
    assert is_preprint(by_key["conf_with_arxiv_url"]) is False
    assert is_preprint(by_key["corr_preprint"]) is True
    assert is_preprint(by_key["biorxiv_doi"]) is True
    assert is_preprint(by_key["publisher_doi_with_arxiv_url"]) is False
    assert is_preprint(by_key["unpub"]) is True


def test_references_cites_wildcard_duplicates_and_bbl():
    bib = """
@article{a1,
  author = {Mira Solberg},
  title = {Reading the Tides of Small Harbours},
  journal = {Harbour Review},
  year = {2024},
  doi = {10.5555/hr.2024.1}
}
@article{a1_dup,
  author = {Mira Solberg},
  title = {Reading the Tides of Small Harbours},
  journal = {Harbour Review},
  year = {2024},
  doi = {10.5555/hr.2024.1}
}
@misc{pre1,
  author = {Tomas Arden},
  title = {Early Buoy Notes},
  eprint = {2502.00001},
  archivePrefix = {arXiv},
  year = {2025}
}
"""
    entries = parse_bib(bib, "refs.bib")
    cites = [
        {"key": "a1", "path": "main.tex", "line": 12},
        {"key": "a1", "path": "main.tex", "line": 30},
        {"key": "missing_key", "path": "main.tex", "line": 44},
        {"key": "inline_ref", "path": "main.tex", "line": 50},
    ]
    bbl = r"""
\begin{thebibliography}{9}
\bibitem[Okafor 2023]{inline_ref} Ines Okafor. Harbour sensors. 2023.
\end{thebibliography}
"""
    res = references(entries, cites, bbl=bbl)
    by_key = {e["key"]: e for e in res["entries"]}
    assert by_key["a1"]["cited"] == 2
    assert by_key["a1_dup"]["duplicate_of"] == "a1"
    assert by_key["pre1"]["cited"] == 0
    assert by_key["pre1"]["preprint"] is True
    assert by_key["inline_ref"]["cited"] == 1
    assert len(res["missing"]) == 1
    assert res["missing"][0]["key"] == "missing_key"
    assert res["totals"] == {
        "entries": 4,
        "cited": 2,
        "uncited": 2,
        "missing": 1,
        "preprints": 1,
        "duplicates": 1,
    }

    # Wildcard \nocite{*} marks every entry cited and isn't listed as missing
    res_star = references(entries, [{"key": "*", "path": "main.tex", "line": 5}])
    assert res_star["totals"]["uncited"] == 0
    assert res_star["totals"]["cited"] == 3
    assert res_star["missing"] == []
