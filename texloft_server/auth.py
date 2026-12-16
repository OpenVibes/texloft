"""Accounts, passwords, sessions, API keys, invite and reset links, sign-in throttling and signed URLs.

The first account is the owner. Later accounts join with an invite (or freely when TEXLOFT_REGISTRATION=open).
Sessions (`txs_…`) last 30 days and slide; keys (`txk_…`) are full, read or press (bound to one computer).
Passwords use scrypt; tokens and links are stored as SHA-256 hashes only.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from typing import Any

from .db import DB, Conflict, Forbidden, Invalid, NotFound, TooMany, Unauthorized, iso

SESSION_PREFIX = "txs_"
KEY_PREFIX = "txk_"
MIN_PASSWORD = 10
ROLES = ("owner", "admin", "member")
SIGN_WINDOW = 86400


def _h(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**15, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=32)
    return f"scrypt$32768$8$1${salt.hex()}${dk.hex()}"


def verify_password(stored: str | None, password: str) -> bool:
    try:
        algo, n, r, p, salt, dk = (stored or "").split("$")
        if algo != "scrypt":
            return False
        got = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p),
                             maxmem=64 * 1024 * 1024, dklen=len(bytes.fromhex(dk)))
        return hmac.compare_digest(got, bytes.fromhex(dk))
    except (ValueError, TypeError):
        return False


def normalize_email(email: str) -> str:
    email = (email or "").strip().lower()
    if "@" not in email or "." not in email.split("@")[-1] or " " in email or len(email) > 320:
        raise Invalid("Enter a valid email address.")
    return email


def check_password_rules(password: str) -> None:
    if len(password or "") < MIN_PASSWORD:
        raise Invalid(f"Use at least {MIN_PASSWORD} characters for the password.")
    if len(password) > 256:
        raise Invalid("That password is too long.")


class Throttle:
    """At most `limit` failures per key in `window` seconds."""

    def __init__(self, limit: int = 5, window: float = 600) -> None:
        self.limit, self.window = limit, window
        self.fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str) -> None:
        with self._lock:
            t = time.time()
            self.fails[key] = [x for x in self.fails.get(key, []) if t - x < self.window]
            if len(self.fails[key]) >= self.limit:
                raise TooMany("Too many wrong attempts. Wait 10 minutes and try again.")

    def fail(self, key: str) -> None:
        with self._lock:
            self.fails.setdefault(key, []).append(time.time())

    def reset(self, key: str) -> None:
        with self._lock:
            self.fails.pop(key, None)


class Auth:
    def __init__(self, db: DB, registration: str = "invite", session_days: int = 30):
        self.db = db
        self._registration = registration
        self.session_days = session_days
        self.throttle = Throttle(limit=5, window=600)
        self._touch: dict[int, float] = {}
        secret = db.meta("secret")
        if not secret:
            secret = secrets.token_hex(32)
            db.set_meta("secret", secret)
        self.secret = bytes.fromhex(secret)

    # ------------------------------------------------------------------ users

    @staticmethod
    def user_out(u: dict[str, Any]) -> dict[str, Any]:
        return {"id": u["id"], "email": u["email"], "name": u.get("name") or u["email"].split("@")[0],
                "role": u["role"], "disabled": bool(u.get("disabled")), "created_at": iso(u["created_at"]),
                "last_seen_at": iso(u.get("last_seen_at"))}

    @property
    def registration(self) -> str:
        return (self.db.meta("settings", {}) or {}).get("registration") or self._registration

    def has_users(self) -> bool:
        return bool(self.db.val("SELECT COUNT(*) FROM users", default=0))

    def get_user(self, user_id: int) -> dict[str, Any]:
        u = self.db.one("SELECT * FROM users WHERE id=?", (user_id,))
        if not u:
            raise NotFound("No such account.")
        return u

    def find_user(self, email: str) -> dict[str, Any] | None:
        return self.db.one("SELECT * FROM users WHERE email=?", ((email or "").strip().lower(),))

    def _insert(self, email: str, password: str, name: str, role: str) -> dict[str, Any]:
        if self.find_user(email):
            raise Conflict("An account with this email already exists.")
        uid = self.db.x("INSERT INTO users(email, name, password, role, created_at) VALUES(?,?,?,?,?)",
                        (email, (name or "").strip()[:80], hash_password(password), role, time.time())).lastrowid
        return self.get_user(uid)

    def register(self, email: str, password: str, name: str = "", invite: str | None = None) -> dict[str, Any]:
        email = normalize_email(email)
        check_password_rules(password)
        with self.db.tx():
            if not self.has_users():
                return self._insert(email, password, name, "owner")
            if invite:
                link = self._link(invite, "invite")
                if link["email"] and link["email"] != email:
                    raise Forbidden("This invite is for a different email address.")
                if self.registration == "closed":
                    raise Forbidden("Sign-up is closed on this server.")
                u = self._insert(email, password, name, link["role"])
                self.db.x("UPDATE links SET used_at=? WHERE id=?", (time.time(), link["id"]))
                return u
            if self.registration != "open":
                raise Forbidden("Sign-up needs an invite link from an admin.")
            return self._insert(email, password, name, "member")

    def login(self, email: str, password: str) -> dict[str, Any]:
        email = (email or "").strip().lower()
        self.throttle.check(email)
        u = self.find_user(email)
        if u is None or not verify_password(u.get("password"), password or ""):
            self.throttle.fail(email)
            raise Unauthorized("Wrong email or password.")
        if u["disabled"]:
            raise Forbidden("This account is disabled. Ask an admin.")
        self.throttle.reset(email)
        return u

    def set_password(self, user_id: int, new_password: str, keep_token: int | None = None) -> None:
        check_password_rules(new_password)
        with self.db.tx():
            self.db.x("UPDATE users SET password=?, epoch=epoch+1 WHERE id=?", (hash_password(new_password), user_id))
            self.db.x("DELETE FROM tokens WHERE user_id=? AND kind='session' AND id IS NOT ?", (user_id, keep_token))

    def change_password(self, user_id: int, current: str, new_password: str, keep_token: int | None) -> None:
        u = self.get_user(user_id)
        self.throttle.check(f"pw:{user_id}")
        if not verify_password(u.get("password"), current or ""):
            self.throttle.fail(f"pw:{user_id}")
            raise Unauthorized("Your current password isn't right.")
        self.throttle.reset(f"pw:{user_id}")
        self.set_password(user_id, new_password, keep_token)

    def rename(self, user_id: int, name: str) -> dict[str, Any]:
        self.db.x("UPDATE users SET name=? WHERE id=?", ((name or "").strip()[:80], user_id))
        return self.get_user(user_id)

    # ------------------------------------------------------------------ tokens

    def issue(self, user_id: int, kind: str, name: str = "", scope: str = "full",
              computer_id: int | None = None) -> tuple[str, dict[str, Any]]:
        if scope not in ("full", "read", "press") or (kind == "session" and scope != "full"):
            raise Invalid("scope must be full or read.")
        if (scope == "press") != (computer_id is not None):
            raise Invalid("A press key belongs to one computer.")
        raw = (SESSION_PREFIX if kind == "session" else KEY_PREFIX) + secrets.token_urlsafe(32)
        t = time.time()
        row = {"user_id": user_id, "kind": kind,
               "name": (name or ("Browser" if kind == "session" else "API key")).strip()[:80],
               "prefix": raw[:8], "hash": _h(raw), "scope": scope, "computer_id": computer_id, "created_at": t,
               "last_used_at": t if kind == "session" else None,
               "expires_at": t + self.session_days * 86400 if kind == "session" else None}
        row["id"] = self.db.x(
            "INSERT INTO tokens(user_id,kind,name,prefix,hash,scope,computer_id,created_at,last_used_at,expires_at) "
            "VALUES(:user_id,:kind,:name,:prefix,:hash,:scope,:computer_id,:created_at,:last_used_at,:expires_at)",
            row).lastrowid
        return raw, row

    def check(self, raw: str | None) -> tuple[dict[str, Any], dict[str, Any]] | None:
        """(user, token) for a valid session or key of an enabled account, else None. Sessions slide."""
        if not raw or not raw.startswith((SESSION_PREFIX, KEY_PREFIX)):
            return None
        t = self.db.one("SELECT * FROM tokens WHERE hash=?", (_h(raw),))
        if not t:
            return None
        n = time.time()
        if t["expires_at"] and n > t["expires_at"]:
            self.db.x("DELETE FROM tokens WHERE id=?", (t["id"],))
            return None
        u = self.db.one("SELECT * FROM users WHERE id=?", (t["user_id"],))
        if not u or u["disabled"]:
            return None
        if n - self._touch.get(t["id"], 0) > 120:
            self._touch[t["id"]] = n
            exp = n + self.session_days * 86400 if t["kind"] == "session" else None
            self.db.x("UPDATE tokens SET last_used_at=?, expires_at=COALESCE(?, expires_at) WHERE id=?", (n, exp, t["id"]))
            if t["scope"] != "press":
                self.db.x("UPDATE users SET last_seen_at=? WHERE id=?", (n, u["id"]))
        return u, t

    def revoke(self, user_id: int, token_id: int, kind: str) -> bool:
        return self.db.x("DELETE FROM tokens WHERE id=? AND user_id=? AND kind=? AND scope!='press'",
                         (token_id, user_id, kind)).rowcount > 0

    def revoke_all(self, user_id: int) -> int:
        """Every session and key (press keys stay: the computers keep working)."""
        self.db.x("UPDATE users SET epoch=epoch+1 WHERE id=?", (user_id,))
        return self.db.x("DELETE FROM tokens WHERE user_id=? AND scope!='press'", (user_id,)).rowcount

    def keys(self, user_id: int) -> list[dict[str, Any]]:
        return self.db.q("SELECT * FROM tokens WHERE user_id=? AND kind='key' AND scope!='press' ORDER BY created_at",
                         (user_id,))

    def sessions(self, user_id: int) -> list[dict[str, Any]]:
        return self.db.q("SELECT * FROM tokens WHERE user_id=? AND kind='session' ORDER BY last_used_at DESC",
                         (user_id,))

    @staticmethod
    def key_out(t: dict[str, Any]) -> dict[str, Any]:
        return {"id": t["id"], "name": t["name"], "scope": t["scope"], "prefix": t["prefix"],
                "created_at": iso(t["created_at"]), "last_used_at": iso(t["last_used_at"])}

    # ------------------------------------------------------------------ invite and reset links

    def create_invite(self, by: int, email: str | None, role: str, days: float = 7) -> tuple[str, dict[str, Any]]:
        if role not in ("admin", "member"):
            raise Invalid("role must be admin or member.")
        email = normalize_email(email) if email else None
        if email and self.find_user(email):
            raise Conflict("An account with this email already exists.")
        return self._new_link("invite", by, email=email, role=role, ttl=max(0.1, min(90.0, days)) * 86400)

    def create_reset(self, by: int | None, user_id: int) -> tuple[str, dict[str, Any]]:
        self.get_user(user_id)
        self.db.x("DELETE FROM links WHERE kind='reset' AND user_id=? AND used_at IS NULL", (user_id,))
        return self._new_link("reset", by, user_id=user_id, ttl=48 * 3600)

    def _new_link(self, kind: str, by: int | None, *, email: str | None = None, role: str = "member",
                  user_id: int | None = None, ttl: float) -> tuple[str, dict[str, Any]]:
        raw = secrets.token_urlsafe(24)
        t = time.time()
        lid = self.db.x("INSERT INTO links(kind, hash, email, role, user_id, created_by, created_at, expires_at) "
                        "VALUES(?,?,?,?,?,?,?,?)", (kind, _h(raw), email, role, user_id, by, t, t + ttl)).lastrowid
        return raw, self.db.one("SELECT * FROM links WHERE id=?", (lid,)) or {}

    def _link(self, raw: str, kind: str) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM links WHERE hash=? AND kind=?", (_h(raw or ""), kind))
        if not row or row["used_at"] or row["expires_at"] < time.time():
            raise NotFound("This link is no longer valid. Ask an admin for a new one.")
        return row

    def invite_info(self, raw: str) -> dict[str, Any]:
        row = self._link(raw, "invite")
        by = self.db.one("SELECT name, email FROM users WHERE id=?", (row["created_by"],)) or {}
        return {"email": row["email"], "role": row["role"],
                "invited_by": by.get("name") or (by.get("email") or "").split("@")[0] or None,
                "expires_at": iso(row["expires_at"])}

    def use_reset(self, raw: str, password: str) -> dict[str, Any]:
        row = self._link(raw, "reset")
        check_password_rules(password)
        self.set_password(row["user_id"], password)
        self.db.x("UPDATE links SET used_at=? WHERE id=?", (time.time(), row["id"]))
        return self.get_user(row["user_id"])

    def invites(self) -> list[dict[str, Any]]:
        rows = self.db.q("SELECT l.*, u.name AS by_name, u.email AS by_email FROM links l "
                         "LEFT JOIN users u ON u.id=l.created_by WHERE l.kind='invite' AND l.used_at IS NULL "
                         "AND l.expires_at>? ORDER BY l.created_at DESC", (time.time(),))
        return [self.invite_out(r) for r in rows]

    @staticmethod
    def invite_out(r: dict[str, Any]) -> dict[str, Any]:
        return {"id": r["id"], "email": r["email"], "role": r["role"], "created_at": iso(r["created_at"]),
                "expires_at": iso(r["expires_at"]),
                "invited_by": r.get("by_name") or (r.get("by_email") or "").split("@")[0] or None}

    # ------------------------------------------------------------------ signed URLs

    def sign(self, resource: str, v: str, exp: int, owner_id: int) -> str:
        epoch = self.db.val("SELECT epoch FROM users WHERE id=?", (owner_id,), default=0)
        msg = f"{resource}|{v}|{exp}|{owner_id}|{epoch}".encode()
        return hmac.new(self.secret, msg, hashlib.sha256).hexdigest()[:32]

    def signed(self, resource: str, v: str | int | None, owner_id: int) -> str:
        """`resource` plus `v=&exp=&sig=`; stable inside a day so browsers can cache it, valid at least a day.
        `resource` is the route path with any query that picks the thing (`…/thumb?path=figs%2Fa.png`)."""
        exp = (int(time.time() // SIGN_WINDOW) + 2) * SIGN_WINDOW
        v = str(v or "0")
        sep = "&" if "?" in resource else "?"
        return f"{resource}{sep}v={v}&exp={exp}&sig={self.sign(resource, v, exp, owner_id)}"

    def sig_ok(self, resource: str, v: str, exp: str, sig: str, owner_id: int) -> bool:
        try:
            e = int(exp)
        except (TypeError, ValueError):
            return False
        return e > time.time() and hmac.compare_digest(self.sign(resource, v or "0", e, owner_id), sig or "")
