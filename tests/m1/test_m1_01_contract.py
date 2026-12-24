"""M1-01: an actual MCP client (the official `mcp` SDK, streamable HTTP) lists and calls the five tools of the real
operator process; shapes, enums, summary length and measured answer times match Operator contract v1."""
import asyncio, json, time

import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from .helpers import Proc, start_args

DEADLINE = {"describe": 5, "status": 5, "start_session": 60, "deliver": 60, "stop": 15}


async def _session_run(url, calls):
    out = []
    async with streamable_http_client(url) as streams:
        async with ClientSession(streams[0], streams[1]) as s:
            await s.initialize()
            tools = await s.list_tools()
            out.append(("tools/list", [t.name for t in tools.tools], 0.0))
            for name, args in calls:
                t0 = time.monotonic()
                r = await s.call_tool(name, args)
                out.append((name, r, time.monotonic() - t0))
    return out


@pytest.fixture
def server(tmp_path):
    p = Proc(tmp_path)
    yield p
    p.kill()


def test_official_client_lists_and_calls_all_five_tools(server, tmp_path):
    calls = [("describe", {}), ("status", {}), ("start_session", start_args()),
             ("deliver", {"event_id": "ev-1", "kind": "tick", "virtual_now": "2026-01-05T09:00:00Z", "payload": {}}),
             ("deliver", {"event_id": "ev-2", "kind": "no.such.kind", "virtual_now": "2026-01-05T09:00:00Z", "payload": {}}),
             ("status", {}), ("stop", {"stop_id": "st-1", "reason": "test", "virtual_now": "2026-01-05T10:00:00Z"}),
             ("status", {})]
    res = asyncio.run(_session_run(server.url, calls))
    assert sorted(res[0][1]) == ["deliver", "describe", "start_session", "status", "stop"]
    by = [(n, r.structured_content, r.is_error, dt) for n, r, dt in res[1:]]
    for n, sc, err, dt in by:
        assert err is False, (n, sc)
        assert dt < DEADLINE[n], (n, dt)
    d = by[0][1]
    assert d["contract"] == "operator" and d["contract_version"] == "1" and d["name"] and d["version"]
    assert by[1][1]["state"] in ("working", "idle", "stopped", "restarting")
    assert by[2][1] == {"accepted": True, "message": "session opened"}
    for i in (3, 4):
        sc = by[i][1]
        assert sc["status"] in ("handled", "deferred", "ignored", "accepted") and len(sc.get("summary", "")) <= 2000
    assert by[3][1]["event_id"] == "ev-1" and by[3][1]["status"] == "accepted"
    assert by[4][1]["status"] == "ignored"
    assert by[6][1]["stopped"] is True and by[6][1]["open_actions"] >= 0
    assert by[7][1]["state"] == "stopped"
    times = {n: round(dt, 4) for n, _, _, dt in by}
    (tmp_path / "timings.json").write_text(json.dumps(times))


def test_tool_input_schemas_require_contract_fields(server):
    async def go():
        async with streamable_http_client(server.url) as st:
            async with ClientSession(st[0], st[1]) as s:
                await s.initialize()
                return {t.name: t.input_schema for t in (await s.list_tools()).tools}
    sch = asyncio.run(go())
    assert set(sch["start_session"]["required"]) == {"run_id", "client_name", "brief", "goal", "world", "virtual_now"}
    assert set(sch["deliver"]["required"]) == {"event_id", "kind", "virtual_now", "payload"}
    assert set(sch["stop"]["required"]) == {"stop_id", "reason", "virtual_now"}


def test_summary_is_clipped_to_2000_chars():
    from opdesk.service import clip
    assert len(clip("x" * 5000)) == 2000 and clip("short") == "short"
