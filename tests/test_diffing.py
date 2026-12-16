"""Tests for texloft_server.diffing."""

import time

from texloft_server.diffing import compare, sections_changed, short_change


def test_identical_inputs():
    src = "\\section{Intro}\nHello harbour world.\n"
    res = compare(src, src)
    assert res == {"hunks": [], "words_added": 0, "words_removed": 0}
    assert sections_changed(src, src) == []
    assert short_change(src, src) == "The text is the same; only markup or comments changed."


def test_word_level_latex_spans_and_context():
    a = "\n".join(
        [
            "line 1",
            "line 2",
            "line 3",
            "line 4",
            "line 5",
            r"We measured \textbf{small} tides in \cite{solberg2024}.",
            "line 7",
            "line 8",
            "line 9",
            "line 10",
            "line 11",
        ]
    )
    b = "\n".join(
        [
            "line 1",
            "line 2",
            "line 3",
            "line 4",
            "line 5",
            r"We measured \emph{large} tides in \cite{solberg2025}.",
            "line 7",
            "line 8",
            "line 9",
            "line 10",
            "line 11",
        ]
    )
    res = compare(a, b, context=2)
    assert len(res["hunks"]) == 1
    hunk = res["hunks"][0]
    assert hunk["a_line"] == 4
    assert hunk["b_line"] == 4
    rows = hunk["rows"]
    assert [r["t"] for r in rows] == ["eq", "eq", "mod", "eq", "eq"]

    mod_row = rows[2]
    spans = mod_row["spans"]
    # Reconstruct exact original and updated lines from spans
    rebuilt_a = "".join(sp["s"] for sp in spans if sp["t"] in ("eq", "del"))
    rebuilt_b = "".join(sp["s"] for sp in spans if sp["t"] in ("eq", "add"))
    assert rebuilt_a == mod_row["a"]
    assert rebuilt_b == mod_row["b"]
    # LaTeX commands tokenized cleanly
    assert any(sp["t"] == "del" and "\\textbf" in sp["s"] for sp in spans)
    assert any(sp["t"] == "add" and "\\emph" in sp["s"] for sp in spans)
    assert res["words_added"] == 2
    assert res["words_removed"] == 2


def test_sections_changed_and_short_change():
    a = r"""
\section{Introduction}
Harbour tides vary with the moon and coastal geometry.

\section{Methods}
We placed three gauges along the stone pier.
"""
    b = r"""
\section{Introduction}
Harbour tides vary with the moon and coastal geometry.

\section{Methods}
We placed six calibrated pressure gauges along the eastern stone pier.

\section{Results}
Peak spring amplitude reached three metres.

\section{Discussion}
Local resonance explains the secondary peak.
"""
    changed = sections_changed(a, b)
    assert changed == ["Methods", "Results", "Discussion"]

    note = short_change(a, b)
    assert "Added 2 sections" in note
    assert "words" in note
    assert "cut" in note


def test_performance_60kb_and_1mb():
    # Two 60 KB files with scattered edits must finish well under 1 s
    base_lines = [f"Paragraph line {i}: tidal amplitude measurements in harbour basin {i % 17}." for i in range(900)]
    a60 = "\n".join(base_lines)
    assert len(a60) > 60_000
    mod_lines = list(base_lines)
    for idx in range(0, 900, 30):
        mod_lines[idx] = mod_lines[idx].replace("harbour", "estuary")
    mod_lines.insert(450, "A newly inserted paragraph about storm surges.")
    b60 = "\n".join(mod_lines)

    t0 = time.perf_counter()
    res60 = compare(a60, b60)
    elapsed60 = time.perf_counter() - t0
    assert elapsed60 < 1.0, f"60KB diff took {elapsed60:.2f}s"
    assert len(res60["hunks"]) > 0

    # Two ~1 MB files (both similar and completely different) must not be quadratic
    big_lines = [f"Entry {i:05d}: calibrated buoy pressure reading at station {i % 40} metres." for i in range(15_000)]
    a1m = "\n".join(big_lines)
    assert len(a1m) > 1_000_000
    b1m_lines = list(big_lines)
    b1m_lines[7500] = "Entry 07500: updated reading at station north."
    b1m = "\n".join(b1m_lines)

    t1 = time.perf_counter()
    res1m = compare(a1m, b1m)
    elapsed1m = time.perf_counter() - t1
    assert elapsed1m < 1.5, f"1MB similar diff took {elapsed1m:.2f}s"
    assert len(res1m["hunks"]) == 1

    # 1 MB completely different files
    b1m_diff = "\n".join(f"Different record {i:05d}: wind velocity sensor data {i}." for i in range(15_000))
    t2 = time.perf_counter()
    res1m_diff = compare(a1m, b1m_diff)
    elapsed1m_diff = time.perf_counter() - t2
    assert elapsed1m_diff < 2.0, f"1MB dissimilar diff took {elapsed1m_diff:.2f}s"
    assert res1m_diff["words_added"] > 0


def test_changed_words_read_as_one_edit():
    from texloft_server.diffing import _word_spans

    a = "Three practical lessons emerge directly from the six-harbour campaign. First"
    b = "Three practical lessons stand out for coastal operators. First"
    spans, _, _ = _word_spans(a, b)
    assert [s["t"] for s in spans] == ["eq", "del", "add", "eq"]
    assert "".join(s["s"] for s in spans if s["t"] != "add") == a
    assert "".join(s["s"] for s in spans if s["t"] != "del") == b
