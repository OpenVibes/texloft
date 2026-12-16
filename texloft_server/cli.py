"""`texloft` CLI: serve, demo, create-key, reset-password, invite, reset-link."""

from __future__ import annotations

import argparse
import secrets
import sys


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="texloft", description="Texloft server and tools. Every draft finds its shelf.")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve", help="run the server")
    s.add_argument("--host")
    s.add_argument("--port", type=int)

    d = sub.add_parser("demo", help="run a demo server with made-up LaTeX documents and an in-process press")
    d.add_argument("--host", default="127.0.0.1")
    d.add_argument("--port", type=int, default=8951)

    k = sub.add_parser("create-key", help="create an API key for an account and print it once")
    k.add_argument("--email", required=True)
    k.add_argument("--name", default="CLI")
    k.add_argument("--scope", choices=("full", "read"), default="full")

    rp = sub.add_parser("reset-password", help="set a new random password for an account and print it")
    rp.add_argument("--email", required=True)

    inv = sub.add_parser("invite", help="create an invite link and print its token and path")
    inv.add_argument("--email")
    inv.add_argument("--role", choices=("member", "admin"), default="member")
    inv.add_argument("--days", type=float, default=7)

    rl = sub.add_parser("reset-link", help="create a 48-hour password reset link for an account")
    rl.add_argument("--email", required=True)

    a = p.parse_args(argv)

    from .config import Settings

    if a.cmd == "serve":
        import uvicorn

        from .app import create_app

        st = Settings.from_env()
        uvicorn.run(create_app(st), host=a.host or st.bind, port=a.port or st.port,
                    proxy_headers=False, timeout_keep_alive=60)
        return 0

    if a.cmd == "demo":
        from .demo import run_demo

        return run_demo(a.host, a.port)

    from .auth import Auth
    from .db import DB, LoftError

    st = Settings.from_env()
    st.data.mkdir(parents=True, exist_ok=True)
    db = DB(st.data / "texloft.sqlite")
    auth = Auth(db, st.registration, st.session_days)

    try:
        if a.cmd == "invite":
            owner = db.one("SELECT * FROM users WHERE role='owner' ORDER BY id")
            if not owner:
                print("There is no owner account yet. Sign up in the web app first.", file=sys.stderr)
                return 2
            raw, row = auth.create_invite(owner["id"], a.email, a.role, a.days)
            print(f"Invite token: {raw}\nPath: /app/#/join/{raw}")
            return 0

        user = auth.find_user(a.email)
        if not user:
            print(f"No account with the email {a.email}.", file=sys.stderr)
            return 2

        if a.cmd == "create-key":
            raw, _ = auth.issue(user["id"], "key", a.name, a.scope)
            print(raw)
            return 0

        if a.cmd == "reset-password":
            new = secrets.token_urlsafe(14)
            auth.set_password(user["id"], new)
            print(f"New password for {user['email']}: {new}\nOther sessions were signed out. Change it after signing in.")
            return 0

        if a.cmd == "reset-link":
            raw, _ = auth.create_reset(None, user["id"])
            print(f"Reset token: {raw}\nPath: /app/#/reset/{raw}")
            return 0
    except LoftError as e:
        print(e.detail, file=sys.stderr)
        return 2
    return 1


if __name__ == "__main__":
    sys.exit(main())
