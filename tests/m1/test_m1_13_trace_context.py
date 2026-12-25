"""Plan M1 step 5: the trace schema and the Context Manager interface exist now and enforce their rules, so later
milestones cannot add model calls without them."""
import pytest

from .helpers import db, driver, start_args


def test_every_front_door_and_workflow_step_is_traced(tmp_path):
    r = driver(tmp_path, """
from opdesk.server import App
app = App(workers=0)
app.op.call('start_session', %r)
app.op.call('deliver', {'event_id':'e1','kind':'tick','virtual_now':'2026-01-05T09:00:00Z','payload':{}})
app.runner.start('run-1','p1','w1',{}); app.runner.advance('w1')
""" % start_args())
    assert r.returncode == 0, r.stderr
    rows = [dict(x) for x in db(tmp_path).execute("SELECT * FROM trace_steps")]
    assert {x["action"] for x in rows} >= {"open_session", "event_accepted", "node:research", "node:draft", "node:notify", "node:wait"}
    for x in rows:
        for f in ("trigger", "agent", "action", "reason", "model", "context_json", "cost_status"):
            assert x[f] not in (None, ""), (f, x)
        assert x["model"] == "n/a" and x["cost_status"] == "none" and x["cost_usd"] == 0.0
        assert x["real_at"] > 0


def test_trace_rules(tmp_path, monkeypatch):
    monkeypatch.setenv("OPDESK_DATA_DIR", str(tmp_path))
    from opdesk.service import Operator
    from opdesk import trace
    c = Operator(tmp_path).conn
    base = dict(trigger="t", agent="a", action="x", reason="r")
    with pytest.raises(trace.TraceError):
        trace.record(c, **{**base, "reason": ""})
    with pytest.raises(trace.TraceError):
        trace.record(c, **base, cost_usd=0.01)                       # no model, but a cost
    with pytest.raises(trace.TraceError):
        trace.record(c, **base, model="m1")                           # model step without cost status
    with pytest.raises(trace.TraceError):
        trace.record(c, **base, model="m1", cost_status="actual")     # actual without number
    sid = trace.record(c, **base, model="m1", cost_status="unknown", cost_usd=0.5)
    assert c.execute("SELECT cost_usd, cost_status FROM trace_steps WHERE step_id=?", (sid,)).fetchone()[:] == (None, "unknown")
    # Secret-looking text is redacted, never raised (a trace must not be able to undo a stop: review H5)
    for planted in ("sk-or-v1-" + "a" * 40, "whsec_" + "Q" * 20, "Bearer " + "x" * 30, "nvapi-" + "z" * 30):
        sid = trace.record(c, **{**base, "reason": f"r {planted}"}, context={"note": planted}, error=planted)
        row = c.execute("SELECT context_json, reason, error FROM trace_steps WHERE step_id=?", (sid,)).fetchone()
        assert planted not in "".join(row) and "(redacted)" in row["reason"]


def test_context_manager_interface():
    from opdesk.context import ContextOverBudget, ContextRequest, Item, build
    with pytest.raises(ContextOverBudget, match="refusing to guess"):
        build(ContextRequest("outreach", "t", []))
    req = ContextRequest("outreach", "write", [Item("m1", "a" * 400), Item("optout", "do not contact", protected=True),
                                              Item("m2", "b" * 4000)], input_cap_tokens=300, output_reserve_tokens=50)
    pack = build(req)
    assert [m["ref"] for m in pack.manifest] == ["optout", "m1"] and pack.dropped == ["m2"]
    assert pack.token_method == "estimate:chars/4" and pack.tokens <= 250 and len(pack.manifest_hash) == 64
    assert "a" * 400 in pack.text and "do not contact" in pack.text
    with pytest.raises(ContextOverBudget, match="protected"):
        build(ContextRequest("outreach", "t", [Item("rule", "x" * 4000, protected=True)], input_cap_tokens=100))
    same = build(req)
    assert same.manifest_hash == pack.manifest_hash


def test_secret_scan_excuses_only_the_exact_public_example(tmp_path, root):
    import sys
    sys.path.insert(0, str(root))
    from tools import secret_scan
    (tmp_path / "a.py").write_text('S = "whsec_MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSw"\n')
    assert secret_scan.scan(tmp_path)[0] == []
    near_miss = next(iter(secret_scan.PUBLIC_EXAMPLES)).decode()[:-1] + "x"     # built here, only in tmp
    (tmp_path / "b.py").write_text(f'S = "{near_miss}"\n')
    assert [w for _, w in secret_scan.scan(tmp_path)[0]] == ["key-shaped text (webhook_secret)"]


def test_every_graph_invoke_goes_through_the_sync_wrapper(root):
    """D03: all persistent invocations use durability='sync'. Only WorkflowRunner._invoke may call invoke/stream."""
    import re
    hits = []
    for p in (root / "src" / "opdesk").rglob("*.py"):
        for i, line in enumerate(p.read_text().splitlines(), 1):
            if re.search(r"\.(invoke|stream|ainvoke|astream)\(", line):
                hits.append((p.name, line.strip()))
    assert hits == [("workflow.py", 'return self._graph(kind).invoke(value, self._config(tid, token), durability="sync")    # the ONLY invoke path')]


def test_no_managed_cloud_or_deep_agents(root):
    """Notes N11 / decision I-25 (user instruction 25 Dec): local LangGraph only; no Deep Agents, no managed agents."""
    import re
    # Our code must not import them. (langgraph-sdk is in requirements.lock only because langgraph itself depends on
    # it; it is never imported here, which this test checks.)
    for p in (root / "src").rglob("*.py"):
        t = p.read_text().lower()
        assert not re.search(r"deepagents|deep_agents|langgraph_sdk|langgraph[_-]?(cloud|platform)|managed[_-]?agents|"
                             r"langgraph_api|langsmith", t), p
    assert "deepagents" not in (root / "requirements.lock").read_text().lower()
