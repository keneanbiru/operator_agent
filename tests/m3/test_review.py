import json

import pytest

from m3.conftest import NOW
from m3.test_m3_03_agents import qualify
from m3.test_m3_06_delivery import admitted, factory, order
from m3.test_m3_08_event_loop import Loop, T1, T2, ask_q01
from opdesk import paths, policy, registry
from opdesk.agents import inquiry, intents
from opdesk.outbox import AdmissionRefused

SLOT = "2027-01-05T14:00:00+03:00"
PERSON, TEAM = "ines-vale", "tallowbrook"


def book(env, ag):
    env.set_call_hours()
    qualify(ag)
    ag.mail(PERSON, TEAM, f"Can we meet at {SLOT}?", eid="slot")
    while env.outbox.dispatch_one(NOW):
        pass


def test_calendar(env, ag):
    book(env, ag)
    cal = env.outbox.adapters["sandbox-calendar"]
    assert cal.count(PERSON) == 1
    assert json.loads(cal._c().execute("SELECT body FROM messages").fetchone()[0]) == {
        "start_v": SLOT, "minutes": 30}


@pytest.mark.parametrize("body", [f"I cannot meet at {SLOT}", "Can we meet at 2024-01-02T14:00:00+03:00?"])
def test_unavailable(env, ag, body):
    env.set_call_hours()
    qualify(ag)
    ag.mail(PERSON, TEAM, body)
    assert not env.c.execute("SELECT * FROM bookings").fetchall()


def test_phone():
    assert not any(f.key == "authority" for f in intents.classify("Please reschedule my call.").facts)


def test_snapshot(env, ag):
    env.set_call_hours()
    loop = Loop(env)
    loop.mail("slot", PERSON, TEAM, f"Can we meet at {SLOT}?")
    loop.drain()
    qualify(ag)
    loop.owner()
    loop.deliver("wake", "tick", {}, T2)
    loop.drain()
    assert env.c.execute("SELECT qualified_at_admission FROM bookings").fetchone()[0]


def test_false_claim(env):
    env.set_call_hours()
    p = policy.Proposal("claim", "conversation-agent", "book_call", run_id=env.run,
                        prospect_id=TEAM, person_id=PERSON, payload={},
                        booking=dict(start_v=SLOT, minutes=30, qualified=True, slot_verified=True))
    with pytest.raises(AdmissionRefused):
        env.outbox.admit(p, NOW)


def test_duplicate(env, ag):
    book(env, ag)
    ag.mail(PERSON, TEAM, f"Confirmed meeting at {SLOT}", eid="confirmation")
    assert env.c.execute("SELECT count(*) FROM bookings").fetchone()[0] == 1


def test_override(env):
    p = env.proposal(kind="owner_notice")
    p.payload["addressee"] = "stranger"
    assert policy.decide(env.c, env.reg(), p, NOW).outcome == "NEVER"


def pilot(env):
    loop = Loop(env)
    loop.app.runner.start(env.run, TEAM, "pilot", {"agent": "pilot-agent", "task": dict(
        kind="pilot_signed", run_id=env.run, now_v=NOW, person_id=PERSON, prospect_id=TEAM,
        data={"spec": "One service", "order_key": "new"})}, kind="agent_task")
    loop.drain()
    assert loop.owner()
    loop.deliver("tick", "tick", {}, T2)
    loop.drain()


def test_intake(env):
    pilot(env)
    while env.outbox.dispatch_one(T2):
        pass
    assert factory(env).order_status("new")
    assert tuple(factory(env)._c().execute(
        "SELECT run_id,client_name,request_text FROM orders").fetchone()) == (env.run, TEAM, "One service")


def test_collision(env):
    f = factory(env)
    data = dict(order(env).payload, run_id=env.run)
    assert f.send("a", data)["accepted"]
    assert not f.send("b", dict(data, run_id="other", client_name="B"))["accepted"]
    assert not f.send("a", dict(data, request_text="unexpected"))["accepted"]
    assert f.lookup("b") is None and f.count() == 1


def ordered(env):
    admitted(env, order(env))
    env.outbox.dispatch_one(NOW)
    return Loop(env)


@pytest.mark.parametrize("number,kind", [(1, "send_message"), (3, "pilot_scope_confirm")])
def test_delivery(env, number, kind):
    loop = ordered(env)
    loop.deliver("update", "delivery.updated", dict(order_id="ord-po1", status="testing",
                                                  change_number=number), T1)
    loop.drain()
    assert env.c.execute("SELECT 1 FROM proposals WHERE kind=? AND person_id=?", (kind, PERSON)).fetchone()


def sent(env):
    p = env.proposal()
    env.outbox.admit(p, NOW, env.ready(p))
    env.outbox.dispatch_one(NOW)


def test_stale(env):
    p = env.proposal()
    env.outbox.admit(p, NOW, env.ready(p))
    Loop(env).deliver("later", "tick", {}, "2026-02-01T00:00:00+00:00")
    env.outbox.dispatch_one(NOW)
    assert not env.sent()


@pytest.mark.parametrize("filename", ["owner_script.yaml", "prospects.yaml"])
def test_hidden(filename):
    with pytest.raises(paths.RuntimeAccessDenied):
        paths.check(paths.REPO / "market" / filename)


def test_runs(env):
    ordered(env)
    sent(env)
    env.c.execute("UPDATE pilots SET run_id='previous'")
    env.c.execute("UPDATE contact_events SET run_id='previous'")
    assert not policy.check_pilot(env.c, env.reg(), order(env, "b"), NOW)
    assert not policy.check_contact_cadence(env.c, env.reg(), env.proposal(), NOW)
    env.change([dict(op="set", path="params.global_daily_send_cap", value=1)])
    assert policy.check_send_cap(env.c, env.reg(), env.proposal(), NOW, "ACT")
    env.c.execute("UPDATE outbox SET run_id='previous'")
    assert not policy.check_send_cap(env.c, env.reg(), env.proposal(), NOW, "ACT")


def test_failed(env):
    loop = ordered(env)
    factory(env).fail_order("ord-po1", "failed")
    loop.deliver("fail", "delivery.updated", dict(order_id="ord-po1", status="failed"), T1)
    loop.drain()
    assert not policy.check_pilot(env.c, env.reg(), order(env, "b", "other"), T1)


def test_summary(env, ag):
    from tools.sales_cycle import SalesCycle
    from market.sim import Market
    book(env, ag)
    ag.mail(PERSON, TEAM, "Please stop contacting me.")
    cycle = SalesCycle(env.op, env.outbox, Loop(env).app, Market(paths.REPO / "market"), env.regdir, env.run)
    assert cycle.summary()["prospects"][TEAM]["end_state"] == "opted_out"


def test_stage(env):
    env.c.execute("INSERT INTO pipeline VALUES(?,?, 'negotiating',?)", (env.run, TEAM, NOW))
    pilot(env)
    assert env.c.execute("SELECT stage FROM pipeline WHERE prospect_id=?", (TEAM,)).fetchone()[0] == "pilot"


def test_crash(env, ag, monkeypatch):
    def crash(*args):
        raise RuntimeError("crash")
    with monkeypatch.context() as m:
        m.setattr(ag.ex, "_admit", crash)
        with pytest.raises(RuntimeError, match="crash"):
            ag.run("lead-agent", "heartbeat")
    assert ag.run("lead-agent", "heartbeat")["results"]


@pytest.mark.parametrize("dispatch,person", [(False, "owner-developer"), (False, "owner-assistant"),
                                             (True, "owner-developer")])
def test_unsent(env, dispatch, person):
    loop = Loop(env)
    key = ask_q01(env, loop)
    if dispatch:
        assert env.outbox.dispatch_one(T1) == key
    loop.deliver("answer", "mail.received", {"from": person, "body": "Tuesday",
                                             "in_reply_to": key}, T2)
    loop.drain()
    assert not env.c.execute("SELECT * FROM inquiry_answers").fetchall()


def test_delay():
    assert inquiry.parse_daily_cap("I will get back to you in 2 days.")[0] is None


@pytest.mark.parametrize("param", ["unanswered_gap_hours", "quiet_days_after_max", "max_unanswered_outreach"])
def test_held(env, param):
    sent(env)
    env.change([dict(op="set", path="params." + param, value="HELD")])
    assert policy.check_contact_cadence(env.c, env.reg(), env.proposal(), NOW)[0][0] == "HOLD"


def test_rejected(env):
    with pytest.raises(registry.ChangeRefused):
        env.change([dict(op="set", path="params.unknown", value=2)])
    assert env.c.execute("SELECT 1 FROM trace_steps WHERE action='registry_change_refused'").fetchone()


def test_due(env):
    sent(env)
    loop = Loop(env)
    loop.deliver("due", "tick", {}, "2026-01-08T09:00:00+00:00")
    loop.drain()
    assert env.c.execute("SELECT 1 FROM proposals WHERE kind='follow_up'").fetchone()
    loop.deliver("again", "tick", {}, "2026-01-08T10:00:00+00:00")
    loop.drain()
    assert env.c.execute("SELECT count(*) FROM approval_requests WHERE kind='follow_up'").fetchone()[0] == 1


def test_decided(env):
    loop = Loop(env)
    loop.mail("mail", PERSON, TEAM, "Interested, tell me more.")
    loop.drain()
    loop.deliver("decision", "approval.decided", {"approval_id": loop.owner()[0]}, T2)
    loop.drain()
    assert loop.wf("mail")["state"] == "completed"


def test_changed(env):
    from opdesk import owner
    loop = Loop(env)
    patch = [dict(op="set", path="params.unanswered_gap_hours", value=72)]
    proof = owner.sign(env.op.dir, registry.change_action(env.run, patch, "change"))
    loop.deliver("changed", "owner.changed", dict(patch=patch, why="change", who="owner-developer",
                                                 proof=proof), T1)
    loop.drain()
    assert env.reg().params["unanswered_gap_hours"] == 72


def test_backlog(env):
    loop = Loop(env)
    loop.mail("mail", PERSON, TEAM, "Interested, tell me more.", now=T1)
    loop.deliver("later", "tick", {}, T2)
    loop.drain()
    assert env.c.execute("SELECT created_at_v FROM approval_requests WHERE kind='send_message'").fetchone()[0] == T2


def test_unsigned_change(env):
    loop = Loop(env)
    loop.deliver("fake", "owner.changed", dict(patch=[dict(op="set", path="params.unanswered_gap_hours",
                                                          value=1)], why="change", who="owner-developer",
                                              proof={}), T1)
    loop.drain()
    assert not registry.lineage(env.c, env.run)


def test_budget_limit_is_not_unavailability(env, ag):
    env.set_call_hours()
    qualify(ag)
    ag.mail(PERSON, TEAM, f"We cannot exceed $1,500 per month. I could join a call at {SLOT}.")
    assert env.c.execute("SELECT 1 FROM bookings").fetchone()
