"""Everything the server holds, wired together once: database, blobs, accounts, live events, the presses' hub,
the library services and the AI. Routes, MCP tools, the CLI and the demo all use one Core."""

from __future__ import annotations

import asyncio
import hashlib
import time
from contextlib import suppress
from typing import Any

from .ai import AI
from .auth import Auth
from .blobs import Blobs
from .bus import Bus
from .changes import Changes
from .config import Settings
from .covers import Covers
from .db import DB, Actor, Conflict, Forbidden, GatewayTimeout, Invalid, Locked, LoftError, NotFound, jdump, jload
from .hub import Hub, Offline, PressError, Result, Timeout
from .notify import Notifier
from .store.activity import Activity
from .store.builds import Builds
from .store.cleaning import Cleaning
from .store.edits import Edits
from .store.exports import Exports
from .store.history import History
from .store.ingest import Ingest
from .store.library import Library
from .store.projects import Projects
from .store.regroup import Updater
from .store.search import Search

DEFAULTS = {"keep_states_days": 0, "trash_days": 30}
SWEEP_S = 3600


def press_error(e: PressError) -> LoftError:
    code = e.code or "error"
    if code == "changed":
        return Conflict(e.message, code="changed", **e.data)
    if code in ("not_found", "missing", "enoent"):
        return NotFound(e.message, code=code)
    if code in ("outside", "refused", "forbidden", "denied"):
        return Forbidden(e.message, code=code)
    if code in ("exists", "busy"):
        return Conflict(e.message, code=code)
    if code in ("invalid", "too_big"):
        return Invalid(e.message, code=code)
    return Conflict(e.message, code=code)


class Core:
    def __init__(self, settings: Settings):
        self.settings = settings
        settings.data.mkdir(parents=True, exist_ok=True)
        self.db = DB(settings.data / "texloft.sqlite")
        self.blobs = Blobs(self.db, settings.data)
        self.auth = Auth(self.db, settings.registration, settings.session_days)
        self.bus = Bus(self.db.after)
        self.changes = Changes(self.db, settings.tz)
        self.notifier = Notifier("texloft", self.db.path, settings.notify_url, settings.notify_key, settings.tz)
        self.hub = Hub(on_seen=self._seen)
        self.loop: asyncio.AbstractEventLoop | None = None
        self.started = time.time()
        self.activity = Activity(self)
        self.ingest = Ingest(self)
        self.updater = Updater(self)
        self.builds = Builds(self)
        self.edits = Edits(self)
        self.history = History(self)
        self.cleaning = Cleaning(self)
        self.exports = Exports(self)
        self.projects = Projects(self)
        self.search = Search(self)
        self.covers = Covers(self)
        self.ai = AI(self)
        self._online: dict[int, bool] = {}
        self._used: dict[int, tuple[float, int]] = {}

    def lib(self, uid: int) -> Library:
        return Library(self, uid)

    def setting(self, name: str) -> Any:
        o = self.db.meta("settings", {}) or {}
        return o.get(name, DEFAULTS.get(name))

    @staticmethod
    def icon_key(ic: dict[str, Any]) -> str:
        return hashlib.sha256(f"{ic.get('package') or ''}:{ic.get('command') or ''}".encode()).hexdigest()

    # ------------------------------------------------------------------ the presses

    async def press(self, cid: int, type_: str, args: dict[str, Any], timeout: float = 20, fallback: bool = False) -> Result:
        """A press command with its failures as API errors (423 offline, 504 timeout, 409/404/403 from the press).
        With fallback=True, Offline and Timeout pass through so the caller can use the stored copy."""
        try:
            return await self.hub.call(cid, type_, args, timeout)
        except Offline:
            if fallback:
                raise
            raise Locked("The computer is off, so this can't be done now.", code="offline") from None
        except Timeout:
            if fallback:
                raise
            raise GatewayTimeout("The computer didn't answer in time.", code="timeout") from None
        except PressError as e:
            raise press_error(e) from None

    def check_lent(self, v: dict[str, Any]) -> None:
        """Writing and building on someone else's computer needs that computer to still be lent."""
        c = self.db.one("SELECT user_id, lent, name FROM computers WHERE id=?", (v["computer_id"],))
        if c and c["user_id"] != v["user_id"] and not c["lent"]:
            raise Locked(f"{c['name']} isn't lent to you any more, so this document is read-only now.", code="not_lent")

    def over_quota(self, uid: int) -> bool:
        mb = self.db.val("SELECT quota_mb FROM users WHERE id=?", (uid,), default=0)
        if not mb:
            return False
        got = self._used.get(uid)
        if not got or time.time() - got[0] > 60:
            n = self.db.val("SELECT SUM(size) FROM blobs WHERE sha IN (SELECT r.sha FROM refs r WHERE r.owner IN "
                            "(SELECT 'v:' || id FROM versions WHERE user_id=? UNION SELECT 's:' || id FROM states WHERE user_id=? "
                            "UNION SELECT 'b:' || id FROM builds WHERE user_id=?))", (uid, uid, uid), default=0)
            got = self._used[uid] = (time.time(), n)
        return got[1] > mb * 1_000_000

    def _seen(self, cid: int, t: float) -> None:
        self.db.x("UPDATE computers SET last_seen=? WHERE id=?", (t, cid))
        self._flip(cid)

    def _flip(self, cid: int) -> None:
        now = self.hub.online(cid)
        if self._online.get(cid) == now:
            return
        self._online[cid] = now
        owner = self.db.val("SELECT user_id FROM computers WHERE id=?", (cid,))
        if owner is None:
            return
        to = {owner} | set(self.db.col("SELECT DISTINCT s.user_id FROM shares s JOIN versions v ON v.project_id=s.project_id "
                                       "WHERE v.computer_id=?", (cid,)))
        self.bus.publish(to, {"type": "computer.changed", "computer_id": cid, "online": now})

    def request_scan(self, lib: Library, ids: list[Any] | None, trigger: str = "button") -> dict[str, Any]:
        comps = [lib.computer(i) for i in ids] if ids else [c for c in lib.computers() if c["user_id"] == lib.uid]
        requested, offline = [], []
        for c in comps:
            try:
                self.hub.send(c["id"], "scan", {"trigger": trigger})
                requested.append(c["id"])
            except Offline:
                offline.append(c["id"])
        return {"requested": requested, "offline": offline}

    def bump_config(self, cid: int) -> None:
        self.db.x("UPDATE computers SET config_version=config_version+1 WHERE id=?", (cid,))

    # ------------------------------------------------------------------ computers

    def add_computer(self, lib: Library, actor: Actor, name: str, os_: str | None, roots: list[str] | None) -> tuple[dict, str]:
        name = (name or "").strip()[:80]
        if not name:
            raise Invalid("Give the computer a name.")
        roots = clean_roots(roots or ["~"])
        now = time.time()
        with self.db.tx():
            cid = self.db.x("INSERT INTO computers(user_id, name, os, roots, created_at, updated_at) VALUES(?,?,?,?,?,?)",
                            (lib.uid, name, os_ if os_ in ("linux", "mac", "other") else "linux", jdump(roots), now, now)).lastrowid
            raw, _ = self.auth.issue(lib.uid, "key", f"{name} press", "press", computer_id=cid)
            self.activity.log(lib.uid, actor, "computer.add", name, object=f"computer:{cid}")
        return self.db.one("SELECT * FROM computers WHERE id=?", (cid,)) or {}, raw

    def new_press_key(self, lib: Library, cid: Any, actor: Actor) -> str:
        c = lib.computer(cid)
        with self.db.tx():
            self.db.x("DELETE FROM tokens WHERE computer_id=? AND scope='press'", (c["id"],))
            raw, _ = self.auth.issue(lib.uid, "key", f"{c['name']} press", "press", computer_id=c["id"])
            self.db.x("UPDATE computers SET updated_at=? WHERE id=?", (time.time(), c["id"]))
            self.activity.log(lib.uid, actor, "computer.key", c["name"], object=f"computer:{c['id']}")
        self.hub.forget(c["id"])
        return raw

    def edit_computer(self, lib: Library, c: dict[str, Any], sets: dict[str, Any], actor: Actor) -> None:
        with self.db.tx():
            self.db.x(f"UPDATE computers SET {', '.join(f'{k}=?' for k in sets)}, updated_at=? WHERE id=?",
                      [*sets.values(), time.time(), c["id"]])
            changed = [k for k in sets if sets[k] != c[k]]
            if changed:
                self.activity.log(lib.uid, actor, "computer.update", sets.get("name") or c["name"], None, {"fields": changed},
                                  object=f"computer:{c['id']}", quiet=True)
            self.bump_config(c["id"])

    def delete_computer(self, lib: Library, cid: Any, actor: Actor) -> None:
        c = lib.computer(cid)
        uids = self.ingest.users_on(c["id"])
        vids = self.db.col("SELECT id FROM versions WHERE computer_id=?", (c["id"],))
        with self.db.tx():
            for vid in vids:
                self.db.x("DELETE FROM fts WHERE vid=?", (vid,))
            self.db.x("DELETE FROM computers WHERE id=?", (c["id"],))
            empty = "user_id=? AND id NOT IN (SELECT project_id FROM versions WHERE project_id IS NOT NULL)"
            for p in self.db.q(f"SELECT id, title FROM projects WHERE part_of IS NULL AND {empty}", (lib.uid,)):
                self.activity.log(lib.uid, actor, "project.gone", p["title"], p["id"], {"computer": c["name"]}, quiet=True)
            self.db.x(f"DELETE FROM projects WHERE {empty}", (lib.uid,))
            self.activity.log(lib.uid, actor, "computer.delete", c["name"], None, {"versions": len(vids)},
                              object=f"computer:{c['id']}")
        for vid in vids:
            self.blobs.drop_refs(f"v:{vid}")
        self.hub.forget(c["id"])
        for uid in uids:
            self.bus.publish([uid], {"type": "library.changed", "project_ids": None})

    # ------------------------------------------------------------------ background

    async def background(self) -> None:
        last_sweep = 0.0
        while True:
            await asyncio.sleep(10)
            with suppress(Exception):
                for cid in list(self.hub.seen):
                    self._flip(cid)
            if time.time() - last_sweep > SWEEP_S:
                last_sweep = time.time()
                with suppress(Exception):
                    await asyncio.to_thread(self.sweep)

    def sweep(self) -> dict[str, Any]:
        """Hourly: old saved states, expired trash, links and sessions, builds a dead press left, unused blobs."""
        days = int(self.setting("keep_states_days") or 0)
        if days > 0:
            for s in self.db.q("SELECT id FROM states WHERE at<?", (time.time() - days * 86400,)):
                self.db.x("DELETE FROM states WHERE id=?", (s["id"],))
                self.blobs.drop_refs(f"s:{s['id']}")
        self.cleaning.sweep()
        self.activity.sweep()
        self.builds.sweep()
        self.db.x("DELETE FROM share_links WHERE expires_at<?", (time.time() - 30 * 86400,))
        self.db.x("DELETE FROM tokens WHERE expires_at IS NOT NULL AND expires_at<?", (time.time(),))
        self.db.x("DELETE FROM links WHERE expires_at<?", (time.time() - 30 * 86400,))
        live_owners = {f"v:{v}" for v in self.db.col("SELECT id FROM versions")} | \
                      {f"s:{s}" for s in self.db.col("SELECT id FROM states")} | {f"b:{b}" for b in self.db.col("SELECT id FROM builds")}
        for owner in self.db.col("SELECT DISTINCT owner FROM refs"):
            if owner not in live_owners:
                self.db.x("DELETE FROM refs WHERE owner=?", (owner,))
        return self.blobs.sweep()

    def settings_of(self, uid: int) -> dict[str, Any]:
        base = {"theme": "dark", "editor": {"wrap": True, "vim": False, "font_size": 14, "spell": False, "autosave": True},
                "build_on_save": False, "notify": {"builds": "failed", "scans": False}}
        got = jload(self.db.val("SELECT settings FROM users WHERE id=?", (uid,)), {}) or {}
        out = dict(base)
        for k, v in got.items():
            if isinstance(v, dict) and isinstance(out.get(k), dict):
                out[k] = {**out[k], **v}
            else:
                out[k] = v
        return out


def clean_roots(roots: list[Any]) -> list[str]:
    out = []
    for r in roots:
        r = str(r or "").strip().rstrip("/") or "~"
        if not r.startswith(("~", "/")) or "\x00" in r or "/../" in f"{r}/":
            raise Invalid("Folders start with ~ or /, like ~/Papers.")
        out.append(r)
    if not out:
        raise Invalid("Give at least one folder.")
    return sorted(set(out), key=out.index)
