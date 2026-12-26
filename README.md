<p align="center">
  <img src="brand/icon-256.png" alt="Texloft icon" width="88" height="88">
</p>

<h1 align="center">Texloft</h1>

<p align="center">
  <strong>Every draft finds its shelf.</strong><br>
  A self-hosted home for every LaTeX document you have — across the computers where your files already live.<br>
  No cloud, no telemetry, no <code>.aux</code> litter.
</p>

<p align="center">
  <a href="https://texloft.servewell.site/"><strong>Website</strong></a> ·
  <a href="https://github.com/OpenVibes/texloft/releases/latest/download/Texloft-android.apk">Android APK</a> ·
  <a href="https://github.com/OpenVibes/texloft/releases/latest/download/Texloft_demo.mp4">Demo film</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#connect-your-computers">Press &amp; agents</a> ·
  <a href="#security-and-privacy">Security</a>
</p>

<p align="center">
  <img src="docs/shots/library-paper.png" alt="Texloft library in paper theme showing LaTeX projects standing on shelves as stacked first pages, with a revision count under each" width="100%">
</p>

LaTeX projects tend to scatter: fifteen drafts of one paper in one folder, an old copy in another repository, a `v4backup/` nobody dares delete, `.aux` and `.log` files beside every source, and a PDF that may or may not match what is on disk. Texloft scans the folders you choose on your own machines, groups the drafts and byte-identical copies of each paper into one card, builds into an isolated cache with your own TeX Live, checks a manuscript before submission, and exposes the whole library to coding agents over MCP. Your files stay in their original folders.

## Features

**Organizing and history**
- **Finds drafts where they live.** Walks the folders you choose on each computer, follows `\input`, `\include`, `\includegraphics`, `\addbibresource` and `.fls` recorder files, and never moves or renames your files.
- **Groups versions automatically.** Folds byte-identical copies into one entry ("also at…"), clusters renamed drafts (`tides_final2.tex`, `v3backup/tides.tex`) by name, body text and optional local embeddings, and remembers every merge, split or pinned main version forever.
- **Timeline and word-level compare.** Combines disk drafts, saved states from the app and git commits into one timeline. Compare any two points with a LaTeX-aware word diff or generate a marked-up PDF with `latexdiff`.
- **Shelves, deadlines and full-text search.** Stand documents on shelves, with papers for one conference side by side and every revision one tap away, track venues and page limits, and search across `.tex` and `.bib` files even when a laptop is offline.

**Writing and building**
- **PDF and source side by side.** Edit `.tex` and `.bib` files in the browser (dark and paper themes) next to a live PDF viewer with two-way SyncTeX: double-click the PDF to jump to the line, or jump from the editor into the page.
- **Zero leftovers by design.** Every build runs inside the press's own `-outdir` cache using the TeX Live already installed on that computer (`pdflatex`, `xelatex`, `lualatex`, `latexmk`, `biber`/`bibtex`). Only the PDF is copied back beside the `.tex` when a build succeeds cleanly; any previous PDF Texloft did not write is kept in trash for 30 days.
- **Readable errors.** Streams the build log live and parses errors, warnings and overfull boxes into clickable file-and-line items.

**Checking and cleaning**
- **Ready to send?** Checks missing figures and inputs, undefined references and citations, uncited and duplicate `.bib` entries, preprints (arXiv and friends) still in the bibliography, overfull boxes over 5 pt, non-embedded fonts, `TODO`/`FIXME` markers, page limits, paper size, unused figures and double-blind leaks.
- **Clean exports.** Download a zip of only the used source files, a flattened arXiv bundle (with `.bbl` and comments stripped), or a time-limited shared PDF link.
- **Safe leftover clean-up.** Finds `.aux`, `.log`, `.fls`, `.synctex.gz`, `.bbl` and other TeX build litter while opening common extensions first so your own `results.log` stays untouched. Cleaned files move to the press's trash for 30 days with one-click restore.

**Accounts, local AI and agents**
- **Private per-account libraries.** Every account has its own computers, projects, shelves and search index; admins see counts and storage only, never titles or contents. Share individual papers as viewer or editor, or lend a sandboxed Linux machine as guest build space.
- **Optional local AI through Ollama.** Everything works with AI turned off. Turn it on to judge unclear version pairs, write one-line change notes and summaries, explain build errors with a proposed diff, rewrite a selection, or ask questions grounded in source lines. Nothing leaves your server.
- **MCP server for agents.** Streamable HTTP at `/mcp` with scoped `txk_` API keys (`read` or `full`). Agents can list, read, search, edit, build, check and clean; every write is recorded in the activity log and can be undone.

## Screenshots

<table>
  <tr>
    <td width="50%">
      <img src="docs/shots/write-dark.png" alt="Texloft side-by-side editor and live PDF preview of Reading the Tides of Small Harbours in dark theme with parsed build warnings">
      <br><sub>Side-by-side source editor, parsed warnings, and live PDF (dark theme).</sub>
    </td>
    <td width="50%">
      <img src="docs/shots/compare-dark.png" alt="Texloft versions timeline and side-by-side word-level LaTeX diff between Draft 6 and Current">
      <br><sub>Version timeline and LaTeX-aware word diff between two drafts.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="docs/shots/check-dark.png" alt="Texloft Ready to send check list showing 11 passing checks and 2 warnings for duplicate and preprint bibliography entries">
      <br><sub>"Ready to send?" pre-submission check flagging duplicates and preprints.</sub>
    </td>
    <td width="50%">
      <img src="docs/shots/clean-dark.png" alt="Texloft Clean-up view listing 42 leftover TeX build files grouped by extension with a 30-day trash guarantee">
      <br><sub>Leftover clean-up with per-file preview and 30-day undoable trash.</sub>
    </td>
  </tr>
</table>

<table>
  <tr>
    <td width="25%"><img src="docs/shots/phone/library-paper.png" alt="Texloft for Android: the library in the paper theme"></td>
    <td width="25%"><img src="docs/shots/phone/read.png" alt="Texloft for Android: reading a paper's PDF in the dark theme"></td>
    <td width="25%"><img src="docs/shots/phone/versions.png" alt="Texloft for Android: the version timeline of one paper"></td>
    <td width="25%"><img src="docs/shots/phone/editor.png" alt="Texloft for Android: editing the LaTeX source"></td>
  </tr>
</table>

<sub>Screenshots show a demo library with invented papers, authors, and figures (`texloft demo`).</sub>

## Quick start

You need Docker with Compose v2 for the server (or Python 3.11+ to run directly), plus TeX Live and Python 3.9+ on each computer that holds your `.tex` files. The server container does **not** ship TeX Live.

### 1. Start the server (Docker)

```bash
git clone https://github.com/OpenVibes/texloft.git
cd texloft
```

Copy the optional environment template if you want to change the port or point at Ollama:

```bash
cp server/.env.example server/.env
```

Build and start the container:

```bash
docker compose -f server/docker-compose.yml up -d
```

Open `http://<server>:8950/app/` and create the first account. It becomes the server owner (passwords must be at least 10 characters); after that, new accounts need an invite link unless `TEXLOFT_REGISTRATION=open`.

### Or try the local demo first

Runs a throwaway server with made-up papers and an in-process press (owner `demo@example.com` / `demo-password-1`, member `ines@example.com` / `demo-password-1`):

```bash
uv venv && uv pip install -e .
```

```bash
.venv/bin/texloft demo --port 8951
```

Open `http://127.0.0.1:8951/app/` (web app) or `http://127.0.0.1:8951/api/docs` (OpenAPI docs).

## Connect your computers

Your `.tex` files stay on the machines where you write them. Each machine runs `texloft-press`, a single stdlib-only Python 3.9+ script served from your Texloft server at `/press.py`.

1. In the web app, open **Computers** and click **Add a computer**.
2. Give the computer a name (for example `Studio desk` or `Field laptop`).
3. Copy the one-line command shown on screen and run it on that machine:

```bash
mkdir -p ~/.local/bin && curl -fsS http://100.64.0.1:8950/press.py -o ~/.local/bin/texloft-press && chmod +x ~/.local/bin/texloft-press && ~/.local/bin/texloft-press login http://100.64.0.1:8950 --key txk_YOUR_PRESS_KEY && ~/.local/bin/texloft-press install-service
```

The command installs `texloft-press` into `~/.local/bin`, saves its computer-bound `txk_` key, and registers a user service (`systemd --user` on Linux or `launchd` on macOS — no `sudo`). The press calls out to the server; nothing connects into your laptop.

Check status or run a scan manually at any time:

```bash
~/.local/bin/texloft-press status
```

## Connect AI agents (MCP)

Texloft serves a stateless streamable-HTTP MCP server at `http://<server>:8950/mcp` authenticated with `Authorization: Bearer txk_...`. Read-only keys expose the 15 read tools; full keys expose all 27 tools (every write is logged and undoable).

Create a key in the web app under **Account → AI access**, or from the server CLI:

```bash
docker compose -f server/docker-compose.yml exec api texloft create-key --email you@example.com --name "Claude" --scope full
```

Connect Claude Code (use `read` scope if you only want inspection):

```bash
claude mcp add --transport http texloft http://100.64.0.1:8950/mcp --header "Authorization: Bearer txk_YOUR_KEY"
```

Codex CLI and Gemini CLI are also supported directly from the **AI access** page in the web app.

## What happened, and alerts

Lists and searches take a time range, in the API and over MCP: `from`, `to` (a date, a time, or words such as `yesterday` and `last 7 days`) and `by=created|updated`. `changes` (`GET /api/v1/changes`) tells what was made, changed or deleted in that range across all your documents, by you, an agent or Texloft itself: also builds, and what a computer found, changed or lost on disk, which the activity list doesn't show. What was deleted for good stays listed there for 30 days. The rules are in [docs/CHANGES.md](docs/CHANGES.md).

With `NOTIFY_URL` and `NOTIFY_KEY` set, Texloft posts an alert for each change in the server owner's library to that address (`POST /api/v1/alerts`); without them it sends nothing, and it never sends anything about the other accounts' libraries. Two kinds need an agent, when the owner did it: `texloft.build.failed` (a build started by hand that LaTeX couldn't finish) and `texloft.project.deadline_set`. All others are for information: `build.done`, `project.created`, `.updated`, `.merged`, `.split`, `.shared`, `.unshared`, `file.created`, `.updated`, `.deleted`, `.restored`, `version.updated`, `shelf.created`, `.deleted`, `.restored`, `suggestion.dismissed`, `.restored`, `link.created`, `.deleted`, `computer.created`, `.updated`, `.deleted`, `leftovers.deleted`, `.restored`, `pdf.restored`, `trash.restored`, `.purged`. Builds after every save and what the computers do by themselves send none.

## Settings

Set these in `server/.env` (see `server/.env.example`) or as environment variables:

| Variable | Default | What it does |
|---|---|---|
| `TEXLOFT_DATA` | `/data` | Directory for `texloft.sqlite`, stored source blobs, PDFs and thumbnails |
| `TEXLOFT_BIND` | `0.0.0.0` | Address the HTTP server binds to (`127.0.0.1` keeps it local) |
| `TEXLOFT_PORT` | `8950` | HTTP port |
| `TEXLOFT_REGISTRATION` | `invite` | After the owner signs up: `closed`, `invite`, or `open` |
| `TEXLOFT_SESSION_DAYS` | `30` | Sliding web and mobile session lifetime in days |
| `TEXLOFT_TZ` | `UTC` | Time zone for words such as `today`, e.g. `Europe/Berlin` |
| `NOTIFY_URL`, `NOTIFY_KEY` | empty | Where alerts about changes go, and the key for it; empty = off |
| `TEXLOFT_AI` | `on` | Enable optional local Ollama features (`on` or `off`) |
| `TEXLOFT_OLLAMA` | `http://127.0.0.1:11434` | Ollama base URL (reachable via `network_mode: host` in Compose) |
| `TEXLOFT_MODEL` | `qwen2.5:7b` | Ollama chat model for summaries, diffs, error explanations and Q&A |
| `TEXLOFT_EMBED_MODEL` | `bge-m3` | Ollama embedding model for matching rewritten drafts by meaning |

## How it works

```text
  browser / Android / agents (/mcp)
          │  plain HTTP over Tailscale or WireGuard
   Texloft server (FastAPI + SQLite)     ← accounts, grouping, search, PDFs, history, optional Ollama
          ▲  outbound long-poll only; nothing connects into your machines
   texloft-press (stdlib Python 3.9+)    ← your .tex folders + your local TeX Live
```

1. **Outbound only.** Each computer's `texloft-press` polls the server over HTTP; your laptop needs no open ports.
2. **Files stay put.** The server keeps paths, metadata, text sources (for search, diffs and offline reading), thumbnails and compiled PDFs. Original figures remain on your computer and stream when opened.
3. **Clean compiles.** Builds run in the press's cache directory (`-outdir`) with your machine's TeX Live, then copy only the finished PDF back beside the `.tex` (optional per computer).
4. **Honest limits.** The server image includes no TeX Live. Build sandboxing uses Bubblewrap (`bwrap`) and is available on Linux only (macOS builds run unsandboxed, and guest "Lend this computer" space is disabled without a sandbox). Local AI requires a running Ollama instance; everything works without it.

## Security and privacy

- **Plain HTTP by design.** Keep Texloft on a private network such as Tailscale or WireGuard and firewall port `8950` from the internet and LAN (or terminate TLS in front of it with `tailscale serve`).
- **Authentication.** Passwords require at least 10 characters and are hashed with `scrypt`. Web sessions (`txs_`) and API/press keys (`txk_`) are stored hashed. Cookie writes require `X-Texloft: 1`, and sign-in is rate-limited (5 failed attempts per email per 10 minutes).
- **Scoped access.** Every account's library is invisible to other accounts, including admins. Media links (`cover_url`, `pdf_url`) are signed, expire, and invalidate on password change or "Sign out everywhere".
- **Build isolation.** Builds run with `-no-shell-escape` by default and a 5-minute timeout. On Linux with `bwrap`, builds run with no network, read-only system and project folders, and only the cache directory writable.
- **No telemetry.** Zero analytics, zero external fonts or CDNs, and nothing leaves your server (even with AI enabled, calls go only to your configured Ollama endpoint).

## Clients

| Platform | How to get it | Notes |
|---|---|---|
| **Web app** | Served at `/app/` by your Texloft server | Vanilla ES modules, dark & paper themes, PDF + source split view, SyncTeX, offline reading of stored sources |
| **Android** | [Texloft-android.apk](https://github.com/OpenVibes/texloft/releases/latest/download/Texloft-android.apk) | Kotlin + Jetpack Compose (`com.openvibes.texloft`), Android 10+ (minSdk 29), dark & paper themes, PDF reader with text selection, quick source edits, builds, diffs and checks |
| **Press (Linux / macOS)** | `http://<server>:8950/press.py` | Single stdlib Python 3.9+ file; installs as a `systemd --user` unit or `launchd` LaunchAgent |

## Development

The web app uses vanilla ES modules with vendored libraries and self-hosted fonts — there is no frontend build step.

```bash
uv venv && uv pip install -e ".[test]"
```

```bash
.venv/bin/pytest -q
```

To run the Android JVM unit tests (requires JDK 21 and Android SDK 35):

```bash
cd android && ./build.sh test
```

```text
texloft/
├── CONTRACT.md             Frozen v1 REST, press and MCP contract
├── docs/
│   ├── PRODUCT.md          Product behavior and grouping/cleaning rules
│   ├── INTERNALS.md        Module boundaries and pure-function interfaces
│   └── shots/              Demo screenshots (desktop, mobile web, Android)
├── server/                 Dockerfile, docker-compose.yml, .env.example
├── texloft_server/
│   ├── app.py              FastAPI server, static mounts, /press.py, /mcp
│   ├── grouping.py         Deterministic + optional AI draft clustering
│   ├── diffing.py          LaTeX-aware word diff
│   ├── bib.py  checks.py   Bibliography parser and "Ready to send?" checks
│   ├── mcp_tools.py        27 MCP tools (read & full scopes)
│   ├── tex/                Stdlib-only Python 3.9+ parser, log parser and press
│   └── web/app/            Vanilla JS web client (dark & paper themes)
├── android/                Kotlin + Jetpack Compose Android client
├── site/                   Static landing page (GitHub Pages)
└── tests/                  Pytest suite
```

### Deeper documentation

| Doc | Contents |
|---|---|
| [docs/PRODUCT.md](docs/PRODUCT.md) | Full product behavior: discovery, grouping, building, cleaning, checks, sharing |
| [CONTRACT.md](CONTRACT.md) | Frozen v1 REST API, Press protocol and MCP tool signatures |
| [docs/CHANGES.md](docs/CHANGES.md) | Time ranges, `changes` and alerts, the same in all our apps |
| [docs/INTERNALS.md](docs/INTERNALS.md) | Server and press module interfaces |

## License

MIT License — copyright [OpenVibes](LICENSE).
