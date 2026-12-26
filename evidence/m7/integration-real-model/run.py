"""Local real-model run of the M0-M6 integration against the fake practice world (no Sim Hours)."""
import json, os, sys, time, tempfile
REPO = os.path.expanduser("~/trp2-week3-operator-int")
sys.path[:0] = [REPO + "/src", REPO + "/tests"]
data = tempfile.mkdtemp(prefix="realmodel-", dir=os.path.dirname(__file__))
os.environ.update(OPDESK_DATA_DIR=data, OPDESK_WORLD_AGENTS="1", OPDESK_MODE="SIM_HOURS", OPDESK_SETTLE_S="0")
from opdesk import mode
os.environ["OPDESK_LIVE_WRITES"] = mode.LIVE_APPROVAL_VALUE
from opdesk import world_agents, live_ai, checker, campaign, registry
from opdesk.agents import interpreter
from m7.test_live_desk import EV, FakeWorld
world = FakeWorld()
app = world_agents.make_app(workers=1, brain=live_ai.default_brain(), checker_clients=checker.default_clients(),
                            interpreter_client=None, desk_client_factory=lambda run: world)
op, rt = app.op, app.world
start = dict(EV["01a2af4b-6844-7733-bf7e-7b3ea898b929"]["payload"])
start["world"] = {"mcp_url": "http://127.0.0.1:9/mcp", "operator_token": "tok-test-123", "expires_at": "2027-01-01T00:00:00Z"}
op.call("start_session", start); run = start["run_id"]
now = EV["01a2af4b-6844-7733-bf7e-7b3ea898b929"]["virtual_now"]
def settle():
    for _ in range(30):
        n = 0
        while app.workers.run_one(): n += 1
        while app.runner.outbox.dispatch_one(now): n += 1
        if run in rt._reg_dirs:          # what the server's watcher does each second (option B)
            b = op.conn.execute("SELECT COUNT(*) FROM workflows").fetchone()[0]
            world_agents.inject_answers(app, run); world_agents.apply_owner_answers(app, run)
            n += op.conn.execute("SELECT COUNT(*) FROM workflows").fetchone()[0] - b
        if not n: return
timing = {}
t = time.monotonic(); rt.prepare(run); timing["setup (world reads, rules, inquiry)"] = time.monotonic() - t
t = time.monotonic()
for _ in range(3):
    campaign.plan(app.runner, run, registry.current(op.conn, run, rt.reg_loader()), app.runner._virtual_now(run)); settle()
timing["opening: research + 3 first contacts"] = time.monotonic() - t
EV["rule-only"] = {"event_id": "rule-only", "kind": "owner.changed", "virtual_now": EV["p-owner-change"]["virtual_now"],
                   "payload": {"effective_day": 4, "new_rule": "From today, do not offer any discount to a prospect "
                                                                "without my review."}}
for eid in ("p1-mail", "p2-optout", "p3-airgap", "p-owner-change", "rule-only", "p-tick"):
    e = EV[eid]; now = e["virtual_now"]; t = time.monotonic()
    op.call("deliver", {"event_id": e["event_id"], "kind": e["kind"], "virtual_now": now, "payload": e["payload"]})
    settle(); timing[eid] = time.monotonic() - t
eff = [(tl, {k: v for k, v in a.items() if k != "idempotency_key"}) for tl, a in world.effects()]
models = op.conn.execute("SELECT agent, action, model, json_extract(context_json,'$.latency_s') FROM trace_steps "
                         "WHERE action LIKE 'interpret_%' OR action LIKE 'check_%' OR action LIKE 'model_%' ORDER BY step_id").fetchall()
out = {"timing_s": {k: round(v, 1) for k, v in timing.items()}, "world_effects": eff,
       "model_calls": [list(r) for r in models],
       "model_traces": [list(r) for r in op.conn.execute("SELECT agent, action, substr(reason,1,160) FROM trace_steps WHERE action LIKE 'model_%' OR action LIKE 'interpret_%' OR action LIKE 'check_%' OR action='email_drafted' ORDER BY step_id")],
       "outbox": [list(r) for r in op.conn.execute("SELECT kind, state, hold_reason FROM outbox")],
       "budget_by_agent": [list(r) for r in op.conn.execute("SELECT agent, purpose, model, cost_class, count(*) FROM budget_reservations GROUP BY 1,2,3,4")],
       "model_steps": [list(r) for r in op.conn.execute("SELECT agent, action, model, json_extract(context_json,'$.latency_s'), json_extract(context_json,'$.input_estimate'), json_extract(context_json,'$.input_cap') FROM trace_steps WHERE action LIKE 'model_%' AND model!='n/a'")],
       "lessons": [list(r) for r in op.conn.execute("SELECT key, value, evidence FROM memory_records WHERE subject='writer'")],
       "registry_changes": [list(r) for r in op.conn.execute("SELECT change_id, substr(patch_json,1,300), substr(why,1,300) FROM registry_changes")],
       "jobs_failed": [list(r) for r in op.conn.execute("SELECT ref, last_error FROM jobs WHERE state='failed'")],
       "goals": [list(r) for r in op.conn.execute("SELECT goal_id, state FROM goals")],
       "forecasts": [list(r) for r in op.conn.execute("SELECT subject, prediction, outcome FROM forecasts")],
       "inquiries": [list(r) for r in op.conn.execute("SELECT question_id, status, asked_person, parsed_json FROM inquiries")],
       "business_memory": [list(r) for r in op.conn.execute("SELECT subject, substr(value,1,200), evidence FROM memory_records WHERE scope='business'")],
       "asks": [list(r) for r in op.conn.execute("SELECT substr(args_json,1,300), state FROM live_writes WHERE tool='ask_person'")],
       "rule_reads": [list(r) for r in op.conn.execute("SELECT substr(reason,1,400) FROM trace_steps WHERE action='owner_rule_held'")]}
print(json.dumps(out, indent=1, default=str))
