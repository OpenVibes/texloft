"""Tests for the CLI commands and the MCP server (/mcp, read vs full scopes, writes logged as via:'mcp' and undoable)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from texloft_server import cli


def _mcp_call(client, token: str, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    r = client.post(
        "/mcp",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        },
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
    )
    assert r.status_code == 200, r.text
    if r.headers.get("content-type", "").startswith("text/event-stream"):
        for line in r.text.splitlines():
            if line.startswith("data:"):
                return json.loads(line[5:].strip())
        raise AssertionError(f"No SSE data line: {r.text}")
    return r.json()


def test_mcp_read_and_full_keys_and_undo(env: dict[str, Any]) -> None:
    client = env["client"]
    tok, _ = env["make_user"]("mcp@example.com", name="MCP User")
    h = {"Authorization": f"Bearer {tok}"}

    fp = env["add_press"](tok, "MCP Box")
    fp.put_file(
        "~/Papers/alpha/main.tex",
        "\\documentclass{article}\n\\title{Alpha Paper}\n\\begin{document}\n\\section{Intro}\nHello world.\n\\end{document}\n",
    )
    fp.scan(["~/Papers/alpha/main.tex"])

    rk = client.post("/api/v1/keys", headers=h, json={"name": "ReaderBot", "scope": "read"}).json()["token"]
    fk = client.post("/api/v1/keys", headers=h, json={"name": "AgentBot", "scope": "full"}).json()["token"]

    # Unauthenticated and press key refused
    assert client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).status_code == 401
    assert client.post("/mcp", headers={"Authorization": f"Bearer {fp.token}"},
                       json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).status_code == 403

    # Read key lists ONLY the 15 read tools
    r_tools = {t["name"] for t in _mcp_call(client, rk, "tools/list")["result"]["tools"]}
    expected_read = {
        "overview", "list_projects", "get_project", "read_file", "outline", "search",
        "list_assets", "references", "timeline", "compare_versions", "get_build",
        "checks", "leftovers", "list_computers", "changes",
    }
    assert r_tools == expected_read

    # Full key lists all 27 tools
    f_tools = {t["name"] for t in _mcp_call(client, fk, "tools/list")["result"]["tools"]}
    expected_write = {
        "edit_file", "write_file", "build", "new_project", "update_project",
        "merge_projects", "split_versions", "set_main_version", "clean_leftovers",
        "restore", "scan", "undo",
    }
    assert f_tools == expected_read | expected_write

    # Call read tool with read key
    ov = _mcp_call(client, rk, "tools/call", {"name": "overview", "arguments": {}})
    ov_data = json.loads(ov["result"]["content"][0]["text"])
    assert ov_data["counts"]["projects"] == 1

    # Call edit_file with full key -> logged as via:'mcp' with key name, and undoable!
    ed = _mcp_call(client, fk, "tools/call", {
        "name": "edit_file",
        "arguments": {"project": "Alpha Paper", "path": "main.tex", "old_text": "Hello world.", "new_text": "Hello Texloft."},
    })
    assert not ed["result"].get("isError"), ed
    rf = _mcp_call(client, rk, "tools/call", {"name": "read_file", "arguments": {"project": "Alpha Paper"}})
    assert "Hello Texloft." in json.loads(rf["result"]["content"][0]["text"])["text"]

    acts = client.get("/api/v1/activity", headers=h).json()["activity"]
    mcp_act = next(a for a in acts if a["action"] == "file.save")
    assert mcp_act["via"] == "mcp"
    assert mcp_act["who"] == "AgentBot"
    assert mcp_act["can_undo"] is True

    # Undo via MCP tool
    un = _mcp_call(client, fk, "tools/call", {"name": "undo", "arguments": {"activity_id": mcp_act["id"]}})
    assert not un["result"].get("isError"), un
    rf2 = _mcp_call(client, rk, "tools/call", {"name": "read_file", "arguments": {"project": "Alpha Paper"}})
    assert "Hello world." in json.loads(rf2["result"]["content"][0]["text"])["text"]

    # Build via MCP waits and returns build result
    bd = _mcp_call(client, fk, "tools/call", {"name": "build", "arguments": {"project": "Alpha Paper", "wait_s": 10}})
    assert not bd["result"].get("isError"), bd
    assert json.loads(bd["result"]["content"][0]["text"])["build"]["status"] == "ok"


def test_cli_account_commands(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("TEXLOFT_DATA", str(tmp_path / "data"))
    # Create owner via DB/Auth
    from texloft_server.auth import Auth
    from texloft_server.db import DB

    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    db = DB(tmp_path / "data" / "texloft.sqlite")
    auth = Auth(db)
    auth.register("owner@example.com", "initial-password-1", "Owner")

    assert cli.main(["create-key", "--email", "owner@example.com", "--name", "Term", "--scope", "read"]) == 0
    key_tok = capsys.readouterr().out.strip()
    assert key_tok.startswith("txk_")

    assert cli.main(["invite", "--email", "new@example.com", "--role", "member"]) == 0
    inv_out = capsys.readouterr().out
    assert "/app/#/join/" in inv_out

    assert cli.main(["reset-link", "--email", "owner@example.com"]) == 0
    rl_out = capsys.readouterr().out
    assert "/app/#/reset/" in rl_out

    assert cli.main(["reset-password", "--email", "owner@example.com"]) == 0
    rp_out = capsys.readouterr().out
    assert "New password for owner@example.com:" in rp_out
