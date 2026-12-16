"""Tests for texloft_server.tex.parse."""

import os

from texloft_server.tex import parse


def _vfs(files):
    """Build injected (read, exists, listdir) functions from {abs_path: content_str}."""
    norm = {os.path.normpath(k): v for k, v in files.items()}
    dirs = {}
    for p in norm:
        d, name = os.path.split(p)
        dirs.setdefault(d, set()).add(name)
        while d and d != os.path.dirname(d):
            parent, sub = os.path.split(d)
            dirs.setdefault(parent, set()).add(sub)
            d = parent

    def read(p):
        return norm.get(os.path.normpath(p))

    def exists(p):
        p = os.path.normpath(p)
        return p in norm or p in dirs

    def listdir(d):
        return sorted(dirs.get(os.path.normpath(d), ()))

    return {"read": read, "exists": exists, "listdir": listdir}


def test_strip_comments_escaped_percent_verb_and_verbatim_envs():
    src = "\n".join([
        r"Rate is 50\% % trailing comment",
        r"Backslash before comment \\% real comment",
        r"Inline \verb|% not a comment \input{fake}| after",
        r"\begin{verbatim}",
        r"\input{ignored_verb} % still verbatim",
        r"\end{verbatim}",
        r"\begin{lstlisting}",
        r"\includegraphics{ignored_lst}",
        r"\end{lstlisting}",
        r"\begin{comment}",
        r"\bibliography{ignored_cmt}",
        r"\end{comment}",
        r"\input{real_file}",
    ])
    stripped = parse.strip_comments(src)
    assert len(stripped.splitlines()) == len(src.splitlines())
    assert r"50\%" in stripped
    assert "trailing comment" not in stripped
    assert "real comment" not in stripped
    assert "ignored_verb" not in stripped
    assert "ignored_lst" not in stripped
    assert "ignored_cmt" not in stripped
    assert r"\input{real_file}" in stripped
    assert [d["raw"] for d in parse.deps(src)] == ["real_file"]


def test_magic_and_is_root():
    tex = "% !TEX root = ../main.tex\n% !TEX program = XeLaTeX\n\\section{Sub}\n"
    m = parse.magic(tex)
    assert m["root"] == "../main.tex"
    assert m["program"] == "xelatex"
    assert not parse.is_root(tex)

    root = "\\documentclass{article}\n\\begin{document}\nHi.\n\\end{document}\n"
    assert parse.is_root(root)
    assert not parse.is_root("% \\documentclass{article}\n\\begin{document}\nHi\n\\end{document}\n")
    assert not parse.is_root("\\documentclass{article}\n% no document body\n")


def test_deps_input_without_braces_subfile_import_bib_graphics_and_macros():
    src = r"""
\documentclass{article}
\usepackage{graphicx,subfiles,import,biblatex,listings}
\graphicspath{{figs/}{assets/}}
\addbibresource{extra.bib}
\newcommand{\myfig}[1]{\includegraphics{#1}}
\begin{document}
\input intro
\include{chapters/ch1}
\subfile{parts/p1}
\import{sub/}{piece}
\InputIfFileExists{optional.tex}{}{}
\includegraphics[width=0.5\linewidth]{plot1}
\includegraphics{\figdir/dynamic}
\lstinputlisting{code/demo.py}
\bibliography{refs_a, refs_b}
\end{document}
"""
    assert parse.graphics_paths(src) == ["figs/", "assets/"]
    got = parse.deps(src)
    raws = [(d["kind"], d["command"], d["raw"]) for d in got]
    assert ("tex", "\\input", "intro") in raws
    assert ("tex", "\\include", "chapters/ch1") in raws
    assert ("tex", "\\subfile", "parts/p1") in raws
    assert ("tex", "\\import", "sub/piece") in raws
    assert ("tex", "\\InputIfFileExists", "optional.tex") in raws
    assert ("figure", "\\includegraphics", "plot1") in raws
    assert ("figure", "\\includegraphics", "\\figdir/dynamic") in raws
    assert ("listing", "\\lstinputlisting", "code/demo.py") in raws
    assert ("bib", "\\addbibresource", "extra.bib") in raws
    assert ("bib", "\\bibliography", "refs_a") in raws
    assert ("bib", "\\bibliography", "refs_b") in raws
    # \newcommand wrapper body should NOT produce a fake "#1" dependency
    assert not any(d["raw"] == "#1" for d in got)


def test_closure_resolves_graphicspath_extensions_subimport_local_theme_and_missing():
    files = {
        "/proj/main.tex": r"""
\documentclass{beamer}
\usetheme{studio}
\usepackage{graphicx,import,biblatex}
\graphicspath{{figs/}{alt/}}
\addbibresource{refs.bib}
\begin{document}
\input intro
\import{sub/}{part}
\includegraphics{chart}
\includegraphics{missing_fig}
\includegraphics{\myvar/img}
\end{document}
""",
        "/proj/beamerthemestudio.sty": "% local beamer theme\n",
        "/proj/intro.tex": r"\section{Intro} Hello \cite{a1}." + "\n",
        "/proj/sub/part.tex": r"\subimport{nested/}{leaf}" + "\n",
        "/proj/sub/nested/leaf.tex": r"\includegraphics{local_pic}" + "\n",
        "/proj/sub/nested/local_pic.png": "",
        "/proj/figs/chart.pdf": "",
        "/proj/refs.bib": "@article{a1,title={A}}\n",
    }
    clo = parse.closure("/proj/main.tex", **_vfs(files))
    assert clo["dir"] == "/proj"
    assert clo["root"] == "main.tex"
    by_path = {f["path"]: f for f in clo["files"]}

    assert by_path["main.tex"]["kind"] == "root" and by_path["main.tex"]["state"] == "used"
    assert by_path["beamerthemestudio.sty"]["kind"] == "style" and by_path["beamerthemestudio.sty"]["state"] == "used"
    assert by_path["intro.tex"]["state"] == "used"
    assert by_path["sub/part.tex"]["state"] == "used"
    assert by_path["sub/nested/leaf.tex"]["state"] == "used"
    assert by_path["sub/nested/local_pic.png"]["state"] == "used"
    assert by_path["figs/chart.pdf"]["kind"] == "figure" and by_path["figs/chart.pdf"]["state"] == "used"
    assert by_path["refs.bib"]["kind"] == "bib" and by_path["refs.bib"]["state"] == "used"
    assert by_path["missing_fig"]["state"] == "missing"
    assert by_path["\\myvar/img"]["state"] == "unresolved"


def test_closure_engine_figure_extension_order():
    # pdfLaTeX prefers .pdf over .png; XeLaTeX prefers .pdf/.png/.eps; verify PDF chosen over PNG
    files = {
        "/p/main.tex": "\\documentclass{article}\n\\usepackage{graphicx}\n\\begin{document}\n\\includegraphics{fig}\n\\end{document}\n",
        "/p/fig.pdf": "",
        "/p/fig.png": "",
    }
    clo = parse.closure("/p/main.tex", **_vfs(files))
    used_figs = [f["path"] for f in clo["files"] if f["kind"] == "figure"]
    assert used_figs == ["fig.pdf"]

    # XeLaTeX via fontspec
    files_xe = {
        "/p/main.tex": "\\documentclass{article}\n\\usepackage{fontspec,graphicx}\n\\begin{document}\n\\includegraphics{fig}\n\\end{document}\n",
        "/p/fig.eps": "",
    }
    clo_xe = parse.closure("/p/main.tex", **_vfs(files_xe))
    assert clo_xe["engine"] == "xelatex"
    assert [f["path"] for f in clo_xe["files"] if f["kind"] == "figure"] == ["fig.eps"]


def test_info_title_nested_braces_short_title_authors_ieee_and_affil():
    tex = r"""
\documentclass[conference]{IEEEtran}
\usepackage{amsmath}
\title[Short Title]{A Study of \textbf{Wave {Dynamics}} in \LaTeX\thanks{Funded by NSF}}
\author{\IEEEauthorblockN{Alice Lin}\IEEEauthorblockA{Ocean Lab} \and \IEEEauthorblockN{Bob Patel}\IEEEauthorblockA{Coast Inst}}
\begin{document}
\maketitle
\begin{abstract}
We study waves with $E = mc^2$.
\end{abstract}
\section{Introduction}\label{sec:intro}
See Section~\ref{sec:intro} and \cite{lin2025,patel2024}. % TODO: add numbers
\begin{equation}
a + b = c
\end{equation}
\begin{figure}\caption{F}\end{figure}
\begin{table}\caption{T}\end{table}
\bibliographystyle{IEEEtran}
\bibliography{refs}
\end{document}
"""
    inf = parse.info({"main.tex": tex}, "main.tex")
    assert inf["document_class"] == "IEEEtran"
    assert inf["class_options"] == ["conference"]
    assert inf["kind_hint"] == "paper"
    assert inf["engine"] == "pdflatex"
    assert inf["bib"] == "bibtex"
    assert "Wave Dynamics" in inf["title"]
    assert "Funded" not in inf["title"]
    assert "Short Title" not in inf["title"]
    assert inf["authors"] == ["Alice Lin", "Bob Patel"]
    assert "study waves" in (inf["abstract"] or "")
    assert inf["sections"] == 1
    assert inf["figures"] == 1
    assert inf["tables"] == 1
    assert inf["equations"] >= 1
    assert {c["key"] for c in inf["cites"]} == {"lin2025", "patel2024"}
    assert [l["name"] for l in inf["labels"]] == ["sec:intro"]
    assert [r["name"] for r in inf["refs"]] == ["sec:intro"]
    assert len(inf["todos"]) == 1 and "add numbers" in inf["todos"][0]["text"]


def test_info_author_and_affil_and_biblatex():
    tex = r"""
\documentclass{article}
\usepackage{authblk,biblatex}
\addbibresource{lib.bib}
\title{Hydrology Notes}
\author[1]{Carol Meyer}
\author[2]{David Okafor}
\affil[1]{River Institute}
\begin{document}
\section{Summary}
Plain text.
\end{document}
"""
    inf = parse.info({"main.tex": tex}, "main.tex")
    assert inf["bib"] == "biber"
    assert inf["authors"] == ["Carol Meyer", "David Okafor"]


def test_info_beamer_frames_and_slides_kind():
    tex = r"""
\documentclass{beamer}
\title{Weekly Seminar}
\begin{document}
\section{Motivation}
\begin{frame}{Why It Matters}
First bullet.
\end{frame}
\begin{frame}
\frametitle{Architecture}
Second bullet.
\end{frame}
\end{document}
"""
    inf = parse.info({"slides.tex": tex}, "slides.tex")
    assert inf["kind_hint"] == "slides"
    titles = [o["title"] for o in inf["outline"]]
    assert "Motivation" in titles
    assert "Why It Matters" in titles
    assert "Architecture" in titles


def test_info_icons_fontawesome_academicons_pifont_bbding_marvosym():
    tex = r"""
\documentclass{moderncv}
\usepackage{fontawesome5,academicons,pifont,bbding,marvosym}
\begin{document}
\faGithub\ \faIcon[regular]{bell}\ \faIcon{rocket}\ \aiGoogleScholar\ \ding{52}\ \Checkmark\ \Telefon
\end{document}
"""
    inf = parse.info({"cv.tex": tex}, "cv.tex")
    assert inf["kind_hint"] == "resume"
    by_cmd = {ic["command"]: ic for ic in inf["icons"]}
    assert "\\faGithub" in by_cmd and by_cmd["\\faGithub"]["package"] == "fontawesome5"
    assert "\\faIcon[regular]{bell}" in by_cmd and by_cmd["\\faIcon[regular]{bell}"]["style"] == "regular"
    assert "\\faIcon{rocket}" in by_cmd and by_cmd["\\faIcon{rocket}"]["name"] == "rocket"
    assert "\\aiGoogleScholar" in by_cmd and by_cmd["\\aiGoogleScholar"]["package"] == "academicons"
    assert "\\ding{52}" in by_cmd and by_cmd["\\ding{52}"]["package"] == "pifont"
    assert "\\Checkmark" in by_cmd and by_cmd["\\Checkmark"]["package"] == "bbding"
    assert "\\Telefon" in by_cmd and by_cmd["\\Telefon"]["package"] == "marvosym"

    # Fontawesome 4 compatibility
    tex4 = "\\documentclass{article}\n\\usepackage{fontawesome}\n\\begin{document}\n\\faEnvelope\n\\end{document}\n"
    inf4 = parse.info({"a.tex": tex4}, "a.tex")
    assert any(ic["package"] == "fontawesome" and ic["command"] == "\\faEnvelope" for ic in inf4["icons"])


def test_kind_hints_for_all_document_types():
    cases = [
        (r"\documentclass{book}\title{Doctoral Thesis}\begin{document}\chapter{One}Text\end{document}", "thesis"),
        (r"\documentclass{book}\title{Linear Algebra}\begin{document}\chapter{One}Text\end{document}", "book"),
        (r"\documentclass{report}\title{Lab Report}\begin{document}\chapter{One}Text\end{document}", "report"),
        (r"\documentclass{letter}\begin{document}\begin{letter}{To}\opening{Hi}\closing{Bye}\end{letter}\end{document}", "letter"),
        (r"\documentclass{standalone}\begin{document}Drawing\end{document}", "figure"),
        (r"\documentclass{tikzposter}\begin{document}Poster\end{document}", "poster"),
        (r"\documentclass{article}\usepackage[margin=0.4cm]{geometry}\usepackage{multicol}\begin{document}\begin{multicols}{3}Tips\end{multicols}\end{document}", "cheatsheet"),
        (r"\documentclass{article}\title{Grant Proposal for Ocean Sensors}\begin{document}\section{Aim}Plan.\end{document}", "proposal"),
        (r"\documentclass{acmart}\title{Fast Scans}\begin{document}\section{Intro}Paper.\end{document}", "paper"),
    ]
    for src, expected in cases:
        inf = parse.info({"main.tex": src}, "main.tex")
        assert inf["kind_hint"] == expected, f"Expected {expected}, got {inf['kind_hint']} for {src[:60]}"


def test_flatten_body_text_detex_and_boilerplate():
    texts = {
        "main.tex": "\\documentclass{article}\n\\begin{document}\nFirst \\input{sec} End.\n\\end{document}\n",
        "sec.tex": "Middle $x^2 + y^2$ \\textbf{bold} text.\n",
    }
    flat = parse.flatten(texts, "main.tex")
    assert "First" in flat and "Middle" in flat and "End." in flat

    body = parse.body_text(texts, "main.tex")
    assert "First" in body and "Middle" in body and "bold" in body and "End." in body
    assert "\\textbf" not in body and "x^2" not in body

    assert parse.detex(r"Caf\'e -- \textbf{Na\"ive}~\LaTeX\thanks{skip}") == "Café – Naïve LaTeX"

    tmpl = "\\documentclass{article}\n\\title{Paper Title}\n\\author{John Doe}\n\\begin{document}\nLorem ipsum dolor sit amet.\n\\end{document}\n"
    assert parse.info({"main.tex": tmpl}, "main.tex")["boilerplate_hint"] is True


def test_a_heading_that_ends_in_a_colon_keeps_its_second_line():
    body = r"\documentclass{article}\begin{document}{\LARGE\bfseries %s}\\[6pt] Text.\end{document}"
    two = parse.info({"main.tex": body % r"Granite and Timber:\\A Short Note"}, "main.tex")
    assert two["title"] == "Granite and Timber: A Short Note"
    assert parse.info({"main.tex": body % "Granite and Timber:"}, "main.tex")["title"] == "Granite and Timber"
