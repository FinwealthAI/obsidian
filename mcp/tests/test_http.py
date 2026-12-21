from __future__ import annotations

from starlette.testclient import TestClient

from obsidian_kb.server import create_app

HEADERS = {"accept": "application/json, text/event-stream", "content-type": "application/json",
           "host": "127.0.0.1:8750"}
INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}


def _rpc(client, method, token, *, host="127.0.0.1:8750", params=None):
    body = INIT if method == "initialize" else {"jsonrpc": "2.0", "id": 2, "method": method, "params": params or {}}
    return client.post("/mcp", json=body, headers={**HEADERS, "host": host, "authorization": f"Bearer {token}"})


def test_tokens_route_read_and_write(ctx):
    with TestClient(create_app(ctx), base_url="http://127.0.0.1:8750") as client:
        assert _rpc(client, "tools/list", "sai").status_code == 401
        assert _rpc(client, "tools/list", "r" * 32, host="evil.example:8750").status_code == 421   # DNS rebinding
        read = {t["name"] for t in _rpc(client, "tools/list", "r" * 32).json()["result"]["tools"]}
        write = {t["name"] for t in _rpc(client, "tools/list", "w" * 32).json()["result"]["tools"]}
        assert read == {"list_notes", "search_notes", "read_note", "get_person_dossier", "get_upcoming_dates",
                        "get_process_gaps", "get_owner_profile"}
        assert write == {"append_inbox", "create_meeting_note", "upsert_policy", "update_person_note",
                         "append_owner_note"}
        tools = _rpc(client, "tools/list", "r" * 32).json()["result"]["tools"]
        assert all(t["annotations"]["readOnlyHint"] for t in tools)
        health = client.get("/healthz").json()
        assert health == {"ok": True, "aliases": True, "vault": True,
                          "backup": {"configured": False, "age_h": None, "remote": False, "remote_age_h": None},
                          "people": {"enabled": False, "unlinked": None}}


def test_host_allowed_matches_mcp_rules():
    from obsidian_kb.server import host_allowed
    hosts = ("127.0.0.1:8750", "localhost:*")
    assert host_allowed("127.0.0.1:8750", hosts) and host_allowed("LOCALHOST:1234", hosts)
    assert not host_allowed("127.0.0.1:9999", hosts) and not host_allowed("localhost", hosts)
    assert not host_allowed("evil.localhost:80", hosts) and not host_allowed("", hosts)
