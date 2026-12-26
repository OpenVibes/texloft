# Texloft API contract (v1)

**Frozen.** From here on only *optional* fields may be added. Existing names, types and meanings do not change. The web app, the
Android app, the press and the MCP server are written against this file. Behaviour is described in `docs/PRODUCT.md`.

Base `http(s)://<server>:8950`. Everything is under `/api/v1` unless noted. JSON in, JSON out. Errors are `{"detail": "<readable message>"}` plus
optional `code` and extra fields, with `401` not signed in, `403` not allowed, `404` (also: exists but isn't yours), `409` conflict, `422` invalid body, `423` the
computer is offline (`code:"offline"`) or isn't lent to you any more (`code:"not_lent"`), `429` throttled, `504` the computer didn't answer in time (`code:"timeout"`).

## Conventions

- Timestamps are ISO-8601 UTC (`2026-12-14T09:30:00Z`); the press API uses epoch seconds. Ids are integers. `null` = unknown/none.
- Computer paths are shown with the home folder as `~`. A **file path inside a version** (`path` in file calls) is relative to the version's folder
  (`dir`), with `/`, and may start with `../` only if that file is already one of the version's files.
- `sha` is the lowercase hex SHA-256 of a file's bytes.
- Lists that page return `next_cursor` (string|null); pass it back as `cursor`.
- Since 0.2.3 lists and searches take `from`, `to` and most also `by=created|updated` ([docs/CHANGES.md](docs/CHANGES.md)); what can't be read is a `400`. Without them they answer as before.

### Auth

| Token | Prefix | Use |
|---|---|---|
| session | `txs_` | Web and apps. `Authorization: Bearer txs_…` or the `txs` cookie. 30 days, sliding. |
| key `full` | `txk_` | Everything the person can do, except managing accounts and other keys. |
| key `read` | `txk_` | `GET`s and the read tools of `/mcp`. Writes answer `403 "This API key is read-only."` |
| key `press` | `txk_` | Bound to one computer. Only `/api/v1/press/*`; refused elsewhere, and other tokens are refused there. |

- Cookie-authenticated writes must send `X-Texloft: 1`. Bearer writes don't need it.
- First account = `owner`. After that `POST /auth/register` needs an invite token, unless `TEXLOFT_REGISTRATION=open`.
- 5 wrong sign-ins per email per 10 min → `429`. Passwords: at least `password_min` characters (10, from `/auth/state`); every client shows that number.
- Tokens are stored hashed; passwords with scrypt.

### Signed links

`cover_url`, `pdf_url`, `thumb_url`, `svg_url` are root-relative signed URLs (`?v=&exp=&sig=`), valid for at least a day, usable in `<img>`, pdf.js and players without a header. The same routes
also accept a session or key. They stop working when the owner changes the password or signs out everywhere.

## Objects

### User
`{id, email, name, role "owner|admin|member", disabled bool, created_at, last_seen_at|null}`

### Computer
```
id, name, os "linux|mac|other", mine bool (false = lent to you), owner string|null (name, when lent),
roots [string], ignore [string] (a name `old-*`, a path below a root `Work/old`, or a whole path `~/Work/old`; `*` works in all), enabled bool,
online bool (seen in the last 60 s), last_seen|null, press_version|null,
tex {engines ["pdflatex","xelatex","lualatex"], latexmk bool, biber bool, synctex bool, latexdiff bool, distribution "TeX Live 2025"|null, sandbox bool}|null,
auto_scan_hours number (default 6, 0 = only by hand), watch bool (default true), auto_clean "off|after_build|daily", pdf_beside bool (default true),
lent bool (other accounts may keep projects here; only settable when tex.sandbox), scanning bool, last_scan Scan|null,
counts {projects, versions, files, leftovers, leftover_bytes, trash_bytes}, key_prefix, created_at, updated_at (its settings or key)
```

### Scan
`{id, computer_id, trigger "button|schedule|first|watch|cli", status "running|done|failed", started_at, finished_at|null, counts {folders, tex_files, versions, added, changed, removed, files}, error|null, created_at (= started_at), updated_at (= finished_at, else started_at)}`

### Project
```
id, title, kind "paper|thesis|report|slides|resume|notes|letter|proposal|book|poster|cheatsheet|figure|template|other", kind_by "rule|ai|you",
summary|null, role "owner|editor|viewer", owner_name|null (when shared with you), shared_with int,
status "none|drafting|review|submitted|accepted|published|rejected|archived", deadline "YYYY-MM-DD"|null, venue|null, page_limit int|null, blind bool,
engine "auto|pdflatex|xelatex|lualatex", shell_escape bool, auto_build bool,
note string (markdown), tags [string], shelf_ids [int], starred bool, hidden bool,
main_version_id, main_pinned bool, versions_count (without copies), copies_count,
computers [{id,name,online}], path (main version's root file), authors [string],
part_of {project_id, title}|null (a drawing another project includes; optional), pages int|null, words int|null, figures int, missing int, errors int, warnings int (from the last build of main),
pdf "fresh|stale|missing|building|failed", cover_url|null, updated_at (newest source change), built_at|null, created_at, suggestions int
```

### Version
```
id, project_id, computer_id, computer, dir, root (file name, or a path below dir), path (dir/root), title, authors [string], label, label_by "rule|ai|you",
relation "main|draft|backup|variant", ordinal int (1 = oldest), document_class, class_options [string], engine (what "auto" means here), bib "biber|bibtex|none",
words, sections int, figures int, tables int, equations int, citations int, pages|null,
files int, missing int, size (bytes of all its files), modified_at (its newest own change: a bibliography or figure that other versions also use doesn't count), pdf "fresh|stale|missing|building|failed", pdf_url|null, pdf_sha|null, pdf_at|null, cover_url|null,
last_build BuildBrief|null, change_note|null ("what changed since the version before"), copies [{computer_id, computer, path, modified_at}], git {repo, branch}|null,
online bool, removed bool (gone from disk; its last sources and PDF are still here), created_at (when Texloft found it), updated_at
```
`VersionDetail` = Version + `outline [{level 0-6, title, path, line, number|null}]`, `abstract|null`, `packages [string]`, `macros int`, `todos [{path,line,text}]`.

### File (of a version)
```
path, kind "root|tex|bib|class|style|bst|figure|font|data|listing|other", size|null, sha|null, modified_at|null, mime,
state "used|missing|unresolved|unused", editable bool, stored bool (text kept on the server, readable offline),
used_by [{path, line, command}], meta {width?, height?, pages?, format?}, thumb_url|null, found [string] (for missing: same-named files seen elsewhere in the roots; only the owner of the project gets it)
```

### Icon
`{command "\\faGithub", name "github", style "solid|regular|brands|…"|null, package "fontawesome5", used_by [{path,line}], count, svg_url|null}`

### Build
```
id, version_id, project_id, status "queued|running|ok|failed|cancelled|timeout", trigger "button|auto|agent|compare|check", engine, requested_by string,
queued_at, started_at|null, seconds number|null, pages|null, pdf_url|null, pdf_sha|null, sandboxed bool,
errors int, warnings int, badboxes int, leftovers_removed int, created_at (= queued_at), updated_at (its last step), problems [Problem] (only in GET /builds/{id})
```
`BuildBrief` = the first rows without `problems`.
`Problem` = `{i int, level "error|warning|badbox|info", path|null, line|null, message, hint|null, excerpt|null, package|null, over_pt number|null}`

### Moment (project timeline)
`{key string, type "version|state|commit", at, title, detail|null, version_id, by "you|agent name|press|git author"|null, sha|null, main bool, restorable bool, words|null, added int|null, removed int|null}`
`key` looks like `v12`, `s98` or `g12:ab12cd3` and is what `/compare` takes.

### Suggestion
`{id, kind "merge|split", projects [{id,title,path,cover_url}], versions [int], score 0-1, reason, by "rule|ai", created_at}`

### Leftover
`{path (~), size, modified_at, ext, stem, computer_id, project_id|null}`

### TrashEntry
`{id, computer_id, computer, at, files int, bytes, reason "button|after_build|daily|agent|replaced", why (the reason in words), paths [string] (≤ 50), expires_at, project_id|null, kind "leftovers|file|pdf", created_at (= at)}` (`pdf`, reason `replaced`: a PDF beside the source that Texloft didn't write, kept when a build put a new one there)

### Activity
`{id, at, who, via "web|app|api|mcp|cli|press", action, label (the action in words, "Shared a document"), target, project_id|null, detail {}, can_undo bool, undone bool}`

## Public

| | |
|---|---|
| `GET /health` | `{app:"texloft", version, ok:true}` |
| `GET /auth/state` | `{needs_owner, registration "closed|invite|open", password_min 10, version}` |
| `GET /press.py` (root path) | the press: one stdlib-only Python 3.9+ file, `text/x-python` |
| `GET /s/{token}` (root path), `GET /s/{token}/pdf` | a shared PDF: small page with the viewer, and the file. `404` when expired or revoked. |
| `GET /api/docs`, `/` landing, `/app/` web app | |

## Accounts

- `POST /auth/register {email, password, name?, invite?}`, `POST /auth/login {email, password, device?}` → `{token, user}`; set the cookie.
- `GET /auth/invite/{token}` → `{email|null, role, invited_by, expires_at}`. `POST /auth/reset {token, password}` → `{token, user}`.
- `POST /auth/logout`; `POST /auth/logout-all` (every session and key). `GET /auth/me` → `{user}`; `PATCH /auth/me {name}`; `POST /auth/password {current, new}`.
- `GET /auth/sessions` → `{sessions:[{id, name, created_at, last_used_at, current}]}`; `DELETE /auth/sessions/{id}`.
- `GET /keys` → `{keys:[{id, name, scope, prefix, created_at, last_used_at|null}]}` (press keys aren't listed); `POST /keys {name, scope "full|read"}` → `{key, token}` (shown once); `DELETE /keys/{id}`. Sessions only.

### Admin (owner and admins, sessions only)

- `GET /admin/people` → `{people:[User + {computers, projects, versions, bytes, guest_bytes, keys}], invites:[{id, email|null, role, created_at, expires_at, invited_by}]}` (counts only, no titles or paths).
- `PATCH /admin/people/{id} {role?, disabled?, quota_mb? (0 = none)}`; `DELETE /admin/people/{id} {confirm_email}` (their library leaves the server; files on computers stay). The owner can't be changed or removed; only the owner can make admins.
- `POST /admin/invites {email?, role "admin|member", days? 7}` → `{invite, token, path "/app/#/join/<token>"}`; `DELETE /admin/invites/{id}`. `POST /admin/people/{id}/reset-link` → `{token, path "/app/#/reset/<token>", expires_at}` (48 h).
- `GET /admin/server` → `{version, uptime_s, db_bytes, blob_bytes, pdf_bytes, thumb_bytes, disk_free, people, computers_online, computers, builds_24h, ai AiState, settings {…}}`.
- `PATCH /admin/settings {ai_enabled?, model?, embed_model?, registration? "closed|invite|open", keep_states_days?, trash_days?}`.
- `AiState` = `{enabled, reachable bool|null, url_set bool, model, model_ready, embed_model, embed_ready}`.

## Computers

- `GET /computers?from=&to=&by=` → `{computers:[Computer]}` (yours, then lent ones).
- `POST /computers {name, os?, roots?}` → `{computer, token, install {linux, mac} (one-line commands using the request's address)}`. `token` shown once.
- `PATCH /computers/{id}` any of `name, roots, ignore, enabled, auto_scan_hours, watch, auto_clean, pdf_beside, lent` → `{computer}`.
- `POST /computers/{id}/key` → `{token, install}` (replaces the key). `DELETE /computers/{id}` → `{ok}` (removes what was scanned from it; nothing on the computer).
- `POST /scan {computer_ids?}` → `{requested:[int], offline:[int]}`. `GET /scans?computer_id=&limit=20&from=&to=&by=` → `{scans:[Scan]}`. `GET /scans/{id}`.
- `GET /computers/{id}/folders?path=~` → `{path, parent|null, folders:[{name, path}]}` (folder picker, only your own computers).

## Library

- `GET /projects?q=&kind=&status=&shelf=&computer=&tag=&pdf=&starred=&hidden=&shared=&parts=0|1&sort=updated|title|deadline|size|created&limit=60&cursor=&from=&to=&by=` (`updated`: the newest source change, as shown in `updated_at`) → `{projects:[Project], next_cursor, total, facets {kinds{}, statuses{}, tags{}, pdf{}, shared int, hidden int}}`. Without `kind`, templates are left out (the facet still counts them); drawings with `part_of` are left out unless `parts=1` or `kind=figure`.
- `GET /projects/{id}` → `{project, versions:[Version] (the main one first, then newest to oldest), suggestions:[Suggestion], shelves:[…], shares:[{user_id, name, email, role}] (owner only)}`.
- `PATCH /projects/{id}` any of `title, kind, status, deadline, venue, page_limit, blind, engine, shell_escape, auto_build, note, tags, starred, hidden, shelf_ids` → `{project}`.
- `POST /projects/{id}/main {version_id|null}` pins the main version (null = automatic again).
- `POST /projects/merge {project_ids:[≥2], into}` → `{project}`. `POST /projects/{id}/split {version_ids:[…], title?}` → `{project (the new one)}`. Both undoable and remembered.
- `GET /suggestions?from=&to=` → `{suggestions:[Suggestion]}`; `POST /suggestions/{id}/accept` → `{project}`; `POST /suggestions/{id}/dismiss`.
- `POST /projects/{id}/shares {email, role "viewer|editor"}` / `DELETE /projects/{id}/shares/{user_id}`. An editor is refused (`422`) while a version lies loose in a shared folder (home, Desktop, Documents, Downloads or a scan root); such a version added later answers `403` to the editor.
- `GET /shelves?from=&to=&by=` → `{shelves:[{id, name, color|null, projects int, covers [url] (≤3), created_at, updated_at}]}`; `POST /shelves {name, color?}`; `PATCH /shelves/{id}`; `DELETE /shelves/{id}`; `POST /shelves/{id}/projects {add?:[int], remove?:[int]}`.
- `GET /home` → `{counts {projects, versions, copies, computers_online, computers, missing, stale_pdfs, leftovers, leftover_bytes, suggestions}, recent:[Project ≤8], deadlines:[Project], attention:[{kind "missing|failed|stale|suggestion|leftovers|offline", text, project_id|null, computer_id|null, count}], building:[Build], last_scan|null}`.
- `GET /search?q=&project_id=&kind=tex|bib&limit=40&from=&to=&by=` (projects made or changed then) → `{projects:[Project ≤6], hits:[{project_id, project, version_id, path, line, text, marks [[start,end]]}], total}`. Main versions first; copies never repeat.

### New documents

- `GET /templates` → `{templates:[{id string, name, description, kind, engine, builtin bool, version_id|null, cover_url|null}]}` (built in, plus your own projects of kind `template`).
- `POST /projects {title, computer_id, folder? (default "<first root>/Texloft/<slug>"; guest space on a lent computer), template_id}` → `{project}`.
- `POST /projects/import` multipart: `file` (.zip or .tex, ≤ 200 MB), `computer_id`, `title?`, `folder?` → `{project}`. Safe unzip: no absolute paths, `..` or links.

## Versions and files

- `GET /versions/{id}` → `{version: VersionDetail}`. `PATCH /versions/{id} {label?, relation?}`.
- `GET /versions/{id}/files?state=` → `{files:[File], icons:[Icon], totals {used, missing, unresolved, unused, bytes}}`.
- `GET /versions/{id}/file?path=` → text: `{path, text, sha, size, modified_at, live bool (true = read from the computer just now, false = the stored copy), encoding, read_only bool}`.
- `GET /versions/{id}/raw?path=&download=0|1` → the bytes (figures; streamed from the computer, `423` when off and not stored). `GET /versions/{id}/thumb?path=` → WebP/PNG ≤ 480 px.
- `PUT /versions/{id}/file {path, text, base_sha, create? bool, message?}` → `{path, sha, size, modified_at, state_key}`. Saves by the same person in the same file within 5 minutes of each other (and without a `message`) are one entry in the timeline and the activity log; the text from before the first of them is kept as its own state. `409 {code:"changed", sha, text}` when the file on disk isn't `base_sha` any more.
- `POST /versions/{id}/files/upload` multipart `file`, `path` → `{file: File}` (figures, bibs; ≤ 50 MB). `POST /versions/{id}/files/move {path, to}`; `DELETE /versions/{id}/file?path=` (goes to the press's trash). The root file can't be moved or deleted here.
- `POST /versions/{id}/files/adopt {items:[{path, from "~/…"}]}` → `{files:[File], skipped:[{path, why}]}`: copies files listed in a missing file's `found` into the version's folder under the missing path. Undoable.
- `GET /versions/{id}/pdf` → the PDF (`ETag`, range requests). `GET /versions/{id}/cover` → page 1.
- `GET /versions/{id}/synctex/edit?page=&x=&y=` (PDF points from the top left) → `{path, line, column|null}`; `GET /versions/{id}/synctex/view?path=&line=` → `{page, x, y, w, h}`. `409 {code:"no_synctex"}` until it has been built here.
- `GET /versions/{id}/references` → `{entries:[{key, type, title, authors, year, venue, doi|null, url|null, path, line, cited int, preprint bool, duplicate_of|null}], missing:[{key, used_by:[{path,line}]}], totals {entries, cited, uncited, missing, preprints, duplicates}}`.
- `GET /versions/{id}/checks` → `{ran_at, built bool, items:[{id, level "error|warning|info|ok", title, detail, where:[{path, line}]}], totals {error, warning, info, ok}}`; `POST /versions/{id}/checks {build? bool}` re-runs (building first if asked) → the same.
- `GET /versions/{id}/export?what=sources|arxiv|pdf` → a zip (only the used files; `arxiv` adds the `.bbl`, strips comments and flattens figure folders) or the PDF.
- `POST /versions/{id}/share {days? 30}` → `{id, url_path "/s/<token>", expires_at}`; `GET /projects/{id}/links?from=&to=` → `{links:[{id, version_id, created_at, expires_at, opens}]}`; `DELETE /links/{id}`. Only the owner of the project can make or see links.

## Builds

- `POST /versions/{id}/build {engine?, clean? bool (start from nothing), trigger?}` → `{build}`. `POST /builds/{id}/cancel`. `GET /builds/{id}` → `{build}` with problems. `GET /builds/{id}/log` → `text/plain`. `GET /builds?project_id=&version_id=&limit=30&from=&to=&by=` → `{builds}`.

## Timeline and compare

- `GET /projects/{id}/timeline?limit=100&from=&to=` → `{moments:[Moment]}` newest first (`commit` moments are read from git when the computer is online).
- `GET /projects/{id}/moment?key=&path=` → `{key, files:[{path, size}], path, text}` (path defaults to the root). `POST /projects/{id}/restore {key, path}` → writes that text back as a normal save → `{path, sha, state_key}`.
- `GET /projects/{id}/compare?a=&b=&path=` → `{a Moment, b Moment, files:[{path, status "same|changed|added|removed", added int, removed int}], path, hunks:[{a_line, b_line, rows:[{t "eq|del|add|mod", a?, b?, spans? [{t "eq|del|add", s}]}]}], stats {words_added, words_removed, sections_changed [string]}, note|null}`.
  `mod` rows carry word-level `spans`; long equal stretches are cut to 3 lines of context.
- `POST /projects/{id}/compare/pdf {a, b}` → `{build}` (trigger `compare`, marked-up PDF in `pdf_url`).

## Cleaning

- `GET /leftovers?project_id=&computer_id=&from=&to=` (when the file was written) → `{items:[Leftover] (≤ 2000), totals {files, bytes, by_ext{ext:{files,bytes}}, by_computer:[{id,name,files,bytes,online}]}}` (as of the last scan).
- `POST /leftovers/clean {project_id?|computer_id?|paths? [{computer_id, path}], confirm true}` → `{entries:[TrashEntry], skipped:[{path, why}]}`. The press re-checks every rule before moving anything.
- `GET /trash?from=&to=&by=` → `{entries:[TrashEntry], bytes}`; `POST /trash/{id}/restore` → `{restored int, skipped:[…], names:[path]}` (what's skipped stays in the trash; a `pdf` whose place is taken comes back as `name (date).pdf`, listed in `names`); `DELETE /trash/{id}` (for good).

## AI

- `GET /ai` → AiState (any account). All answer `503 {code:"ai_off"}` when the AI is off or unreachable.
- `POST /ai/explain {build_id, problem}` → `{explanation, patch {path, start_line, end_line, before, after}|null, model}`.
- `POST /ai/rewrite {version_id, path, text, instruction, stream? bool}` → `{text, model}`, or SSE `data:{"t":"…"}` chunks then `data:{"done":true}`.
- `POST /ai/ask {project_id, question, history?:[{role,text}]}` → `{answer, places:[{path, line, text}], model}`.
- `POST /projects/{id}/summarize` → `{project}`.

## Live events

`GET /stream` (session or key, SSE; `: ping` every 20 s; only the account's own events). `data:` objects with `type`:
`scan.started|progress|finished {scan}`, `computer.changed {computer_id, online}`, `library.changed {project_ids|null}`, `project.changed {project_id}`, `version.changed {version_id, project_id, paths}` (a file changed on disk),
`build.queued|started|finished {build}`, `build.log {build_id, text}`, `suggestion.new {count}`, `trash.changed`, `activity {id}`, `people.changed` (admins).

## Settings, activity, storage

- `GET /settings` → `{theme "dark|paper", editor {wrap, vim bool, font_size, spell bool, autosave bool}, build_on_save bool, notify {builds "all|failed|off", scans bool}}`; `PATCH /settings` (merges).
- `GET /activity?project_id=&limit=60&before=&from=&to=` → `{activity:[Activity], next_before|null}`; `POST /activity/{id}/undo` → `{ok, undid}` (`409` if it changed again since; `{force:true}` to insist).
- `GET /changes?from=&to=&kinds=&actor=&limit=50&cursor=` → `{changes:[{id, at, kind, object, title, actor {type "me|agent|app", name, via}, summary, can_undo bool, undone bool}], next_cursor|null}`: everything in your library and what you or its computer did in documents shared with you, newest first, also builds and what a computer found, changed or lost on disk (those lines aren't in `/activity`). `id` works in `POST /activity/{id}/undo`. A sitting in the editor is one change whose time moves on. Kinds: `texloft.` + `project.created|updated|deadline_set|merged|split|shared|unshared|deleted`, `file.created|updated|deleted|restored`, `version.created|updated|deleted|restored`, `build.done|failed`, `shelf.created|updated|deleted|restored`, `suggestion.dismissed|restored`, `link.created|deleted`, `computer.created|updated|deleted`, `leftovers.deleted|restored`, `pdf.replaced|restored`, `trash.restored|purged`.
- `GET /storage` → `{server {sources, states, pdfs, thumbs, total}, computers:[{id, name, projects_bytes, figures_bytes, leftovers_bytes, trash_bytes, build_cache_bytes}], biggest:[{project_id, title, bytes}]}`.

## Press API (press key only)

The press calls out; the server never connects in. Epoch seconds, absolute paths written with `~`. `user` fields are account ids (for guest space).

- `POST /press/hello {press_version, os, hostname_label?, tex {…}, home_free}` → `{computer_id, name, config PressConfig, me user_id}`. Sent at start and after a config change.
  `PressConfig` = `{roots, ignore, enabled, auto_scan_hours, watch, auto_clean, pdf_beside, lent, trash_days, version int}`.
- `GET /press/poll?wait=25&v=<config version>` → `{commands:[{id, type, args}], config|null (when newer)}`. Returns at once when a command is waiting. Only the newest poll of a computer gets commands; after `hello` every command without a result is sent again, and the press runs an id once (it repeats the answer if that got lost). Marks the computer online.
- `POST /press/commands/{id}/result` JSON `{ok, error?, code?, data?}`; or raw bytes with `Content-Type: application/octet-stream` and header `X-Texloft-Data: <base64 JSON data>`.
- `POST /press/scans {trigger}` → `{scan_id, known:[{path, sha}] (root files with their closure hash)}`.
- `POST /press/scans/{id}/batch` (≤ 32 MB, gzip allowed) `{versions:[PressVersion], removed:[path], leftovers:[{path,size,mtime,ext,stem}], leftovers_replace bool, counts}` → `{need_blobs:[sha], need_pdfs:[sha], need_thumbs:[sha]}`.
  `PressVersion` = `{path, dir, root, user|null, mtime, closure_sha, files:[{path (relative to dir), abs "~/…", kind, size, mtime, sha|null, state, used_by:[{path,line,command}], meta{}, found?}], pdf {path, size, mtime, sha, pages}|null, git {repo, branch, head}|null, texroot_by "class|magic"}`.
- `PUT /press/blobs/{sha}` (text sources ≤ 4 MB), `PUT /press/pdfs/{sha}?build=<id>` (≤ 150 MB; with `build`, sent before that build's `finish`, so a finished build always has its PDF), `PUT /press/thumbs/{sha}?kind=figure|cover|icon` → `{ok}`. Content is checked against the hash (`thumbs` use the hash of the original).
- `POST /press/scans/{id}/finish {status, error?, counts}` → `{ok}`. Grouping runs next.
- `POST /press/changed {versions:[PressVersion]}` (watcher) → like batch.
- `POST /press/builds/{id}/log {text}`; `POST /press/builds/{id}/finish {status, seconds, engine, sandboxed, pdf {sha,size,pages}|null, log (≤ 4 MB, last part), last_log? (≤ 2 MB, TeX's own log of the last pass; problems are read from it), inputs [abs paths from .fls], leftovers_removed}`.
- `POST /press/cleaned {entries:[{id, at, kind, reason, files, bytes, paths, expires_at}]}` → `{ok, entries}`: automatic cleaning the press did by itself (after a build, daily), so it shows in the trash and the activity, with undo.

Commands (`type` → `args` → `data`): `scan {}`; `read {abs}` → bytes + `{sha,size,mtime}`; `write {abs, base_sha|null, text|b64, create}` → `{sha,size,mtime}` (atomic, keeps the mode; code `changed` when the hash differs);
`move {abs,to}`; `copy {abs,to}` (never overwrites); `trash_file {abs}` → `{trash_id}`; `folders {abs}`; `make_project {abs_dir, user|null, files:[{path, text|b64}]}`; `unzip` (the same `make_project`, the server unzips);
`build {build_id, abs_root, engine, shell_escape, clean, sandbox_required, pdf_beside, stems, deps:[abs], only [abs]|null}`; `cancel {build_id}`; `synctex_edit {abs_root,page,x,y}`; `synctex_view {abs_root,path,line}`;
`latexdiff {build_id, abs_dir, a:[{path,text}], b:[{path,text}], root, engine, sandbox_required, only [abs]|null}`; `clean {paths|scope, reason}` → `{entries, skipped}`; `trash_list {}`; `trash_restore {id}`; `trash_purge {id}`; `thumb {abs, kind}` → bytes; `icons {package, items:[{command,name,style}]}` → `{svgs:{command: svg}}`;
`git_log {abs_dir, paths, limit}` → `{commits:[{sha, at, author, subject, added, removed}]}`; `git_show {abs_dir, sha, path}` → text; `pdf_check {abs_root}` → `{fonts:[{name,type,embedded}], page_size, pages, info{}}`.
`only` is set when the project has an editor: that build sees the document's own folder and exactly those files outside it, never runs shell escape and ignores `.latexmkrc`.
The press refuses any path that isn't inside a root (or the guest folder of the command's `user`), after resolving links.

## MCP

`/mcp`, streamable HTTP, `mcp<2`, stateless, `Authorization: Bearer txk_…`. `read` keys see the read tools; `full` keys all. Results are JSON text. Writes are logged (`via:"mcp"`, who = key name) and undoable.

Read: `overview()`, `changes(from?, to?, kinds?, actor?, limit?, cursor?)`, `list_projects(q?, kind?, status?, shelf?, from?, to?, by?)`, `get_project(project)` (id or title; versions, files summary, last build), `read_file(project, path?, version?)`, `outline(project, version?)`, `search(q, project?, from?, to?, by?)`, `list_assets(project, state?)`, `references(project)`, `timeline(project, from?, to?)`, `compare_versions(project, a, b)`, `get_build(build_id)`, `checks(project)`, `leftovers(project?, from?, to?)`, `list_computers(from?, to?, by?)`.
Write: `edit_file(project, path, old_text, new_text, version?)` (old_text must match once), `write_file(project, path, text, base_sha?, version?)`, `build(project, version?, wait_s? 90)` → problems, `new_project(title, template?, computer?)`, `update_project(project, …)`, `merge_projects(projects, into)`, `split_versions(project, versions, title?)`, `set_main_version(project, version)`, `clean_leftovers(project?|computer?)`, `restore(project, key, path)`, `scan(computer?)`, `undo(activity_id)`.
