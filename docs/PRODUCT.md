# Texloft: what it is and how it behaves

**Slogan: "Every draft finds its shelf."**

Texloft is a self-hosted home for every LaTeX document you have. LaTeX projects end up scattered: fifteen
drafts of one paper in one folder, a copy of the same paper in another repo, a `v4backup/` nobody dares delete,
`.aux` and `.log` litter everywhere, and a PDF that may or may not match the source. Texloft finds all of it
where it already is, works out which files are versions of the same document, and gives each document one card
with its PDF, its sources, its figures, and its whole history. You read, edit and compile from the browser or
the phone; the files stay in their own folders on your own computers.

## Words

| Word | Meaning |
|---|---|
| **Computer** | A machine you added. It runs the **press**: one small Python program that scans, reads, writes, compiles and cleans there, with the TeX Live already installed on it. |
| **Version** | One root `.tex` file (it has `\documentclass` and a document body) on one computer, plus everything it pulls in. |
| **Project** | One logical document: one or more versions. One version is the **main** one. |
| **Copy** | A version whose whole source is byte-identical to another one. Copies are folded into that version ("also at …"), never shown as a separate draft. |
| **Shelf** | A collection of projects you make yourself. A project can be on several. |
| **Asset** | A file a version uses (figure, input, bib, class, style, font, listing), one it needs but can't find (missing), or a figure lying in its folders that nothing uses (unused). |
| **Icon** | A symbol-font glyph the source uses (`\faGithub`, `\faIcon{rocket}`, `\aiGoogleScholar`, `\ding{52}`). |
| **Build** | One compile of one version. |
| **Leftover** | A file LaTeX made and doesn't need kept (`.aux`, `.log`, `.fls`, `.synctex.gz` …). |

## Architecture

```
 browser / Android / agents (MCP)
        │  HTTP over your private network
   Texloft server (one container: FastAPI + SQLite)      ← accounts, library, search, grouping, AI, PDFs, history
        ▲  the press calls out; nothing connects in
   texloft-press on each computer (stdlib Python, user service)   ← your .tex files + TeX Live
```

The server never touches your folders: it asks the press, which only works inside the folders you gave it.
The server keeps paths and metadata, the text of the sources (for search, diffs, history and reading while the
computer is off), small thumbnails and the latest PDFs. Original figures stay on the computer and are streamed when opened.

## Finding documents

- The press walks its roots (default `~`, minus the skip list), never follows symlinks, and skips
  `node_modules .git .venv venv env __pycache__ site-packages .gradle .cache .cargo .rustup .npm .local .config .ssh
  .gnupg .Trash Library snap texmf texmf-dist .texlive* build target .next DerivedData Pods _minted*` and anything on the
  computer's own ignore list. Hidden folders are skipped except ones that are roots themselves.
- A `.tex`/`.ltx` file is a root when it has an uncommented `\documentclass` (or `\documentstyle`). `% !TEX root = …` in a
  fragment is honoured. A file that another file `\input`s is never a root.
- From a root, follow `\input \include \subfile \import \subimport \InputIfFileExists`, local `\usepackage`/`\documentclass`/`\LoadClass`/
  `\bibliographystyle`, `\bibliography \addbibresource`, `\includegraphics` (honouring `\graphicspath`, missing extensions in
  the engine's order, `\includesvg`, `\includepdf`, `overpic`), `\lstinputlisting \inputminted \verbatiminput`, `\pgfplotstableread`/
  `table {file}` in pgfplots, `\setmainfont` with a file name, `\externaldocument`. Comments and `verbatim`/`lstlisting`/`comment`
  environments are ignored. Paths resolve against the root file's folder. A macro in a path makes it "unresolved", not "missing".
- After a successful build the recorder file (`.fls`) is the truth: its `INPUT` lines inside the roots are merged in.
- Every known version file is watched (cheap mtime poll); a full walk happens every few hours and when you press Scan.

## Versions: which files are the same document

Runs on the server after each scan; deterministic first, AI only for the unclear middle.

1. **Copies.** Same hash over the normalised closure → one version with "also at" paths.
2. **Names.** Strip version words from the stem and the folder: `v2 _v3 -rev4 draft draft12 final final2 old new backup bak copy "(1)"
   committed wip camera-ready submitted revised before_… after_… dates`. Same core name in the same folder, or in a sibling/child
   folder whose name is a version word (`v4backup/`, `archive/`, `old/`), is a strong hint.
3. **Text.** MinHash over word 5-grams of the body text (macros stripped), plus containment so a short early draft still matches the
   long final one. Plus title and section-title overlap.
4. **Meaning.** If an embedding model is available, cosine of title + abstract + outline finds rewrites that share few exact words.
5. **Guards.** Never merge: different kinds (slides vs paper vs resume); a standalone figure with a paper; two documents whose only
   shared text is template boilerplate (compare after removing lines that occur in ≥ 4 unrelated documents); anything you split.
6. **The middle.** Pairs scoring between "surely" and "surely not" go to the local LLM with title, abstract, outline and a few
   differing passages; it answers JSON `{same, confidence, relation, reason}`. Confident → applied; not confident → a **suggestion**
   card ("Same document?") you accept or dismiss. No LLM → suggestions only.
7. **Variants.** Four or more root files in one folder that share a skeleton but have unrelated names (theme samples, cheat-sheet styles)
   become one project whose versions have `relation: "variant"`.

Each version gets an order (explicit numbers first, then time), a label ("Draft 12", "v4, before the rewrite"), a relation
(`main draft backup variant copy`) and, when the AI is on, one line on what changed from the version before it.
**Parts and templates.** A standalone drawing whose PDF another document includes belongs to that project and stays out of the library; loose drawings in one folder become one project named after the folder.
A document in a folder called `template(s)`, or one still full of placeholder text ("John Doe", "Paper Title"), has kind `template`: templates are kept out of the main library view and offered under New document.
A document without a `\title` is called after its file, or after its folder when the file is `main.tex`, `paper.tex` or the like.
A label only says what is known: the version's own words ("Draft 12", "v4"), else the part of the name or folder that sets it apart, else "Current" for the main one. Never an invented "Final" or "v1".

The main version is the one you pinned; else the newest one that isn't in a backup/archive folder, preferring a name without version words. Of identical copies, the one shown is in the folder that was worked on last.
**Your decisions win forever**: merge, split, pin, rename and dismiss are stored as rules keyed by computer and path, and no later scan overrides them.

Besides the files on disk, a project's timeline also shows **saved states** (Texloft keeps the sources at each save from the app and
each successful build) and, when the folder is a git repo, the **commits** that touched its files. Any two points can be compared:
a word-level text diff, or a marked-up PDF (`latexdiff`).

## Building

- Engine: `% !TEX program`, else packages (`fontspec`, `unicode-math`, `polyglossia` → XeLaTeX; `luacode`, `\directlua` → LuaLaTeX), else pdfLaTeX;
  overridable per project. `latexmk` drives it; without latexmk the press runs the engine/biber/bibtex loop itself.
- **No leftovers by design:** the build runs in the press's own cache folder (`-outdir`), so `.aux`, `.log` and friends never land beside your
  source. Only the PDF is copied back beside the `.tex`, and only after a build without errors (can be turned off per computer).
  A PDF already there that Texloft didn't write goes to the trash first, so the version you submitted last month can be brought back for 30 days.
- On Linux with `bwrap` the build runs sandboxed: no network, system folders and the project read-only, only the build folder writable, the rest
  of the home folder invisible. `-no-shell-escape` unless you turn shell escape on for that project. 5 minute limit, one build at a time per computer (a newer request
  for the same version replaces a waiting one).
- The log streams live. Errors are parsed into plain items with file and line, click to jump. The AI can explain an error and propose a patch, shown as a diff
  you accept. Nothing is changed without you.
- SyncTeX both ways: click the PDF to jump to the source line; "show in PDF" from the editor.

## Cleaning

- A leftover is a file with a known leftover extension **whose stem matches a root `.tex` in the same folder** (or `_minted-<stem>/`, or `<figure>-eps-converted-to.pdf` beside its `.eps`).
  Known: `aux log out toc lof lot lol loa fls fdb_latexmk synctex.gz synctex synctex(busy) blg bcf run.xml nav snm vrb idx ilg ind glo gls glg acn acr alg ist xdv dvi thm upa upb pre brf auxlock loe bbl`.
- Common extensions are opened first: a `.log` has to start like a TeX log, an `.ist` has to come from the glossaries package, an `.out` or `.toc` has to hold TeX commands. `results.log` beside `results.tex` with your own measurements stays.
- `.bbl` only counts when the `.bib` files it came from are still there. Never a `.pdf`, never a file git tracks, never a file changed in the last 10 minutes, never anything outside the roots.
- Cleaning **moves to the press's trash** (on the same computer), keeps it 30 days, and can be undone. You see every file and its size first.
- Automatic cleaning per computer: off (default), after each build, or daily.

## Order of versions

The main version lies on top, then newest to oldest. File names decide first (`draft9` before `draft10`, `v4` before `v5`), dates where names say nothing, because files that came through git or a zip all carry one date.
A version you rename to "v1" or "Draft 3" takes that place.

## Checks ("Ready to send?")

Missing figures and inputs; undefined references and citations; cited keys not in the `.bib`; entries nobody cites; duplicate entries;
**preprints in the bibliography** (arXiv and friends, so you can look for the published version); overfull boxes over 5 pt; fonts not embedded; `TODO/FIXME/XXX/??`;
page count against the limit you set; double-blind mode (author names, acknowledgements, "our previous work", PDF metadata); paper size; unused figures. Each item says where, and links there.

## Accounts

- Email + password. The first account is the **owner**. Others join with an invite link made by an admin.
- **Everyone's library is their own.** Computers, projects, shelves, keys, history and search belong to one account and are invisible to every other account, admins included
  (an admin sees a person's counts and storage, never titles, paths or contents). Someone else's project answers 404.
- A project can be **shared** with another account as viewer or editor. The owner can share a PDF as a link that expires.
  An editor reaches the document's own folder and nothing else on that computer: builds then read that folder plus the outside files the document used when it was shared (only on computers with a build sandbox), never run shell escape,
  and a document lying loose in a shared folder (home, Desktop, Documents, Downloads) has to get a folder of its own first.
- **Guest space:** the owner of a computer can let the other accounts on the server keep projects on it ("Lend this computer"). Each account gets its own folder in the press's private area,
  sees only that, and its builds always run in the sandbox. Without a sandbox, lending isn't offered. When the owner stops lending, those projects stay readable and become read-only.
- An admin can give an account a **storage limit**. Over it, new sources and PDFs stay on that account's computers only; nothing is deleted.
- Admins manage people, invites, roles, storage, the AI settings and the server's health.

## AI (local Ollama, optional)

Everything works without it. With it: version matching for unclear pairs, "what changed" lines, a one-paragraph summary and a kind for each project, error explanations with a patch, rewriting a selection,
questions about a document answered with the places they came from. Nothing leaves the server. The AI never writes to a file by itself.

## Agents

An MCP server at `/mcp` lets an agent list, read, search, edit, build, check and clean, with an API key (full or read-only). Every change is in the activity log with who made it, and can be undone.

## Look

Calm, dark, typographic. Ground `#0B0E11`, panels `#12161A` and `#191E23`, lines `#262D33`, text `#E8EDF0`, muted `#8C979F`. **One accent: non-photo blue `#9ADCF0`**, the pencil typesetters marked proofs with because the camera
couldn't see it. Pages are the only bright thing on screen: paper `#F6F3EC`. Success `#7FD69A`, warning `#E9C46A`, error `#F0776C`.
Flat panels, 8 px radii, hairlines. No gradients, glows, glass, pulses or coloured category bars. The signature is the **stack**: a project's cover is its real first page, with its older versions as sheets behind it. Documents **stand on boards**, and the shelves are a board too: a few of each shelf's papers stand above its name plate.
A stack opens on "17 revisions": every version side by side, the main one first, then newest to oldest. On a shelf, papers for the same conference or journal stand together behind one name plate.
The library carries no warnings: missing files, failed builds and possible duplicates wait under **Clean-up → Worth a look**, and only a deadline within two weeks is written under its document.
The web app and the phone app open where you left them: the same section, the same shelf.

On the phone, a document has one slim header: its title, what needs attention, build and a menu. Over a PDF it slides away
as you scroll down and comes back as you scroll up or tap the page. A tap on the title shows the rest of the details.

A long press on a PDF page selects text, with Android's own menu to copy, share or search it.
Settings > Reading PDFs > "Long press opens the LaTeX source" makes it jump to the source line instead.
Selecting needs Android 15, or 12 and newer with Google's system updates.
The icon is three sheets rising like steps to a loft, the top one paper-white, the two below non-photo blue.
