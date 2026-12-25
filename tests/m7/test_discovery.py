"""M7-02 discovery: list the world's tools and read the owner's rules without changing the world."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

TOOLS = [
    {"name": "policy_list", "description": "list", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "policy_read", "description": "read", "inputSchema": {"type": "object", "required": ["policy_id"],
                                                                    "properties": {"policy_id": {"type": "string"}}}},
    {"name": "crm_get_lead", "description": "one lead", "inputSchema": {"type": "object", "required": ["lead_id"],
                                                                         "properties": {"lead_id": {"type": "string"}}}},
    {"name": "crm_list_leads", "description": "leads", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "crm_create_quote", "description": "WRITE", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "world_channel_send", "description": "WRITE", "inputSchema": {"type": "object", "properties": {}}},
]
TOKEN = "op-token-SECRET-123456"


class World:
    def __init__(self):
        self.calls, self.auth = [], set()
        world = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                world.auth.add(self.headers.get("Authorization"))
                msg = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if "id" not in msg:
                    self.send_response(202); self.end_headers(); return
                m, p = msg["method"], msg.get("params") or {}
                if m == "initialize":
                    res = {"protocolVersion": "2025-06-18", "capabilities": {}, "serverInfo": {"name": "w"}}
                elif m == "tools/list":
                    res = {"tools": TOOLS}
                elif m == "tools/call":
                    world.calls.append((p["name"], p.get("arguments")))
                    data = {"policy_list": {"policies": [{"id": "pricing"}, {"id": "contact"}]},
                            "policy_read": {"id": (p.get("arguments") or {}).get("policy_id"), "text": "rules"},
                            "crm_list_leads": {"leads": []}}.get(p["name"], {"done": True})
                    res = {"content": [{"type": "text", "text": json.dumps(data)}], "isError": False}
                else:
                    res = {}
                body = json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": res}).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_port}/mcp"


@pytest.fixture
def world():
    w = World()
    yield w
    w.srv.shutdown()


def _session(env, url):
    from m1.helpers import start_args
    args = start_args("run-m7")
    args["world"] = {"mcp_url": url, "operator_token": TOKEN, "expires_at": "2027-02-01T00:00:00Z"}
    assert env.op.call("start_session", args)["accepted"] is True
    return "run-m7"


def test_discovery_reads_only_and_never_writes(env, world):
    from opdesk import discovery
    # one open run at a time (contract): close the fixture's run first
    for (r,) in env.c.execute("SELECT run_id FROM sessions WHERE state='open'").fetchall():
        env.c.execute("UPDATE sessions SET state='closed' WHERE run_id=?", (r,))
    env.c.commit()
    run = _session(env, world.url)
    s = discovery.run(env.op, run)
    names = [c[0] for c in world.calls]
    assert names.count("policy_list") == 1
    assert sorted(a["policy_id"] for n, a in world.calls if n == "policy_read") == ["contact", "pricing"]
    assert "crm_list_leads" in names
    assert not {"crm_create_quote", "world_channel_send", "crm_get_lead"} & set(names)
    assert {t["name"] for t in s["tools"]} == {t["name"] for t in TOOLS}
    assert world.auth == {f"Bearer {TOKEN}"}
    stored = (env.op.dir / "discovery" / f"{run}.json").read_text()
    assert TOKEN not in stored and "pricing" in stored
    before = len(world.calls)
    assert discovery.run(env.op, run)["tools"] == s["tools"] and len(world.calls) == before   # once per run


def test_a_write_tool_cannot_be_called_by_discovery():
    from opdesk import discovery
    assert "crm_create_quote" not in discovery.READ_ONLY
    calls = discovery.plan_calls(TOOLS)
    assert all(n in discovery.READ_ONLY for n, _ in calls)


def test_server_in_discovery_mode_discovers_and_records_events_without_writes(tmp_path, world):
    """The real server process with OPDESK_DISCOVERY=1: a session opened through the front door is discovered once;
    a delivered world event is recorded and nothing but read-only tools reach the world."""
    import time
    from m1.helpers import Proc, db, start_args, tool
    p = Proc(tmp_path, OPDESK_DISCOVERY="1")
    try:
        args = start_args("run-disc")
        args["world"] = {"mcp_url": world.url, "operator_token": TOKEN, "expires_at": "2027-02-01T00:00:00Z"}
        assert tool(p.url, "start_session", args)["accepted"] is True
        out = tool(p.url, "deliver", {"event_id": "e1", "kind": "mail.received", "virtual_now": "2026-01-05T09:00:00Z",
                                      "payload": {"from": "elena", "body": "Tell me about the pilot"}})
        assert out["event_id"] == "e1"
        target = tmp_path / "discovery" / "run-disc.json"
        for _ in range(100):
            if target.exists():
                break
            time.sleep(0.1)
        assert target.exists(), (tmp_path / f"server-{p.port}.log").read_text()[-2000:]
        time.sleep(1.0)                              # any agent work would have reached the world by now
        from opdesk import discovery
        assert world.calls and all(n in discovery.READ_ONLY for n, _ in world.calls)
        c = db(tmp_path)
        assert c.execute("SELECT count(*) FROM inbox WHERE event_id='e1'").fetchone()[0] == 1
        assert c.execute("SELECT count(*) FROM outbox").fetchone()[0] == 0
        assert TOKEN not in target.read_text()
    finally:
        p.kill()


def test_discovery_refuses_a_write_tool_even_if_the_plan_lists_one(env, world, monkeypatch):
    """Second guard: if the planner ever listed a write tool, the call itself is refused and never reaches the world."""
    from opdesk import discovery
    for (r,) in env.c.execute("SELECT run_id FROM sessions WHERE state='open'").fetchall():
        env.c.execute("UPDATE sessions SET state='closed' WHERE run_id=?", (r,))
    env.c.commit()
    run = _session(env, world.url)
    monkeypatch.setattr(discovery, "plan_calls", lambda tools, listed=None: [("crm_create_quote", {})])
    with pytest.raises(PermissionError):
        discovery.run(env.op, run)
    assert "crm_create_quote" not in [n for n, _ in world.calls]


def test_start_session_without_operator_token_is_a_clean_refusal(env):
    """Contract check evidence (26 Dec): world came without operator_token. Answer accepted:false (no tool error),
    open no session, and give the same answer to a repeat."""
    from m1.helpers import start_args
    args = start_args("run-check")
    args["world"] = {"mcp_url": "https://world.invalid/mcp", "expires_at": "2027-02-01T00:00:00Z"}
    for r, in env.c.execute("SELECT run_id FROM sessions WHERE state='open'").fetchall():
        env.c.execute("UPDATE sessions SET state='closed' WHERE run_id=?", (r,))
    env.c.commit()
    first = env.op.call("start_session", args)
    assert first["accepted"] is False and "operator_token" in first["message"]
    assert env.op.call("start_session", args) == first
    assert env.c.execute("SELECT COUNT(*) FROM sessions WHERE run_id='run-check'").fetchone()[0] == 0


def test_status_answer_matches_the_contract_check(env):
    """Contract check evidence (26 Dec): memory_version must be a string; in_flight is left out (format unknown)."""
    out = env.op.call("status", {})
    assert set(out) == {"state", "memory_version"} and isinstance(out["memory_version"], str)
    assert out["state"] in ("working", "idle", "stopped", "restarting")
