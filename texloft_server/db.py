"""SQLite storage: one file in TEXLOFT_DATA, WAL mode, a connection per thread, a schema version row with migrations.

Timestamps are REAL Unix seconds inside; the API shows ISO-8601 UTC. JSON columns hold lists and dicts.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

from .notify import init_outbox

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_version(version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL DEFAULT '',
  password TEXT,
  role TEXT NOT NULL DEFAULT 'member',            -- owner | admin | member
  disabled INTEGER NOT NULL DEFAULT 0,
  quota_mb INTEGER NOT NULL DEFAULT 0,
  epoch INTEGER NOT NULL DEFAULT 0,               -- bumped on password change / sign out everywhere: kills signed links
  settings TEXT NOT NULL DEFAULT '{}',
  created_at REAL NOT NULL,
  last_seen_at REAL
);

CREATE TABLE IF NOT EXISTS computers(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  os TEXT NOT NULL DEFAULT 'linux',
  roots TEXT NOT NULL DEFAULT '["~"]',
  ignore TEXT NOT NULL DEFAULT '[]',
  enabled INTEGER NOT NULL DEFAULT 1,
  auto_scan_hours REAL NOT NULL DEFAULT 6,
  watch INTEGER NOT NULL DEFAULT 1,
  auto_clean TEXT NOT NULL DEFAULT 'off',
  pdf_beside INTEGER NOT NULL DEFAULT 1,
  lent INTEGER NOT NULL DEFAULT 0,
  press_version TEXT,
  tex TEXT,
  home_free INTEGER,
  last_seen REAL,
  config_version INTEGER NOT NULL DEFAULT 1,
  last_clean REAL,
  created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS tokens(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,                             -- session | key
  name TEXT NOT NULL DEFAULT '',
  prefix TEXT NOT NULL,
  hash TEXT UNIQUE NOT NULL,
  scope TEXT NOT NULL DEFAULT 'full',             -- full | read | press
  computer_id INTEGER REFERENCES computers(id) ON DELETE CASCADE,
  created_at REAL NOT NULL, last_used_at REAL, expires_at REAL
);

CREATE TABLE IF NOT EXISTS links(                 -- invite and reset links
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,
  hash TEXT UNIQUE NOT NULL,
  email TEXT,
  role TEXT NOT NULL DEFAULT 'member',
  user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
  created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
  created_at REAL NOT NULL, expires_at REAL NOT NULL, used_at REAL
);

CREATE TABLE IF NOT EXISTS scans(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  computer_id INTEGER NOT NULL REFERENCES computers(id) ON DELETE CASCADE,
  trigger TEXT NOT NULL DEFAULT 'schedule',
  status TEXT NOT NULL DEFAULT 'running',
  started_at REAL NOT NULL, finished_at REAL,
  counts TEXT NOT NULL DEFAULT '{}',
  error TEXT,
  removed TEXT NOT NULL DEFAULT '[]'              -- paths gone from disk, applied when the scan finishes well
);
CREATE INDEX IF NOT EXISTS scans_computer ON scans(computer_id, id);

CREATE TABLE IF NOT EXISTS projects(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  title TEXT NOT NULL DEFAULT '',
  title_by TEXT NOT NULL DEFAULT 'rule',
  kind TEXT NOT NULL DEFAULT 'other',
  kind_by TEXT NOT NULL DEFAULT 'rule',
  summary TEXT,
  summary_key TEXT,
  status TEXT NOT NULL DEFAULT 'none',
  deadline TEXT, venue TEXT, page_limit INTEGER,
  blind INTEGER NOT NULL DEFAULT 0,
  engine TEXT NOT NULL DEFAULT 'auto',
  shell_escape INTEGER NOT NULL DEFAULT 0,
  auto_build INTEGER NOT NULL DEFAULT 0,
  note TEXT NOT NULL DEFAULT '',
  tags TEXT NOT NULL DEFAULT '[]',
  starred INTEGER NOT NULL DEFAULT 0,
  hidden INTEGER NOT NULL DEFAULT 0,
  main_version_id INTEGER,
  main_pinned INTEGER NOT NULL DEFAULT 0,
  part_of INTEGER,                                -- the project that includes this drawing
  outside TEXT,                                   -- files outside the folder builds may read while editors have access
  created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS projects_user ON projects(user_id);

CREATE TABLE IF NOT EXISTS versions(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  computer_id INTEGER NOT NULL REFERENCES computers(id) ON DELETE CASCADE,
  project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
  path TEXT NOT NULL, dir TEXT NOT NULL, root TEXT NOT NULL,
  closure_sha TEXT NOT NULL DEFAULT '',
  mtime REAL NOT NULL DEFAULT 0,                  -- newest of all its files (is the PDF stale?)
  edited REAL,                                    -- newest of its own files (when was this version written?)
  files TEXT NOT NULL DEFAULT '[]',
  pdf TEXT,                                       -- the PDF beside it on disk, as the press saw it
  git TEXT,
  texroot_by TEXT NOT NULL DEFAULT 'class',
  info TEXT, info_key TEXT,
  label TEXT NOT NULL DEFAULT '', label_by TEXT NOT NULL DEFAULT 'rule',
  relation TEXT NOT NULL DEFAULT 'main',
  ordinal INTEGER NOT NULL DEFAULT 1,
  copy_of INTEGER,
  removed INTEGER NOT NULL DEFAULT 0,
  change_note TEXT, change_key TEXT,
  pdf_sha TEXT, pdf_at REAL, pdf_pages INTEGER,
  synctex INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL, updated_at REAL NOT NULL,
  UNIQUE(computer_id, path)
);
CREATE INDEX IF NOT EXISTS versions_project ON versions(project_id);
CREATE INDEX IF NOT EXISTS versions_user ON versions(user_id);

CREATE TABLE IF NOT EXISTS states(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  project_id INTEGER, version_id INTEGER NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  at REAL NOT NULL,
  kind TEXT NOT NULL,                             -- save | build | restore | disk (as found, before an edit)
  by TEXT, message TEXT,
  files TEXT NOT NULL DEFAULT '[]',
  words INTEGER, added INTEGER, removed INTEGER
);
CREATE INDEX IF NOT EXISTS states_version ON states(version_id, id);

CREATE TABLE IF NOT EXISTS builds(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  version_id INTEGER NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  project_id INTEGER,
  computer_id INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued',
  trigger TEXT NOT NULL DEFAULT 'button',
  engine TEXT NOT NULL DEFAULT 'pdflatex',
  clean INTEGER NOT NULL DEFAULT 0,
  requested_by TEXT NOT NULL DEFAULT '',
  queued_at REAL NOT NULL, started_at REAL, finished_at REAL, seconds REAL,
  pages INTEGER, pdf_sha TEXT, sandboxed INTEGER NOT NULL DEFAULT 0,
  errors INTEGER NOT NULL DEFAULT 0, warnings INTEGER NOT NULL DEFAULT 0, badboxes INTEGER NOT NULL DEFAULT 0,
  leftovers_removed INTEGER NOT NULL DEFAULT 0,
  problems TEXT NOT NULL DEFAULT '[]',
  compare TEXT,                                   -- {a, b} for marked-up PDFs
  log TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS builds_version ON builds(version_id, id);
CREATE INDEX IF NOT EXISTS builds_user ON builds(user_id, id);

CREATE TABLE IF NOT EXISTS shelves(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name TEXT NOT NULL, color TEXT, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS shelf_projects(
  shelf_id INTEGER NOT NULL REFERENCES shelves(id) ON DELETE CASCADE,
  project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  PRIMARY KEY(shelf_id, project_id)
);

CREATE TABLE IF NOT EXISTS shares(
  project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  role TEXT NOT NULL, created_at REAL NOT NULL,
  PRIMARY KEY(project_id, user_id)
);

CREATE TABLE IF NOT EXISTS share_links(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  version_id INTEGER NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  hash TEXT UNIQUE NOT NULL,
  created_at REAL NOT NULL, expires_at REAL NOT NULL, opens INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS rules(                 -- the person's grouping decisions, keyed by computer and path
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,                             -- together | apart | main | title | label | relation
  a TEXT NOT NULL, b TEXT,
  value TEXT,
  created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS rules_user ON rules(user_id, kind);

CREATE TABLE IF NOT EXISTS suggestions(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind TEXT NOT NULL DEFAULT 'merge',
  a INTEGER NOT NULL, b INTEGER NOT NULL,         -- version ids
  score REAL NOT NULL DEFAULT 0, reason TEXT NOT NULL DEFAULT '', by TEXT NOT NULL DEFAULT 'rule',
  created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS leftovers(
  computer_id INTEGER NOT NULL REFERENCES computers(id) ON DELETE CASCADE,
  path TEXT NOT NULL, size INTEGER NOT NULL DEFAULT 0, mtime REAL, ext TEXT, stem TEXT,
  PRIMARY KEY(computer_id, path)
);

CREATE TABLE IF NOT EXISTS trash(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  computer_id INTEGER NOT NULL REFERENCES computers(id) ON DELETE CASCADE,
  press_id TEXT NOT NULL,
  at REAL NOT NULL, files INTEGER NOT NULL DEFAULT 0, bytes INTEGER NOT NULL DEFAULT 0,
  reason TEXT NOT NULL DEFAULT 'button', paths TEXT NOT NULL DEFAULT '[]',
  items TEXT NOT NULL DEFAULT '[]',               -- the leftover rows it took, to put back on restore
  expires_at REAL NOT NULL, project_id INTEGER, kind TEXT NOT NULL DEFAULT 'leftovers',
  gone INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS activity(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,   -- whose library it touched
  actor_id INTEGER,
  at REAL NOT NULL, who TEXT NOT NULL, via TEXT NOT NULL,
  action TEXT NOT NULL, target TEXT NOT NULL DEFAULT '',
  project_id INTEGER, detail TEXT NOT NULL DEFAULT '{}',
  undo TEXT, undone_at REAL
);
CREATE INDEX IF NOT EXISTS activity_user ON activity(user_id, id);

CREATE TABLE IF NOT EXISTS blobs(sha TEXT PRIMARY KEY, kind TEXT NOT NULL, size INTEGER NOT NULL, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS refs(sha TEXT NOT NULL, owner TEXT NOT NULL, PRIMARY KEY(sha, owner));
CREATE INDEX IF NOT EXISTS refs_owner ON refs(owner);
CREATE TABLE IF NOT EXISTS thumbs(sha TEXT NOT NULL, kind TEXT NOT NULL, size INTEGER NOT NULL, mime TEXT NOT NULL,
  created_at REAL NOT NULL, PRIMARY KEY(sha, kind));

CREATE TABLE IF NOT EXISTS ai_cache(key TEXT PRIMARY KEY, value TEXT NOT NULL, at REAL NOT NULL);

CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(text, uid UNINDEXED, vid UNINDEXED, path UNINDEXED, kind UNINDEXED,
  tokenize='unicode61 remove_diacritics 2');
"""

# Columns that came after 0.2.0: (table, column, type). They may be null, so an older version can still open the file.
ADDED = [("shelves", "updated_at", "REAL"), ("computers", "updated_at", "REAL"),
         ("builds", "actor_id", "INTEGER"), ("builds", "actor_via", "TEXT"),      # who asked for it; `requested_by` is a name
         ("activity", "object", "TEXT"), ("activity", "title", "TEXT"),
         ("activity", "quiet", "INTEGER")]          # 1: only `changes` shows the line, GET /activity stays as it was

# version -> statements that bring a database at that version one step up
MIGRATIONS: dict[int, list[str]] = {}


class LoftError(Exception):
    status = 400

    def __init__(self, detail: str, code: str | None = None, **extra: Any):
        super().__init__(detail)
        self.detail, self.code, self.extra = detail, code, extra

    def body(self) -> dict[str, Any]:
        out: dict[str, Any] = {"detail": self.detail}
        if self.code:
            out["code"] = self.code
        out.update(self.extra)
        return out


class Invalid(LoftError):
    status = 422


class Unauthorized(LoftError):
    status = 401


class Forbidden(LoftError):
    status = 403


class NotFound(LoftError):
    status = 404


class Conflict(LoftError):
    status = 409


class Locked(LoftError):
    status = 423


class TooMany(LoftError):
    status = 429


class Unavailable(LoftError):
    status = 503


class GatewayTimeout(LoftError):
    status = 504


@dataclass(frozen=True)
class Actor:
    """Who made a change: a person's or key's name, how (web, app, api, mcp, cli, press) and their account."""

    who: str
    via: str
    user_id: int | None = None
    kind: str | None = None                         # me | agent | app, where `via` alone doesn't say


SYSTEM = Actor("Texloft", "press")


def iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def jload(v: Any, default: Any = None) -> Any:
    if v is None or v == "":
        return default
    try:
        return json.loads(v)
    except (TypeError, ValueError):
        return default


def jdump(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))


class DB:
    def __init__(self, path: Path | str):
        self.path = str(path)
        self._local = threading.local()
        c = sqlite3.connect(self.path, timeout=30)
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        init_outbox(c)
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT version FROM schema_version").fetchone()
        if row is None:
            c.execute("INSERT INTO schema_version(version) VALUES(?)", (SCHEMA_VERSION,))
        else:
            v = row[0]
            while v < SCHEMA_VERSION:
                for sql in MIGRATIONS[v]:
                    c.execute(sql)
                v += 1
            c.execute("UPDATE schema_version SET version=?", (v,))
        for table, column, kind in ADDED:
            if column not in {r[1] for r in c.execute(f"PRAGMA table_info({table})")}:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
        c.commit()
        c.close()

    def conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "c", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=30, isolation_level=None, check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA synchronous=NORMAL")
            c.execute("PRAGMA busy_timeout=30000")
            self._local.c, self._local.after = c, []
        return c

    def after(self, fn: Callable[[], Any]) -> None:
        """Run `fn` once the open transaction is saved (never, if it fails); at once when there is none."""
        if self.conn().in_transaction:
            self._local.after.append(fn)
        else:
            fn()

    def q(self, sql: str, args: tuple | list | dict = ()) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn().execute(sql, args).fetchall()]

    def one(self, sql: str, args: tuple | list | dict = ()) -> dict[str, Any] | None:
        r = self.conn().execute(sql, args).fetchone()
        return dict(r) if r else None

    def val(self, sql: str, args: tuple | list | dict = (), default: Any = None) -> Any:
        r = self.conn().execute(sql, args).fetchone()
        return r[0] if r and r[0] is not None else default

    def col(self, sql: str, args: tuple | list | dict = ()) -> list[Any]:
        return [r[0] for r in self.conn().execute(sql, args).fetchall()]

    def x(self, sql: str, args: tuple | list | dict = ()) -> sqlite3.Cursor:
        return self.conn().execute(sql, args)

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        c = self.conn()
        if c.in_transaction:
            yield c
            return
        c.execute("BEGIN IMMEDIATE")
        try:
            yield c
            c.execute("COMMIT")
        except BaseException:
            self._local.after = []
            c.execute("ROLLBACK")
            raise
        done, self._local.after = self._local.after, []
        for fn in done:
            fn()

    def meta(self, key: str, default: Any = None) -> Any:
        return jload(self.val("SELECT value FROM meta WHERE key=?", (key,)), default)

    def set_meta(self, key: str, value: Any) -> None:
        self.x("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (key, jdump(value)))


def marks(n: int) -> str:
    """`?,?,?` for an IN clause of n values (at least one, so `IN ()` never happens)."""
    return ",".join("?" * max(1, n))
