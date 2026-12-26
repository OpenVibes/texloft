"""Times, `changes` and alerts (docs/CHANGES.md), and that nothing an older client reads has changed.

data/ holds made-up libraries of two accounts saved by the last release, and what that release answered for them.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest
from conftest import SAMPLE_PDF, make_png
from fastapi.testclient import TestClient

from texloft_server.app import create_app
from texloft_server.config import Settings
from texloft_server.db import Actor
from texloft_server.mcp_tools import Caller, Tools
from texloft_server.notify import Notifier

DATA = Path(__file__).parent / "data"
DAY = 86400
SAVED = 1796169600                                     # 2 December 2026, just after the old libraries were saved
NEW_FIELDS = {"created_at", "updated_at"}
DOC = "\\documentclass{article}\n\\title{%s}\n\\begin{document}\n\\section{Start}\n%s\n\\end{document}\n"


@pytest.fixture(scope="module")
def was() -> dict[str, Any]:
    return json.loads((DATA / "texloft-0.2.0-answers.json").read_text())


class Old:
    """The libraries of the last release, opened by this one."""

    def __init__(self, tmp: Path, **settings: Any):
        self.file = tmp / "texloft.sqlite"
        shutil.copy(DATA / "texloft-0.2.0.db", self.file)
        self.settings = Settings(data=tmp, ai=True, demo_ai="fake", run_background=False, **settings)
        self.app = create_app(self.settings)
        self.core, self.http = self.app.state.core, TestClient(self.app)
        self.sam, self.kim = (self.core.auth.issue(u, "key", "reader", "read")[0] for u in (1, 2))

    def get(self, path: str, token: str | None = None, ok: bool = True) -> Any:
        r = self.http.get("/api/v1" + path, headers={"Authorization": f"Bearer {token or self.sam}"})
        assert not ok or r.status_code == 200, r.text
        return r.json() if ok else r


@pytest.fixture
def back_then(monkeypatch: pytest.MonkeyPatch) -> None:
    """The day the old libraries were saved: what was thrown away then is still in the trash and in `changes`."""
    ahead = time.time() - SAVED
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() - ahead)


@pytest.fixture
def old(tmp_path: Path, back_then: None) -> Old:
    return Old(tmp_path)


def added(was: Any, now: Any, where: str = "") -> set[str]:
    """Everything old must still be there and equal; gives the names of the fields that came along."""
    if isinstance(was, dict):
        assert isinstance(now, dict) and set(was) <= set(now), where
        return (set(now) - set(was)).union(*(added(was[k], now[k], f"{where}.{k}") for k in was))
    if isinstance(was, list):
        assert isinstance(now, list) and len(was) == len(now), where
        return set().union(*(added(a, b, f"{where}[{i}]") for i, (a, b) in enumerate(zip(was, now))))
    if isinstance(was, str) and "sig=" in was:             # signed links carry the time they end
        was, now = was.split("exp=")[0], now.split("exp=")[0]
    assert was == now, where
    return set()


# ---------------------------------------------------------------- older clients, older databases

def test_every_old_answer_is_still_there(old: Old, was: dict[str, Any]) -> None:
    for who, token in (("rest", old.sam), ("kim", old.kim)):
        for path, before in was[who].items():
            assert added(before, old.get(path, token), path) <= NEW_FIELDS, path
    for path in ("/activity", "/activity?limit=5&before=20", "/leftovers", "/suggestions", "/projects/1/timeline", "/projects/1/links"):
        assert old.get(path) == was["rest"][path]
    tools, sam = Tools(old.app), Caller(old.core.db.one("SELECT * FROM users WHERE id=1"), {"name": "r", "scope": "read", "kind": "key"})
    for name, args, before in was["mcp"]:
        now = json.loads(json.dumps(asyncio.run(getattr(tools, name)(sam, *args)), default=str))
        assert added(before, now, name) <= NEW_FIELDS
    for scope, before in was["tools"].items():
        now = {t.name: set(t.inputSchema.get("properties", {})) for t in asyncio.run(old.app.state.mcp[scope].list_tools())}
        assert set(now) - set(before) == {"changes"}
        assert all(set(args) <= now[name] <= set(args) | {"from", "to", "by"} for name, args in before.items())


def test_an_old_database_keeps_every_row(old: Old) -> None:
    before, after = sqlite3.connect(DATA / "texloft-0.2.0.db"), sqlite3.connect(old.file)
    for _ in range(2):                                     # opening it again changes nothing
        for (table,) in before.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
            columns = ", ".join(f'"{r[1]}"' for r in before.execute(f"PRAGMA table_info({table})"))
            rows = f"SELECT {columns} FROM {table}" + (" WHERE id<=(SELECT MAX(id)-2 FROM tokens)" if table == "tokens" else "")
            want = before.execute(f"SELECT {columns} FROM {table}").fetchall()
            assert want == after.execute(rows).fetchall(), table
        create_app(old.settings)
    assert after.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert after.execute("SELECT version FROM schema_version").fetchall() == [(1,)]


def test_changes_reads_the_old_log(old: Old, was: dict[str, Any]) -> None:
    ids = was["ids"]
    rows = old.get("/changes?limit=200")["changes"]
    # What Sam did in Kim's shared document (27) is here, what Kim did there or by herself isn't.
    assert sorted(r["id"] for r in rows) == [i for i in range(1, 44) if i not in (2, 25, 28)]
    assert [r["at"] for r in rows] == sorted((r["at"] for r in rows), reverse=True)
    by = {r["id"]: r for r in rows}
    assert by[4] == {"id": 4, "at": "2026-12-01T06:11:00+00:00", "kind": "texloft.file.updated", "object": "project:1",
                     "title": "Moss on Stone Walls", "summary": "Edited main.tex (+1 \u22121 words)", "can_undo": True, "undone": False,
                     "actor": {"type": "agent", "name": "Desk agent", "via": "api"}}

    def said(i: int) -> tuple[str, ...]:
        return by[i]["kind"].removeprefix("texloft."), by[i]["object"], by[i]["title"], by[i]["summary"]
    tide, bells = "A Tide Gauge, Renamed", "Bells of the Valley"
    assert by[1]["actor"] == {"type": "me", "name": "Sam", "via": "phone"}
    assert said(5) == ("project.deadline_set", "project:1", "Moss on Stone Walls", "Deadline 2027-01-15, changed venue")
    assert said(6) == ("project.updated", "project:2", "A Tide Gauge for Small Harbours", "Marked as submitted, changed tags")
    assert said(7) == ("project.updated", "project:2", tide, "Renamed, was A Tide Gauge for Small Harbours")
    assert said(9) == ("project.updated", "project:3", bells, "Undid: Starred") and by[8]["undone"]
    assert said(12) == ("file.updated", "project:2", tide, "Moved fig.png to gauge.png")
    assert said(13) == ("file.deleted", "project:2", tide, "Moved gauge.png to the trash")
    assert said(14) == ("trash.restored", "trash:1", tide, "Restored 1 file from the trash")
    assert said(18)[0] == "leftovers.restored" and said(17)[3] == "Moved 3 leftovers to the trash"
    assert said(22) == ("shelf.deleted", f"shelf:{ids['shelf_gone']}", "Old things", "Deleted the shelf, not its documents")
    assert said(24) == ("project.shared", "project:2", tide, "Shared with kim@example.com as editor")
    assert said(27)[1:3] == (f"project:{ids['kite']}", "Kites in Winter") and by[26]["actor"]["name"] == "Kim"
    assert said(33) == ("link.deleted", "link:2", "Moss on Stone Walls", "Turned off a public link to the PDF")
    assert said(34) == ("project.split", f"project:{ids['split']}", "Bells, the Old One", f"Split off from {bells}")
    assert said(35) == ("project.merged", "project:3", bells, "Took in Bells, the Old One")
    assert said(37)[3] == "Named a version First draft" and said(38)[3] == "Main version: Current"
    assert said(40)[0] == "project.split" and said(43) == ("computer.deleted", "", "Spare box", "Removed the computer and its 1 version")
    assert all(r["kind"].count(".") == 2 and r["title"] and r["summary"] for r in rows)


def test_who_sees_what(old: Old, was: dict[str, Any]) -> None:
    kim = {r["id"]: r for r in old.get("/changes?limit=200", old.kim)["changes"]}
    assert sorted(kim) == [2, 25, 26, 27, 28] and kim[26]["title"] == "A Tide Gauge, Renamed"
    old.core.activity.log(1, Actor("Studio desk", "press"), "version.disk", "main.tex", 2, {"paths": ["../notes.tex"]}, quiet=True)
    top = old.get("/changes?limit=1", old.kim)["changes"][0]
    assert top["summary"] == "1 file changed" and "notes.tex" not in json.dumps(top)      # nothing outside the shared folder
    old.core.db.x("DELETE FROM shares WHERE project_id=2")
    assert [r["id"] for r in old.get("/changes?limit=200", old.kim)["changes"]] == [28, 27, 25, 2]
    press = old.core.auth.issue(1, "key", "press", "press", computer_id=was["ids"]["desk"])[0]
    assert old.get("/changes", press, ok=False).status_code == 403 and old.get("/changes", "txk_nobody", ok=False).status_code == 401


# ---------------------------------------------------------------- ranges

def test_ranges_on_every_list(old: Old, was: dict[str, Any]) -> None:
    ids = was["ids"]

    def got(path: str, key: str, field: str = "id") -> list[Any]:
        return [x[field] for x in old.get(path)[key]]
    everything = got("/projects", "projects")
    assert got("/projects?from=2026-12-01&to=2026-12-01", "projects") == everything
    assert got("/projects?from=2026-12-01T13:00&to=2026-12-01T13:05", "projects") == [ids["north"]]
    assert got("/projects?to=2026-12-01T12:00&sort=title", "projects") == [ids["tide"], ids["bells"], ids["kite"], ids["moss"]]
    changed = got("/projects?by=updated&from=2026-12-01T11:21&to=2026-12-01T11:50", "projects")
    assert changed == [ids["kite"], ids["tide"]]
    assert old.get("/projects?by=updated&to=2026-11-30")["total"] == 1                   # the bells were written in November
    page = old.get("/projects?from=2026-12-01&limit=2")
    assert page["next_cursor"] == "2" and page["total"] == len(everything)
    assert {h["project_id"] for h in old.get("/search?q=tide&from=2026-12-01")["hits"]} == {ids["tide"]}
    assert old.get("/search?q=tide&from=2026-12-02")["hits"] == [] == old.get("/search?q=tide&by=updated&to=2026-11-30")["projects"]
    assert got("/shelves?by=updated&from=2026-12-01T10:00", "shelves") == [ids["shelf"]] and got("/shelves?to=2026-12-01T10:00", "shelves") == []
    assert got("/builds?from=2026-12-01T06:20&to=2026-12-01T06:32", "builds") == ids["builds"][1::-1]
    assert got(f"/builds?project_id={ids['tide']}&by=updated&from=2026-12-01T06:40", "builds") == [ids["builds"][2]]
    assert got("/scans?to=2026-12-01T05:30", "scans") == [1] and got("/scans?by=updated&from=2026-12-02", "scans") == []
    assert got("/computers?from=2026-12-01T05:00&to=2026-12-01", "computers") == [ids["desk"]] and got("/computers?by=updated&from=2026-12-02", "computers") == []
    assert len(got("/trash", "entries")) == len(got("/trash?from=2026-12-01T09:20", "entries")) + len(got("/trash?to=2026-12-01T09:20", "entries"))
    assert got("/leftovers?from=2026-11-01&to=2026-11-30", "items", "path") == [] and len(got("/leftovers?from=2026-12-01", "items", "path")) == 3
    assert got(f"/projects/{ids['moss']}/links?from=2026-12-01T12:00&to=2026-12-01T12:30", "links") == [ids["link"]]
    assert got("/suggestions?from=2026-12-01", "suggestions") == got("/suggestions", "suggestions")
    assert got("/activity?from=2026-12-01T10:01&to=2026-12-01T10:12", "activity") == [21, 20]
    assert got(f"/activity?project_id={ids['tide']}&to=2026-12-01T07:12", "activity") == [7, 6]
    line = f"/projects/{ids['moss']}/timeline"
    all_of_it = old.get(line)["moments"]
    assert old.get(line + "?from=2026-11-01")["moments"] == all_of_it
    newer = old.get(line + "?from=2026-12-01T06:05&limit=1")["moments"]
    assert newer == all_of_it[:1] and old.get(line + "?to=2026-12-01T06:05")["moments"] == [m for m in all_of_it if m["at"] <= "2026-12-01T06:05:00Z"]
    for path in ("/projects", "/search?q=tide", "/shelves", "/builds", "/scans", "/computers", "/trash", "/leftovers", "/suggestions",
                 "/activity", "/changes", line, f"/projects/{ids['moss']}/links"):
        r = old.get(f"{path}{'&' if '?' in path else '?'}from=someday", ok=False)
        assert r.status_code == 400 and "last 7 days" in r.json()["detail"], path
    assert old.get("/projects?by=price", ok=False).status_code == 400


def test_filters_and_pages(old: Old) -> None:
    def ids(query: str) -> list[int]:
        return [c["id"] for c in old.get("/changes?" + query)["changes"]]
    assert ids("kinds=file.deleted") == [15, 13] == ids("kinds=texloft.file.deleted") and ids("kinds=fil") == []
    assert ids("kinds=shelf,link.created") == [32, 31, 22, 21, 20]
    assert ids("actor=desk%20agent") == [39, 19, 15, 6, 4] == ids("actor=agent") and ids("actor=kim") == [26]
    assert ids("from=2026-12-01T05:00&to=2026-12-01T06:01") == [3, 1]
    seen, cursor = [], ""
    while True:
        page = old.get(f"/changes?actor=me&limit=7&cursor={cursor}")
        seen += [c["id"] for c in page["changes"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert seen == ids("actor=me&limit=200") and len(seen) == 35
    assert old.get("/changes?cursor=nope", ok=False).status_code == 422


def test_today_follows_the_apps_zone(tmp_path: Path, back_then: None) -> None:
    old = Old(tmp_path, tz="Asia/Kolkata")
    old.core.db.x("UPDATE activity SET at=1796151600 WHERE id=43")                      # 1 December, 19:00 UTC
    assert 43 not in [c["id"] for c in old.get("/changes?from=2026-12-01&to=2026-12-01")["changes"]]
    assert old.get("/changes?from=2026-12-02")["changes"][0]["at"] == "2026-12-02T00:30:00+05:30"


# ---------------------------------------------------------------- new changes

class Desk:
    """One account with a computer and a document on it."""

    def __init__(self, env: dict[str, Any], title: str = "Kelp Forests"):
        self.env, self.client, self.core = env, env["client"], env["core"]
        self.token, self.user = env["make_user"]("sam@example.com", name="Sam")
        self.fp = env["add_press"](self.token, "Studio desk")
        self.fp.put_file("~/Papers/kelp/main.tex", DOC % (title, "Kelp grows in cold clear water."))
        self.fp.put_file("~/Papers/kelp/fig.png", make_png())
        self.fp.scan(["~/Papers/kelp/main.tex"], pdfs={"~/Papers/kelp/main.tex": SAMPLE_PDF})
        p = self.get("/projects")["projects"][0]
        self.pid, self.vid = p["id"], p["main_version_id"]

    def do(self, method: str, path: str, body: Any = None, token: str | None = None) -> Any:
        r = self.client.request(method, "/api/v1" + path, headers={"Authorization": f"Bearer {token or self.token}"},
                                **({} if method == "GET" else {"json": body or {}}))
        assert r.status_code == 200, r.text
        return r.json()

    def get(self, path: str, token: str | None = None) -> Any:
        return self.do("GET", path, token=token)

    def key(self, scope: str = "full") -> str:
        return self.do("POST", "/keys", {"name": "Desk agent", "scope": scope})["token"]

    def save(self, change: Any, token: str | None = None) -> None:
        f = self.get(f"/versions/{self.vid}/file?path=main.tex", token)
        self.do("PUT", f"/versions/{self.vid}/file", {"path": "main.tex", "text": change(f["text"]), "base_sha": f["sha"]}, token)

    def build(self, token: str | None = None, fail: bool = False, trigger: str = "button") -> int:
        self.fp.fail_build = fail
        bid = self.do("POST", f"/versions/{self.vid}/build", {"trigger": trigger}, token)["build"]["id"]
        return self.wait(bid)

    def wait(self, bid: int) -> int:
        for _ in range(500):
            if self.core.db.val("SELECT status FROM builds WHERE id=?", (bid,)) not in ("queued", "running"):
                return bid
            time.sleep(0.01)
        raise AssertionError("the build never ended")

    def said(self, query: str = "") -> list[tuple[str, ...]]:
        return [(c["kind"].removeprefix("texloft."), c["title"], c["summary"], c["actor"]["type"])
                for c in self.get("/changes?" + query)["changes"]]


def test_builds_and_what_the_computer_finds(env: dict[str, Any]) -> None:
    d = Desk(env)
    kelp = "Kelp Forests"
    assert d.said() == [("project.created", kelp, "Found on Studio desk", "app"), ("computer.created", "Studio desk", "Added a computer", "me")]
    d.build()
    bad = d.build(d.key(), fail=True)
    assert d.said("kinds=build") == [("build.failed", kelp, "Undefined control sequence.", "agent"), ("build.done", kelp, "Built, 2 pages", "me")]
    assert d.get("/changes?kinds=build.failed")["changes"][0]["object"] == f"build:{bad}"
    # Edited on the computer: one line for a sitting, none for what was saved here.
    d.save(lambda t: t.replace("cold", "very cold"))
    d.fp.scan(["~/Papers/kelp/main.tex"])
    assert d.said("kinds=version") == []
    for text in ("Kelp sways.", "Kelp sways slowly."):
        d.fp.put_file("~/Papers/kelp/main.tex", DOC % (kelp, text))
        d.fp.scan(["~/Papers/kelp/main.tex"])
    assert d.said("kinds=version") == [("version.updated", kelp, "main.tex changed on Studio desk", "app")]
    d.fp.put_file("~/Papers/kelp/fig.png", make_png((1, 2, 3)))
    d.fp.put_file("~/Papers/kelp/draft.tex", DOC % (kelp, "Kelp sways slowly."))
    d.fp.scan(["~/Papers/kelp/main.tex", "~/Papers/kelp/draft.tex"])
    assert ("version.created", kelp, "New on Studio desk: draft.tex", "app") in d.said("kinds=version")
    assert ("version.updated", kelp, "fig.png, main.tex changed on Studio desk", "app") in d.said("kinds=version")
    d.fp.scan(["~/Papers/kelp/main.tex"], removed=["~/Papers/kelp/draft.tex"])
    assert d.said()[0] == ("version.deleted", kelp, "Gone on Studio desk: draft.tex", "app")
    d.fp.scan(["~/Papers/kelp/main.tex", "~/Papers/kelp/draft.tex"])
    assert d.said()[0] == ("version.restored", kelp, "Back on Studio desk: draft.tex", "app")
    # The list the apps show has what it always had.
    assert [a["action"] for a in d.get("/activity")["activity"]] == ["file.save", "computer.add"]
    assert d.get(f"/activity?project_id={d.pid}")["activity"] == d.get("/activity?limit=1")["activity"]


def test_a_sitting_goes_on_past_its_builds(env: dict[str, Any]) -> None:
    d = Desk(env)
    d.do("PATCH", f"/projects/{d.pid}", {"auto_build": True})
    for word in ("cold", "clear", "water"):
        d.save(lambda t, w=word: t.replace(w, "very " + w))
        d.wait(d.core.db.val("SELECT MAX(id) FROM builds"))
    assert [a["action"] for a in d.get("/activity")["activity"]] == ["file.save", "project.update", "computer.add"]
    rows = d.get("/changes?limit=2")["changes"]
    assert [(r["kind"], r["summary"]) for r in rows] == [
        ("texloft.build.done", "Built, 2 pages"), ("texloft.file.updated", "Edited main.tex (+3 words)")]
    assert rows[0]["object"] == f"build:{d.core.db.val('SELECT MAX(id) FROM builds')}"
    # Lines whose time moved on still come once each, in the order of time.
    d.core.activity.log(d.user["id"], Actor("Sam", "web", d.user["id"]), "shelf.create", "Later")
    d.core.db.x("UPDATE activity SET at=at+5 WHERE action='file.save'")
    first = d.get("/changes?limit=1")
    assert first["changes"][0]["kind"] == "texloft.file.updated"
    rest = d.get(f"/changes?cursor={first['next_cursor']}")["changes"]
    assert [r["kind"] for r in rest][:2] == ["texloft.shelf.created", "texloft.build.done"] and len(rest) == 5


def test_shelves_and_computers_tell_too(env: dict[str, Any]) -> None:
    d = Desk(env)
    s = d.do("POST", "/shelves", {"name": "Sea"})["shelf"]
    assert s["created_at"] == s["updated_at"]
    d.do("POST", f"/shelves/{s['id']}/projects", {"add": [d.pid]}, d.key())
    d.do("POST", f"/shelves/{s['id']}/projects", {"add": [d.pid]})                      # already there: nothing happened
    d.do("PATCH", f"/shelves/{s['id']}", {"name": "The Sea"})
    d.do("PATCH", f"/shelves/{s['id']}", {"name": "The Sea"})
    d.do("PATCH", f"/computers/{d.fp.cid}", {"watch": False, "lent": True})
    assert d.said("limit=4") == [
        ("computer.updated", "Studio desk", "Changed watch, lent", "me"), ("shelf.updated", "The Sea", "Renamed, was Sea", "me"),
        ("shelf.updated", "Sea", "1 document put on it", "agent"), ("shelf.created", "Sea", "New shelf", "me")]
    rows = d.get("/changes?limit=4")["changes"]
    assert [r["object"] for r in rows] == [f"computer:{d.fp.cid}"] + [f"shelf:{s['id']}"] * 3
    d.do("DELETE", f"/shelves/{s['id']}")
    d.do("POST", f"/activity/{d.get('/activity?limit=1')['activity'][0]['id']}/undo")
    assert d.said("limit=1") == [("shelf.restored", "The Sea", "Undid: Deleted the shelf, not its documents", "me")]
    assert d.get("/shelves")["shelves"][0]["projects"] == 1


def test_what_is_gone_for_good_stays_known_for_30_days(env: dict[str, Any]) -> None:
    d = Desk(env)
    for name in ("one", "two"):
        d.do("PUT", f"/versions/{d.vid}/file", {"path": f"{name}.tex", "text": "Words.\n", "create": True})
        d.client.delete(f"/api/v1/versions/{d.vid}/file?path={name}.tex", headers={"Authorization": f"Bearer {d.token}"})
    two, one = [e["id"] for e in d.get("/trash")["entries"]]
    d.do("DELETE", f"/trash/{one}", token=d.key())
    d.core.db.x("UPDATE trash SET expires_at=? WHERE id=?", (time.time() - 1, two))
    shown = d.get("/activity")
    d.core.sweep()
    assert d.get("/activity") == shown
    assert d.said("kinds=trash") == [("trash.purged", "two.tex", "The time of 1 file in the trash was over", "app"),
                                     ("trash.purged", "one.tex", "Deleted 1 file for good", "agent")]
    assert [r["object"] for r in d.get("/changes?kinds=trash")["changes"]] == [f"trash:{two}", f"trash:{one}"]
    d.do("DELETE", f"/computers/{d.fp.cid}")
    assert d.said("limit=2") == [("computer.deleted", "Studio desk", "Removed the computer and its 1 version", "me"),
                                 ("project.deleted", "Kelp Forests", "Went with Studio desk", "me")]
    d.core.db.x("UPDATE activity SET at=at-?", (31 * DAY,))
    assert {k for k, *_ in d.said()} == {"computer.created", "project.created", "file.created", "file.deleted"}
    lines = d.core.db.val("SELECT COUNT(*) FROM activity")
    d.core.sweep()
    assert d.core.db.val("SELECT COUNT(*) FROM activity") == lines - 2                  # the quiet ones; the apps' list keeps its own


def test_over_mcp_the_argument_is_called_from(env: dict[str, Any]) -> None:
    from test_cli_and_mcp import _mcp_call
    d = Desk(env)
    read, full = d.key("read"), d.key()

    def call(name: str, _token: str = read, **args: Any) -> Any:
        r = _mcp_call(d.client, _token, "tools/call", {"name": name, "arguments": args})["result"]
        return r if r.get("isError") else json.loads(r["content"][0]["text"])
    schema = {t["name"]: t["inputSchema"].get("properties", {}) for t in _mcp_call(d.client, read, "tools/list")["result"]["tools"]}
    assert not any("from_" in p for p in schema.values())
    assert all({"from", "to"} <= set(schema[n]) for n in ("list_projects", "search", "timeline", "leftovers", "list_computers", "changes"))
    assert [c["object"] for c in call("changes", **{"from": "today", "kinds": ["project.created"]})["changes"]] == [f"project:{d.pid}"]
    assert call("list_projects", **{"from": "today"})["projects"] and call("list_projects", **{"from": "yesterday"})["projects"] == []
    assert call("search", q="kelp", **{"to": "2020-01-01"})["hits"] == [] and call("search", q="kelp")["hits"]
    assert call("timeline", project=str(d.pid), **{"to": "2020-01-01"})["moments"] == []
    assert call("list_computers", **{"from": "yesterday"})["computers"] == []
    assert "last 7 days" in call("changes", **{"from": "whenever"})["content"][0]["text"]
    call("update_project", full, project=str(d.pid), status="review")
    assert call("changes", limit=1)["changes"][0]["actor"] == {"type": "agent", "name": "Desk agent", "via": "mcp"}
    said = _mcp_call(d.client, read, "initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
    assert "call `changes` with a time range such as `yesterday` or `last 7 days`." in said["result"]["instructions"]


# ---------------------------------------------------------------- alerts

class Pingdesk:
    def __init__(self) -> None:
        self.got = got = []

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None:
                pass

            def do_POST(self) -> None:
                alerts = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["alerts"]
                got.extend(alerts)
                body = json.dumps({"accepted": [{"key": a["key"], "id": 1, "folded": False} for a in alerts], "rejected": []}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


def test_alerts(env: dict[str, Any]) -> None:
    desk = Pingdesk()
    d = Desk(env)
    d.core.notifier = Notifier("texloft", d.core.db.path, desk.url, "k")
    bot = d.key()
    d.do("PATCH", f"/projects/{d.pid}", {"deadline": "2027-02-01"})
    d.do("PATCH", f"/projects/{d.pid}", {"deadline": "2027-02-02"}, bot)
    d.do("PATCH", f"/projects/{d.pid}", {"deadline": None})
    bad = d.build(fail=True)
    d.build(bot, fail=True)
    d.build()
    d.build(fail=True, trigger="auto")                                                  # while somebody types: no alert
    d.fp.put_file("~/Papers/kelp/main.tex", DOC % ("Kelp Forests", "Kelp sways."))
    d.fp.scan(["~/Papers/kelp/main.tex"])
    # Another account's library is nobody else's business, not even that of the server's owner.
    t2, _ = env["invite_user"](d.token, "kim@example.com", name="Kim")
    d.do("POST", "/shelves", {"name": "Kim's secret shelf"}, t2)
    assert d.core.notifier.flush_once()["sent"] == 6
    desk.server.shutdown()
    assert [(a["kind"], a["needs"], a["actor"]["type"]) for a in desk.got] == [
        ("texloft.project.deadline_set", "agent", "me"), ("texloft.project.deadline_set", "info", "agent"),
        ("texloft.project.updated", "info", "me"), ("texloft.build.failed", "agent", "me"),
        ("texloft.build.failed", "info", "agent"), ("texloft.build.done", "info", "me")]
    assert desk.got[0]["summary"] == "Kelp Forests: Deadline 2027-02-01" and desk.got[0]["priority"] == "normal"
    assert desk.got[0]["fetch"] == {"tool": "get_project", "arguments": {"project": str(d.pid)}}
    assert desk.got[3]["summary"] == "Kelp Forests: Undefined control sequence." and desk.got[3]["object"] == f"build:{bad}"
    assert desk.got[3]["fetch"] == {"tool": "get_build", "arguments": {"build_id": bad}}


def test_no_alert_without_settings_or_without_the_change(env: dict[str, Any]) -> None:
    d = Desk(env)
    db, uid = d.core.db, d.user["id"]
    d.do("PATCH", f"/projects/{d.pid}", {"status": "review"})
    assert db.val("SELECT COUNT(*) FROM notify_outbox") == 0
    d.core.notifier = Notifier("texloft", db.path, "http://127.0.0.1:9", "k")
    lines, heard, woken = db.val("SELECT COUNT(*) FROM activity"), [], []
    d.core.bus._send = lambda to, event: heard.append(event)
    d.core.updater._wake = lambda *a: woken.append(a)
    db.x("CREATE TRIGGER broken BEFORE INSERT ON notify_outbox BEGIN SELECT RAISE(ABORT, 'full'); END")
    lib, me = d.core.lib(uid), Actor("Sam", "web", uid, "me")
    with pytest.raises(sqlite3.Error):
        d.core.projects.update(lib, d.pid, {"title": "Lost", "deadline": "2027-03-01"}, me)
    with pytest.raises(sqlite3.Error):
        d.core.projects.add_shelf(lib, {"name": "Lost"}, me)
    with pytest.raises(sqlite3.Error):                     # an undo, its line and its mark go together
        asyncio.run(d.core.activity.undo(lib, db.val("SELECT id FROM activity WHERE action='project.update'"), me))
    p = db.one("SELECT title, deadline, status FROM projects WHERE id=?", (d.pid,))
    assert p == {"title": "Kelp Forests", "deadline": None, "status": "review"}
    assert db.val("SELECT COUNT(*) FROM shelves") == 0 and db.val("SELECT COUNT(*) FROM activity") == lines
    assert db.val("SELECT COUNT(*) FROM activity WHERE undone_at IS NOT NULL") == 0
    assert heard == [] == woken
