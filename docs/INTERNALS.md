# Texloft internals: modules and their interfaces

The API is in `CONTRACT.md`, behaviour in `docs/PRODUCT.md`. This file fixes the seams between modules, so they can be written and tested apart.
Python 3.11+ for the server; everything in `texloft_server/tex/` is **stdlib only and Python 3.9 compatible**, because it also ships inside the press.

```
texloft_server/
  app.py auth.py routes_*.py db.py bus.py config.py …   server core
  store/ …                                              library, builds, history, activity
  hub.py                                                the command channel to the presses
  ai.py  mcp_tools.py  cli.py  demo.py                  local AI, agents, command line, demo server
  grouping.py diffing.py bib.py checks.py               pure functions (no database, no network)
  demo_docs.py  templates/<id>/                         made-up LaTeX projects; built-in templates
  tex/parse.py tex/logparse.py tex/leftovers.py         pure LaTeX understanding (shared with the press)
  tex/press.py  tex/bundle.py                           the press, and the code that joins it into one file
  web/app  web/landing
```

## tex/parse.py

```python
strip_comments(text: str) -> str            # same line count; comments and verbatim-like bodies blanked
magic(text) -> dict                         # {"root": str|None, "program": str|None} from % !TEX lines
is_root(text) -> bool
deps(text) -> list[dict]                    # {"kind","command","raw","line","options"}; kind as in the contract's File.kind; raw may hold a comma list already split
graphics_paths(text) -> list[str]
closure(root_abs: str, *, read, exists, listdir, max_files=2000) -> dict
    # {"dir", "root", "files": [{"path" (rel to dir, "/"), "abs", "kind", "state" used|missing|unresolved, "used_by":[{"path","line","command"}]}]}
    # read(abs)->str|None, exists(abs)->bool, listdir(abs)->list[str] are injected, so tests need no disk
info(texts: dict[str,str], root: str) -> dict
    # title, authors[], abstract, document_class, class_options[], engine (pdflatex|xelatex|lualatex), bib (biber|bibtex|none), packages[],
    # outline[{level,title,path,line,number}], words, sections, figures, tables, equations, citations, macros,
    # cites[{key,path,line}], labels[{name,path,line}], refs[{name,path,line}], todos[{path,line,text}],
    # icons[{command,name,style,package,used_by[{path,line}],count}], kind_hint (Project.kind or "other"), boilerplate_hint bool
flatten(texts, root) -> str                 # \input expanded, for diffs
body_text(texts, root) -> str               # plain prose: commands and maths dropped, for matching and word counts
detex(s: str) -> str                        # a title or heading as readable text (accents, \LaTeX, ~, --, \textbf{…}, \thanks removed)
```

## tex/logparse.py

```python
parse_log(text: str, root_dir: str = "") -> dict   # {"problems":[Problem without "i"], "pages": int|None, "errors", "warnings", "badboxes", "missing_packages":[str]}
```
Undoes the 79-column line wrapping, follows the `(file` stack, gives a short `hint` for the common errors (undefined control sequence, missing `$`, file not found, environment ended by, missing \item, package option clash …).

## tex/leftovers.py

```python
EXTS: tuple[str,...]
scan_folder(names: list[str], root_stems: set[str], *, has_bib: Callable[[str],bool]) -> list[dict]   # {"name","ext","stem"}
```

## tex/bundle.py

`build() -> str`: `/press.py` as one file (parse, logparse, leftovers and press joined, with the version filled in). `python press.py --version` must work on 3.9.

## bib.py

```python
parse_bib(text: str, path: str) -> list[dict]      # {"key","type","title","authors","year","venue","doi","url","path","line","fields":{}}; @string, crossref, nested braces, "…" # "…"
is_preprint(entry) -> bool                         # arXiv/bioRxiv/SSRN/TechRxiv/CoRR/"preprint"/"under review"/"unpublished" with no real venue or publisher DOI
references(entries, cites, bbl: str|None=None) -> dict   # the body of GET /versions/{id}/references; \cite{*} counts every entry as cited; thebibliography \bibitem keys count as entries
```

## checks.py

```python
run(ctx: dict) -> dict   # the body of GET /versions/{id}/checks without ran_at
# ctx: info (parse.info), texts, files [File], references, problems [Problem]|None, pages, page_limit, blind, authors, fonts [{name,type,embedded}]|None, page_size|None, pdf_info {}|None, pdf "fresh|stale|missing"
```
Item ids are stable strings: `missing-files undefined-refs undefined-cites uncited duplicate-entries preprints overfull fonts todos page-limit blind paper-size unused-figures stale-pdf`. A check that passes is an `ok` item with a short positive title.

## diffing.py

```python
compare(a: str, b: str, context: int = 3) -> dict   # {"hunks": […as in the contract], "words_added", "words_removed"}
sections_changed(a: str, b: str) -> list[str]
short_change(a: str, b: str) -> str                  # plain one-line fallback for change_note without AI: "Added 2 sections, 412 words; cut 80."
```
LaTeX-aware tokens for the word spans (`\cmd`, braces, words, spaces). Must stay fast (under 1 s for two 60 KB files, and not quadratic on a 1 MB file).

## grouping.py

```python
@dataclass
class Doc: id:int; computer_id:int; path:str; closure_sha:str; modified_at:float; title:str; authors:list[str]; kind:str; document_class:str; abstract:str; sections:list[str]; text:str; words:int; git_repo:str|None; project_id:int|None; used_as_figure:bool

@dataclass
class Rules: together:list[tuple[int,int]]; apart:list[tuple[int,int]]; pinned_main:dict[int,int]   # doc ids; main by project id

group(docs, rules, *, judge=None, embed=None, cache=None) -> Result
# judge(list[Pair]) -> list[Verdict] and embed(list[str]) -> list[list[float]] are optional callables (local AI); cache is a dict-like keyed by the two closure_shas
# Result.clusters: [{"doc_ids":[…], "main": id, "order":[ids oldest first], "relations":{id:"main|draft|backup|variant"}, "labels":{id:str}, "copies":{id:[ids]}, "project_id": existing id to keep or None}]
# Result.suggestions: [{"kind":"merge","doc_ids":[a,b],"score","reason","by"}]
core_name(path) -> tuple[str, dict]                  # ("wave-paper", {"draft":12, "backup":False, …}) from stem and folders
pair_score(a, b, …) -> tuple[float, str]             # 0-1 and a plain reason ("same name, 93 % of the text")
```
Stable: running it again on the same input gives the same clusters and keeps existing project ids (the cluster holding a project's main document keeps that id).

## demo_docs.py and templates/

`write_demo(root: Path) -> None` writes the made-up LaTeX tree the demo server scans: papers with several drafts, a thesis, slides, a letter and more. `templates/<id>/template.json` = `{"name","description","kind","engine","order"}` beside `main.tex` and friends; `{{title}}` and `{{author}}` are replaced.

## hub.py (server) ↔ press

`await hub.call(computer_id, type, args, timeout=20) -> Result(data: dict, body: bytes|None)`; raises `Offline`, `Timeout`, `PressError(code, message, data)`.
Commands wait in memory per computer; the press long-polls `GET /press/poll` and runs them in a small thread pool, so a long build never blocks a file read.
