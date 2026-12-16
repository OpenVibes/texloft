"""Content-addressed files: sources, PDFs and thumbnails under TEXLOFT_DATA/blobs, named by SHA-256.

Who uses a blob is a row in `refs` (owner like "v:12" for a version, "s:98" for a saved state, "b:5" for a build).
The hourly sweep removes blobs and thumbnails nobody refers to any more (after an hour's grace, so an upload that
arrives before its batch isn't lost).
"""

from __future__ import annotations

import hashlib
import os
import tempfile
import time
from pathlib import Path
from typing import Iterable

from .db import DB, marks

GRACE_S = 3600


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Blobs:
    def __init__(self, db: DB, root: Path):
        self.db, self.root = db, root
        (root / "blobs").mkdir(parents=True, exist_ok=True)
        (root / "thumbs").mkdir(parents=True, exist_ok=True)

    def path(self, sha: str) -> Path:
        return self.root / "blobs" / sha[:2] / sha

    def thumb_path(self, sha: str, kind: str) -> Path:
        return self.root / "thumbs" / sha[:2] / f"{sha}.{kind}"

    @staticmethod
    def _write(target: Path, data: bytes) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".up-")
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, target)

    # ------------------------------------------------------------------ blobs

    def has(self, sha: str | None) -> bool:
        return bool(sha) and self.db.val("SELECT 1 FROM blobs WHERE sha=?", (sha,)) is not None

    def missing(self, shas: Iterable[str]) -> list[str]:
        want = sorted({s for s in shas if s})
        have: set[str] = set()
        for i in range(0, len(want), 500):
            part = want[i:i + 500]
            have.update(self.db.col(f"SELECT sha FROM blobs WHERE sha IN ({marks(len(part))})", part))
        return [s for s in want if s not in have]

    def put(self, data: bytes, kind: str = "source", sha: str | None = None) -> str:
        got = sha256(data)
        if sha and got != sha:
            raise ValueError("content doesn't match its hash")
        if not self.has(got):
            self._write(self.path(got), data)
            self.db.x("INSERT OR IGNORE INTO blobs(sha, kind, size, created_at) VALUES(?,?,?,?)",
                      (got, kind, len(data), time.time()))
        return got

    def get(self, sha: str | None) -> bytes | None:
        if not sha:
            return None
        p = self.path(sha)
        try:
            return p.read_bytes()
        except OSError:
            return None

    def text(self, sha: str | None) -> str | None:
        data = self.get(sha)
        return None if data is None else decode(data)[0]

    # ------------------------------------------------------------------ references

    def set_refs(self, owner: str, shas: Iterable[str | None]) -> None:
        with self.db.tx():
            self.db.x("DELETE FROM refs WHERE owner=?", (owner,))
            for s in {s for s in shas if s}:
                self.db.x("INSERT OR IGNORE INTO refs(sha, owner) VALUES(?,?)", (s, owner))

    def drop_refs(self, owner_like: str) -> None:
        self.db.x("DELETE FROM refs WHERE owner LIKE ?", (owner_like,))

    # ------------------------------------------------------------------ thumbnails

    def put_thumb(self, sha: str, kind: str, data: bytes, mime: str) -> None:
        self._write(self.thumb_path(sha, kind), data)
        self.db.x("INSERT INTO thumbs(sha, kind, size, mime, created_at) VALUES(?,?,?,?,?) "
                  "ON CONFLICT(sha, kind) DO UPDATE SET size=excluded.size, mime=excluded.mime",
                  (sha, kind, len(data), mime, time.time()))

    def thumb(self, sha: str | None, kind: str) -> tuple[bytes, str] | None:
        if not sha:
            return None
        row = self.db.one("SELECT mime FROM thumbs WHERE sha=? AND kind=?", (sha, kind))
        if not row:
            return None
        try:
            return self.thumb_path(sha, kind).read_bytes(), row["mime"]
        except OSError:
            return None

    def has_thumbs(self, shas: Iterable[str], kind: str | None = None) -> set[str]:
        want = sorted({s for s in shas if s})
        got: set[str] = set()
        for i in range(0, len(want), 500):
            part = want[i:i + 500]
            extra = " AND kind=?" if kind else ""
            got.update(self.db.col(f"SELECT sha FROM thumbs WHERE sha IN ({marks(len(part))}){extra}",
                                   part + ([kind] if kind else [])))
        return got

    # ------------------------------------------------------------------ sweep

    def sweep(self) -> dict[str, int]:
        cutoff = time.time() - GRACE_S
        gone = self.db.q("SELECT sha FROM blobs WHERE created_at<? AND sha NOT IN (SELECT sha FROM refs)", (cutoff,))
        for r in gone:
            self.path(r["sha"]).unlink(missing_ok=True)
            self.db.x("DELETE FROM blobs WHERE sha=?", (r["sha"],))
        thumbs = self.db.q("SELECT sha, kind FROM thumbs WHERE created_at<? AND kind!='icon' "
                           "AND sha NOT IN (SELECT sha FROM refs)", (cutoff,))
        for r in thumbs:
            self.thumb_path(r["sha"], r["kind"]).unlink(missing_ok=True)
            self.db.x("DELETE FROM thumbs WHERE sha=? AND kind=?", (r["sha"], r["kind"]))
        return {"blobs": len(gone), "thumbs": len(thumbs)}

    def bytes_by_kind(self) -> dict[str, int]:
        out = {r["kind"]: r["n"] for r in self.db.q("SELECT kind, SUM(size) AS n FROM blobs GROUP BY kind")}
        out["thumb"] = self.db.val("SELECT SUM(size) FROM thumbs", default=0)
        return out


def decode(data: bytes) -> tuple[str, str]:
    """Text and its encoding: UTF-8 (with or without BOM), else Latin-1 so nothing is lost."""
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", "replace"), "utf-8-sig"
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("latin-1"), "latin-1"


def encode(text: str, encoding: str) -> bytes:
    if encoding == "utf-8-sig":
        return b"\xef\xbb\xbf" + text.encode("utf-8")
    return text.encode(encoding if encoding in ("utf-8", "latin-1") else "utf-8", "replace")
