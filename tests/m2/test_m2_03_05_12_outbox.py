"""M2-03 (credential boundary), M2-05 (restart: no duplicate notice; other prospect progresses; records cannot invent
approval), M2-06 (owner/opt-out/price change after approval or admission prevents stale execution; also the queued and
restart cases of M3-A2), M2-07 (crash after provider success; unknown outcome held), M2-08 (concurrent claims;
notice failure never repeats the primary effect), M2-09 / M2-A2 (budget limits under concurrency; cost classes;
attribution), M2-10 (stop and pause races), M2-11 (pilot terms), M2-12 (trace of every external action)."""
import re, threading, time
from pathlib import Path

import pytest

from m1.helpers import driver
from .conftest import NOW, ROOT

LATER = "2026-01-05T09:00:00+00:00"


def decide(env, p, now=NOW):
    from opdesk import policy
    return policy.decide(env.c, env.reg(), p, now)


def queued(env, aid="a1", person="p1", **kw):
    p = env.proposal(aid, person=person, **kw)
    env.ready(p)
    env.outbox.admit(p, NOW, approval_id=env.apr(p))
    return p


def state(env, key="act:a1"):
    r = env.c.execute("SELECT state, hold_reason FROM outbox WHERE action_key=?", (key,)).fetchone()
    return r["state"], r["hold_reason"]


# ---- the normal path -----------------------------------------------------------------------------------------------
def test_admitted_checked_approved_message_is_sent_once(env):
    queued(env)
    assert env.outbox.dispatch_one(LATER) == "act:a1" and state(env)[0] == "sent"
    assert env.outbox.dispatch_one(LATER) is None and env.sent("p1") == 1
    env.outbox.admit(env.proposal("a1"), NOW, approval_id=env.apr("a1"))             # same action again: same key
    assert env.outbox.dispatch_one(LATER) is None and env.sent("p1") == 1


def test_contact_counts_from_admission(env):
    """Two messages admitted to one person before either is sent cannot both pass the 48 h rule (root fix)."""
    from opdesk.outbox import AdmissionRefused
    queued(env, "a1")
    p2 = env.proposal("a2", body="Second note.")
    d = decide(env, p2)                         # held by policy before anyone could approve it (review 2, N7)
    assert d.outcome == "HOLD" and "R06" in d.rule_ids and any("still queued" in r for r in d.reasons)
    env.check_pass(p2)
    with pytest.raises(AdmissionRefused, match="HOLD"):
        env.outbox.admit(p2, NOW, approval_id=env.apr("a2"))


# ---- M2-06 and M3-A2 (queued / restart cases) -----------------------------------------------------------------------
@pytest.mark.parametrize("change", ["price_removed", "opt_out", "revoked", "rule_changed", "product_paused"])
def test_change_after_admission_holds_the_queued_message(env, change):
    from opdesk import approvals
    from opdesk.db import tx
    queued(env, body="The pilot is $1,200.")
    if change == "price_removed":
        env.edit_product(lambda x: x.update(prices=[{"name": "pilot", "amount_usd": 1500, "currency": "USD", "unit": "pilot"}]))
    elif change == "opt_out":
        with tx(env.c):
            env.c.execute("INSERT INTO people(person_id, opted_out_at_v, updated_at) VALUES ('p1', ?, 0)", (NOW,))
    elif change == "revoked":
        h = env.c.execute("SELECT action_hash FROM approval_requests").fetchone()[0]
        approvals.revoke(env.c, env.op.dir, env.apr("a1"), env.sign(("revoke", env.apr("a1"), h, "no")), "no")
    elif change == "rule_changed":
        env.edit_rules(lambda r: r["params"].update(unanswered_gap_hours=24))
    elif change == "product_paused":
        env.edit_product(lambda x: x.update(status="paused"))
    assert env.outbox.dispatch_one(LATER) == "act:a1"
    st, why = state(env)
    assert st == "held" and env.sent() == 0, why
    assert env.c.execute("SELECT COUNT(*) FROM contact_events WHERE ref='act:a1'").fetchone()[0] == 0   # never left


def test_price_change_while_awaiting_approval(env):
    from opdesk.outbox import AdmissionRefused
    p = env.proposal(body="The pilot is $1,200.")
    env.ready(p)                                                              # checked and approved at $1,200
    env.edit_product(lambda x: x.update(prices=[{"name": "pilot", "amount_usd": 1500, "currency": "USD", "unit": "pilot"}]))
    with pytest.raises(AdmissionRefused, match="NEVER"):
        env.outbox.admit(p, NOW, approval_id=env.apr("a1"))


def test_price_change_while_drafted(env):
    """A draft written at the old price is refused at the gate after the change (drafted stage)."""
    from opdesk import policy
    p = env.proposal(kind="draft_message", body="The pilot is $1,200.")
    assert policy.decide(env.c, env.reg(), p, NOW).outcome == "ACT"
    env.edit_product(lambda x: x.update(prices=[{"name": "pilot", "amount_usd": 1500, "currency": "USD", "unit": "pilot"}]))
    send = env.proposal(body="The pilot is $1,200.")
    assert policy.decide(env.c, env.reg(), send, NOW).outcome == "NEVER"


def test_price_change_then_restart_resumes_without_the_stale_price(env, tmp_path):
    queued(env, body="The pilot is $1,200.")
    env.edit_product(lambda x: x.update(prices=[{"name": "pilot", "amount_usd": 1500, "currency": "USD", "unit": "pilot"}]))
    r = driver(tmp_path, f"""
from opdesk.service import Operator
from opdesk import outbox, registry
op = Operator()
ob = outbox.Outbox(op, lambda: registry.load())
print('KEY', ob.dispatch_one({LATER!r}), op.conn.execute("select state from outbox").fetchone()[0])
""", OPDESK_REGISTRY_DIR=env.regdir)
    assert "KEY act:a1 held" in r.stdout, r.stdout + r.stderr
    assert env.sent() == 0


# ---- M2-07 ---------------------------------------------------------------------------------------------------------
CRASH_SCRIPT = f"""
from opdesk.service import Operator
from opdesk import outbox, registry
outbox.CLAIM_S = 0.2
op = Operator()
outbox.Outbox(op, lambda: registry.load()).dispatch_one({LATER!r})
print('NOT CRASHED')
"""


def test_crash_after_provider_success_reconciles_to_one_effect(env, tmp_path):
    queued(env)
    r = driver(tmp_path, CRASH_SCRIPT, OPDESK_REGISTRY_DIR=env.regdir, OPDESK_CRASH_AT="outbox:after_provider_before_record")
    assert r.returncode == 77, r.stdout + r.stderr
    assert env.sent("p1") == 1 and state(env)[0] == "claimed"
    time.sleep(0.3)
    assert env.outbox.reconcile() == 1 and state(env)[0] == "sent"
    assert env.outbox.dispatch_one(LATER) is None and env.outbox.reconcile() == 0 and env.sent("p1") == 1
    assert env.c.execute("SELECT COUNT(*) FROM trace_steps WHERE action='reconciled_sent'").fetchone()[0] == 1


def test_crash_before_provider_is_held_not_resent(env, tmp_path):
    queued(env)
    r = driver(tmp_path, CRASH_SCRIPT, OPDESK_REGISTRY_DIR=env.regdir, OPDESK_CRASH_AT="outbox:before_provider")
    assert r.returncode == 77
    time.sleep(0.3)
    env.outbox.reconcile()
    assert state(env)[0] == "held" and env.sent() == 0
    assert env.outbox.dispatch_one(LATER) is None


def test_unclear_provider_result_is_held(env):
    queued(env)
    env.outbox.adapters["sandbox-mail"].fail_next = 1
    env.outbox.dispatch_one(LATER)
    assert state(env)[0] == "unknown"
    env.outbox.reconcile()
    assert state(env)[0] == "held" and env.sent() == 0
    assert env.outbox.dispatch_one(LATER) is None and env.sent() == 0


def test_live_adapter_needs_the_live_write_gate(env):
    from opdesk import outbox
    env.m.setitem(outbox.ADAPTER_FOR_KIND, "send_message", "world-mail")    # a live route for this kind
    env.outbox.adapters["world-mail"] = env.outbox.adapters["sandbox-mail"]
    queued(env)
    env.outbox.dispatch_one(LATER)
    st, why = state(env)
    assert st == "held" and "live world write refused" in why and env.sent() == 0


# ---- M2-08 ---------------------------------------------------------------------------------------------------------
def test_concurrent_dispatchers_send_once(env):
    from opdesk import outbox
    for i in range(5):
        queued(env, f"a{i}", person=f"p{i}")
    errs = []

    def worker():
        try:
            ob = outbox.Outbox(env.op, env.outbox.reg_loader, env.outbox.adapters)
            while ob.dispatch_one(LATER):
                pass
        except Exception as e:     # noqa: BLE001
            errs.append(repr(e))
    ts = [threading.Thread(target=worker) for _ in range(8)]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    assert not errs and env.sent() == 5
    assert [r[0] for r in env.c.execute("SELECT attempts FROM outbox ORDER BY action_key")] == [1] * 5


def test_failed_tell_notice_never_repeats_the_primary_effect(env):
    from opdesk.outbox import SandboxOwnerInbox
    p = env.proposal("h1", kind="handoff_to_owner", body="Team p1 wants a call; handing over.")
    env.check_pass(p)
    env.outbox.admit(p, NOW)
    owner_box = env.outbox.adapters["sandbox-owner"]
    assert env.outbox.dispatch_one(LATER) == "act:h1"
    owner_box.fail_next = 1
    assert env.outbox.dispatch_one(LATER) == "tell:h1"
    assert state(env, "tell:h1")[0] == "unknown"
    env.outbox.reconcile()
    assert state(env, "act:h1")[0] == "sent" and state(env, "tell:h1")[0] == "held"
    assert owner_box.count() == 1 and env.outbox.dispatch_one(LATER) is None


def test_tell_notice_waits_for_its_action(env):
    p = env.proposal("h1", kind="handoff_to_owner", body="Handing over.")
    env.check_pass(p)
    env.outbox.admit(p, NOW)
    env.c.execute("UPDATE outbox SET created_at = created_at + 100 WHERE action_key='act:h1'")   # tell is older now
    assert env.outbox.dispatch_one(LATER) == "act:h1"                       # the action still goes first
    assert env.outbox.dispatch_one(LATER) == "tell:h1"


# ---- M2-05 ---------------------------------------------------------------------------------------------------------
def test_approval_notice_once_across_reexecution(env):
    from opdesk import approvals, checker, policy
    from opdesk.db import tx
    from .conftest import ScriptedClient
    p = env.proposal()
    reg = env.reg()
    with tx(env.c):
        aid = approvals.create(env.c, reg, p, NOW, "send note", "sent", "not sent")
    for _ in range(3):                                   # the step re-runs (restart, parent graph re-execution, N39)
        n = approvals.notice_proposal(env.c, aid, NOW)
        checker.check(env.c, env.reg(), n, [ScriptedClient(['{"verdict":"pass","reasons":[]}'])])
        env.outbox.admit(n, NOW)
        while env.outbox.dispatch_one(LATER):
            pass
    assert env.outbox.adapters["sandbox-owner"].count() == 1


def test_other_prospect_progresses_while_one_awaits_approval(env):
    from opdesk.outbox import AdmissionRefused
    waiting = env.proposal("a1")
    env.check_pass(waiting)
    with pytest.raises(AdmissionRefused, match="no approval request"):
        env.outbox.admit(waiting, NOW)
    queued(env, "a2", person="p2")
    assert env.outbox.dispatch_one(LATER) == "act:a2" and env.sent("p2") == 1


def test_a_record_cannot_invent_an_approval(env):
    from opdesk import approvals, policy
    from opdesk.db import tx
    p = env.proposal()
    env.check_pass(p)
    reg = env.reg()
    with tx(env.c):
        aid = approvals.create(env.c, reg, p, NOW, "s", "y", "n")
        env.c.execute("UPDATE approval_requests SET state='approved', decided_by='owner', decision_nonce='forged'")
    ok, why = approvals.authorized(env.c, aid, p.action_id, p.payload_hash, NOW, decide(env, p))
    assert not ok and "verified owner decision" in why


# ---- M2-09 / M2-A2 -------------------------------------------------------------------------------------------------
def test_concurrent_reservations_cannot_pass_the_limit(env):
    from opdesk import budget, db
    budget.set_limit(env.c, env.op.dir, "models", 1.0, "owner", "test only",
                     env.sign(("budget_limit", "models", repr(1.0), "test only")))
    ok, errs = [], []

    def worker(i):
        c = db.connect(env.op.db_path)
        try:
            ok.append(budget.reserve(c, scope="models", purpose="t", model="m", cost_class="actual", agent="research",
                                     price_source="test price", reserved_usd=0.1, prospect_id=f"t{i % 3}"))
        except budget.BudgetRefused:
            errs.append(i)
        finally:
            c.close()
    ts = [threading.Thread(target=worker, args=(i,)) for i in range(25)]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    assert len(ok) == 10 and len(errs) == 15
    assert abs(budget.committed(env.c, "models") - 1.0) < 1e-9


def test_cost_classes_and_no_invented_dollars(env):
    from opdesk import budget
    with pytest.raises(budget.BudgetRefused, match="no authorized spending limit"):
        budget.reserve(env.c, scope="models", purpose="t", model="paid", cost_class="actual", agent="a",
                       price_source="list price", reserved_usd=0.01)
    with pytest.raises(budget.BudgetRefused, match="cannot be bounded"):
        budget.reserve(env.c, scope="models", purpose="t", model="x", cost_class="unknown", agent="a", price_source="?")
    f = budget.reserve(env.c, scope="models", purpose="t", model="m:free", cost_class="free", agent="checker",
                       price_source="free route", prospect_id="t1", virtual_day="2026-01-05")
    s = budget.reserve(env.c, scope="models", purpose="t", model="codex", cost_class="subscription", agent="lead",
                       price_source="subscription", prospect_id="t1", virtual_day="2026-01-05")
    budget.settle(env.c, f, 0.0); budget.settle(env.c, s, 5.0)                 # a figure for subscription is dropped
    budget.set_limit(env.c, env.op.dir, "models", 0.05, "owner", "test only",
                     env.sign(("budget_limit", "models", repr(0.05), "test only")))
    a = budget.reserve(env.c, scope="models", purpose="t", model="paid", cost_class="actual", agent="research",
                       price_source="list", reserved_usd=0.03, prospect_id="t2", virtual_day="2026-01-06")
    budget.settle(env.c, a, None)                                               # could not read the charge
    assert env.c.execute("SELECT state FROM budget_reservations WHERE res_id=?", (a,)).fetchone()[0] == "unknown"
    with pytest.raises(budget.BudgetRefused):                                    # unknown keeps counting
        budget.reserve(env.c, scope="models", purpose="t", model="paid", cost_class="actual", agent="research",
                       price_source="list", reserved_usd=0.03)
    by_p = budget.report(env.c, "prospect_id")
    assert by_p["t1"]["free"] == {"calls": 1, "known_usd": 0.0, "unknown_calls": 0}
    assert by_p["t1"]["subscription"] == {"calls": 1, "known_usd": None, "unknown_calls": 0}     # no invented 0
    assert by_p["t2"]["actual"] == {"calls": 1, "known_usd": 0.0, "unknown_calls": 1}
    assert set(budget.report(env.c, "virtual_day")) == {"2026-01-05", "2026-01-06"}
    assert set(budget.report(env.c, "agent")) == {"checker", "lead", "research"}
    sub = env.c.execute("SELECT actual_usd FROM budget_reservations WHERE res_id=?", (s,)).fetchone()[0]
    assert sub is None


def test_trace_cost_classes(env):
    from opdesk import trace
    base = dict(trigger="t", agent="a", action="x", reason="r", model="m")
    with pytest.raises(trace.TraceError):
        trace.record(env.c, **base, cost_class="free", cost_usd=0.2)
    with pytest.raises(trace.TraceError):
        trace.record(env.c, **base, cost_class="free", cost_status="estimated")
    with pytest.raises(trace.TraceError):
        trace.record(env.c, **base, cost_class="bogus")
    sid = trace.record(env.c, **base, cost_class="subscription", cost_usd=3.0)
    assert tuple(env.c.execute("SELECT cost_usd, cost_status, cost_class FROM trace_steps WHERE step_id=?",
                               (sid,)).fetchone()) == (None, "unknown", "subscription")


# ---- M2-10 ---------------------------------------------------------------------------------------------------------
def test_stop_cancels_queued_and_survives_restart(env, tmp_path):
    from opdesk.outbox import AdmissionRefused
    queued(env)
    t0 = time.monotonic()
    env.op.call("stop", {"run_id": env.run, "stop_id": "s1", "reason": "kill"})
    assert time.monotonic() - t0 < 15
    assert state(env)[0] == "cancelled" and env.outbox.dispatch_one(LATER) is None and env.sent() == 0
    assert env.c.execute("SELECT COUNT(*) FROM contact_events WHERE ref='act:a1'").fetchone()[0] == 0
    r = driver(tmp_path, f"""
from opdesk.service import Operator
from opdesk import outbox, registry, policy
op = Operator()
ob = outbox.Outbox(op, lambda: registry.load())
p = policy.Proposal(action_id='a9', agent='lead', kind='handoff_to_owner', payload={{'to':'owner','body':'x'}}, run_id={env.run!r})
try:
    ob.admit(p, {NOW!r}); print('ADMITTED')
except outbox.AdmissionRefused as e:
    print('REFUSED', e)
""", OPDESK_REGISTRY_DIR=env.regdir)
    assert "REFUSED HOLD" in r.stdout and "run is stopped" in r.stdout, r.stdout + r.stderr


def test_stop_landing_between_claim_and_call_is_not_sent(env, monkeypatch):
    from opdesk import outbox
    queued(env)
    real = outbox.Outbox._verify

    def verify_then_stop(self, c, row, now_v):
        out = real(self, c, row, now_v)
        c.execute("UPDATE sessions SET state='stopped' WHERE run_id=?", (env.run,))   # the stop commits with the claim
        return out
    monkeypatch.setattr(outbox.Outbox, "_verify", verify_then_stop)
    env.outbox.dispatch_one(LATER)
    assert state(env)[0] == "cancelled" and env.sent() == 0


def test_pause_keeps_the_queue_and_resume_rechecks(env):
    from opdesk import controls
    queued(env, body="The pilot is $1,200.")
    controls.pause(env.c, env.op.dir, "hold all", env.sign(("control", "paused", "1", "hold all")))
    assert env.outbox.dispatch_one(LATER) is None and state(env)[0] == "queued" and env.sent() == 0
    with pytest.raises(controls.ControlError, match="already used"):
        controls.pause(env.c, env.op.dir, "hold all", _reuse(env))           # the same proof again
    env.edit_product(lambda x: x.update(prices=[{"name": "pilot", "amount_usd": 1500, "currency": "USD", "unit": "pilot"}]))     # changed while paused
    controls.resume(env.c, env.op.dir, "go", env.sign(("control", "paused", "0", "go")))
    env.outbox.dispatch_one(LATER)
    assert state(env)[0] == "held" and env.sent() == 0                       # the resumed message uses no stale price


def _reuse(env):
    nonce = env.c.execute("SELECT nonce FROM owner_control_log ORDER BY id DESC LIMIT 1").fetchone()[0]
    from opdesk import owner
    return owner.sign(env.op.dir, ("control", "paused", "1", "hold all"), nonce=nonce)


def test_unauthorized_pause_is_refused(env):
    from opdesk import controls, owner
    with pytest.raises(owner.OwnerAuthError):
        controls.pause(env.c, env.op.dir, "x", {"nonce": "n", "mac": "0" * 64})
    assert not controls.paused(env.c)


# ---- M2-11 ---------------------------------------------------------------------------------------------------------
def test_pilot_terms(env):
    from opdesk import policy
    from opdesk.db import tx
    d = lambda **kw: policy.decide(env.c, env.reg(), env.proposal(**kw), NOW)
    assert d(kind="pilot_order").outcome == "WAIT"
    with tx(env.c):
        env.c.execute("INSERT INTO pilots(pilot_id, run_id, prospect_id, product_id, state, created_at) VALUES"
                      " ('pl1', ?, 'team-x', 'delivery-harness', 'active', 0)", (env.run,))
    r = d(kind="pilot_order")
    assert r.outcome == "HOLD" and "capacity" in r.reasons[0]                   # one pilot at a time
    third = {"pilot_id": "pl1", "change_number": 3}
    assert d(body="We will add that change too.", pilot=third).outcome == "NEVER"      # no scope expansion
    assert d(kind="pilot_scope_confirm", pilot=third, body="Team x asks for a third change.").outcome == "WAIT"
    assert d(body="A third change is $350.").outcome == "NEVER"                         # no $350 quote
    assert d(pilot={"pilot_id": "pl1", "change_number": 2}).outcome == "WAIT"


# ---- M2-12 ---------------------------------------------------------------------------------------------------------
def test_every_external_action_is_traced(env):
    queued(env)
    env.outbox.dispatch_one(LATER)
    rows = env.c.execute("SELECT * FROM trace_steps WHERE action_id='a1' ORDER BY step_id").fetchall()
    acts = [r["action"] for r in rows]
    assert "admitted" in acts and "effect_sent" in acts and any(a.startswith("check_") for a in acts)
    for r in rows:
        assert r["trigger"] and r["agent"] and r["action"] and r["reason"] and r["context_json"]
        assert r["model"] and r["cost_status"]
    adm = next(r for r in rows if r["action"] == "admitted")
    assert adm["policy_version"] == env.reg().version and adm["prospect_id"] == "team-p1"


def test_refusals_are_traced_too(env):
    from opdesk.outbox import AdmissionRefused
    with pytest.raises(AdmissionRefused):
        env.outbox.admit(env.proposal(body="$9"), NOW)
    r = env.c.execute("SELECT action, reason FROM trace_steps WHERE action='final_refused'").fetchone()
    assert r and "is not a price the owner approved" in r["reason"]


# ---- M2-03 ---------------------------------------------------------------------------------------------------------
def test_only_the_executor_sends_and_only_clients_read_keys():
    src = ROOT / "src" / "opdesk"
    senders, key_readers = [], []
    for f in src.rglob("*.py"):
        t = f.read_text()
        if re.search(r"\.send\(\s*(row|idem|key)", t) and f.name != "outbox.py":
            senders.append(f.name)
        if re.search(r"(OPENROUTER|GEMINI|NVIDIA)_API_KEY|GITHUB_BOT_TOKEN|SIMHOURS_RELAY_KEY", t):
            key_readers.append(f.name)
    assert senders == []
    assert set(key_readers) <= {"checker.py", "redact.py", "relay.py", "server.py"}, key_readers


def test_sandbox_files_stay_in_the_data_folder(env):
    from opdesk import paths
    from opdesk.outbox import SandboxMail
    sm = SandboxMail(env.op.dir)
    assert str(sm.path).startswith(str(env.op.dir)) and paths.check(sm.path)
