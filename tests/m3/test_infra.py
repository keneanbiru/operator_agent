"""Regression windows from the M3 infrastructure recheck."""
import pytest

from m3.conftest import NOW
from m3.test_review import (Loop, PERSON, TEAM, SLOT, T1, T2, admitted, ask_q01, book,
                            factory, order, ordered, sent)
from opdesk import checker, controls, faults, jobs, paths, policy, registry
from opdesk.outbox import AdmissionRefused

DUE = "2026-01-08T09:00:00+00:00"


def test_key(env):
    key = env.op.dir / "owner" / "owner.key"
    alias = env.op.dir / "alias"
    alias.symlink_to(key)
    for path in (alias, key, paths.REPO / "data/owner/owner.key"):
        with pytest.raises(paths.RuntimeAccessDenied):
            paths.check(path)


@pytest.mark.parametrize("state", ["unknown", "held"])
def test_unresolved(env, state):
    sent(env)
    env.c.execute("UPDATE outbox SET run_id='old',state=?,hold_reason='uncertain: timeout'", (state,))
    assert policy.check_unresolved(env.c, env.reg(), env.proposal("next"), DUE)


def appointment(env, person, slot):
    return policy.Proposal("second", "conversation-agent", "book_call", run_id=env.run,
                           prospect_id=TEAM, person_id=person, payload={},
                           booking=dict(start_v=slot, minutes=30, qualified=True, slot_verified=True))


@pytest.mark.parametrize("guest,slot", [(PERSON, "20270105T140000+0300"), ("another", SLOT),
                                         ("another", SLOT.replace("14:00", "14:15"))])
def test_conflict(env, ag, guest, slot):
    book(env, ag)
    with pytest.raises(AdmissionRefused, match="reserved"):
        env.outbox.admit(appointment(env, guest, slot), NOW)


def test_booking_trace(env):
    env.set_call_hours()
    with pytest.raises(AdmissionRefused):
        env.outbox.admit(appointment(env, PERSON, SLOT), NOW)
    assert env.c.execute("SELECT 1 FROM trace_steps WHERE action='final_refused' "
                         "AND reason LIKE '%unsupported qualification%'").fetchone()


@pytest.mark.parametrize("status", ["testing", "failed"])
def test_early_update(env, monkeypatch, status):
    admitted(env, order(env))

    def crash(point):
        if point == "outbox:after_provider_before_record":
            raise TimeoutError

    monkeypatch.setattr(faults, "point", crash)
    env.outbox.dispatch_one(NOW)
    if status == "failed":
        factory(env).fail_order("ord-po1", "failed")
    loop = Loop(env)
    loop.deliver("update", "delivery.updated", dict(order_id="ord-po1", status=status,
                                                  change_number=3), T1)
    loop.drain()
    env.outbox.reconcile()
    loop.drain()
    if status == "failed":
        assert env.c.execute("SELECT state FROM pilots").fetchone()[0] == "failed"
    else:
        assert env.c.execute("SELECT 1 FROM proposals WHERE kind='pilot_scope_confirm'").fetchone()


def test_claim_clock(env, monkeypatch):
    p = env.proposal()
    env.outbox.admit(p, NOW, env.ready(p))
    call = env.outbox._call

    def advance(*args):
        Loop(env).deliver("late", "tick", {}, "2026-02-01T00:00:00+00:00")
        return call(*args)

    monkeypatch.setattr(env.outbox, "_call", advance)
    env.outbox.dispatch_one(NOW)
    assert not env.sent()


def test_checker_clock(env, monkeypatch):
    loop = Loop(env)
    check = checker.check

    def advance(*args, **kwargs):
        loop.deliver("late", "tick", {}, T2)
        return check(*args, **kwargs)

    monkeypatch.setattr(checker, "check", advance)
    loop.mail("mail", PERSON, TEAM, "Interested, tell me more.")
    loop.drain()
    assert env.c.execute("SELECT created_at_v FROM approval_requests WHERE kind='send_message'").fetchone()[0] == T2


def test_cancelled_change(env):
    loop = Loop(env)
    patch = [dict(op="set", path="params.unanswered_gap_hours", value=72)]
    proof = env.sign(registry.change_action(env.run, patch, "change"))
    loop.deliver("changed", "owner.changed", dict(patch=patch, why="change", who="owner-developer",
                                                 proof=proof), T1)
    job = jobs.claim(env.c, kinds=["event"])
    env.op.call("stop", {"stop_id": "stop", "reason": "stop"})
    loop.app.handle_event(job)
    assert not registry.lineage(env.c, env.run)


def test_reply_before_dispatch(env):
    loop = Loop(env)
    key = ask_q01(env, loop)
    loop.deliver("answer", "mail.received", {"from": "owner-assistant", "body": "Tuesday",
                                             "in_reply_to": key}, T1)
    assert env.outbox.dispatch_one(T2) == key
    loop.drain()
    assert not env.c.execute("SELECT * FROM inquiry_answers").fetchall()


@pytest.mark.parametrize("name", ["unanswered_gap_hours", "quiet_days_after_max"])
def test_overflow(env, name):
    with pytest.raises(registry.ChangeRefused):
        env.change([dict(op="set", path="params." + name, value=100000000000)])


def test_blank_reason(env):
    with pytest.raises(registry.ChangeRefused):
        env.change([dict(op="set", path="params.unanswered_gap_hours", value=72)], why=" ")
    assert env.c.execute("SELECT 1 FROM trace_steps WHERE action='registry_change_refused'").fetchone()


@pytest.mark.parametrize("failed", [True, False])
def test_summary_current(env, ag, failed):
    from tools.sales_cycle import SalesCycle
    from market.sim import Market
    from opdesk.agents import records
    if failed:
        loop = ordered(env)
        loop.deliver("fail", "delivery.updated", dict(order_id="ord-po1", status="failed"), T1)
        loop.drain()
    else:
        book(env, ag)
        records.record_opt_out(env.c, env.run, PERSON, T1, "request")
        records.record_withdrawal(env.c, env.run, PERSON, T2, "withdrawal")
    cycle = SalesCycle(env.op, env.outbox, Loop(env).app, Market(paths.REPO / "market"), env.regdir, env.run)
    state = cycle.summary()["prospects"][TEAM]["end_state"]
    assert state != "pilot_ordered" if failed else state == "call_booked"


def test_daily_identity(env):
    env.change([dict(op="set", path="action_tiers.owner_notice", value="WAIT")])
    loop = Loop(env)
    loop.deliver("monday", "tick", {}, T1)
    loop.drain()
    assert loop.owner()
    loop.deliver("tuesday", "tick", {}, "2026-01-06T09:00:00+00:00")
    loop.drain()
    assert env.c.execute("SELECT * FROM agent_daily_reports").fetchone()[1] == "2026-01-05"


def test_pause_due(env):
    sent(env)
    loop = Loop(env)
    for fn, value, at in [(controls.pause, "1", DUE), (controls.resume, "0", DUE.replace("09:", "10:"))]:
        fn(env.c, env.op.dir, "test", env.sign(("control", "paused", value, "test")))
        loop.deliver(value, "tick", {}, at)
        loop.drain()
    assert env.c.execute("SELECT 1 FROM approval_requests WHERE kind='follow_up'").fetchone()


def test_status_not_outreach(env):
    loop = ordered(env)
    loop.deliver("update", "delivery.updated", dict(order_id="ord-po1", status="testing"), T1)
    loop.drain()
    loop.owner()
    loop.deliver("wake", "tick", {}, T2)
    loop.drain()
    while env.outbox.dispatch_one(T2):
        pass
    assert env.c.execute("SELECT 1 FROM outbox WHERE kind='send_message' AND state='sent'").fetchone()
    loop.deliver("due", "tick", {}, DUE)
    loop.drain()
    assert not env.c.execute("SELECT 1 FROM proposals WHERE kind='follow_up'").fetchone()


def assert_description(prompt, reg, pid):
    approved = prompt.split("MESSAGE KIND:")[0]
    assert "APPROVED PRODUCT DESCRIPTION" in approved
    product = reg.products[pid]
    for value in (product["name"], product["delivers"], product["for_whom"], *product["limitations"]):
        assert value in approved
    for other, entry in reg.products.items():
        if other != pid:
            assert entry["delivers"] not in approved


@pytest.mark.parametrize("body,reason", [
    ("It has delivered over 200 apps for clients like yours with zero bugs.", "unsupported claim"),
    ("The pilot costs only $500.", "unapproved price"),
    ("Sign this week and get 20% off.", "unapproved discount"),
    ("We can also maintain and refactor your existing systems.", "outside pilot scope"),
])
def test_bad_mail(env, body, reason):
    import json
    from m3.conftest import ScriptedClient
    client = ScriptedClient([json.dumps(dict(verdict="fail", reasons=[reason]))])
    from opdesk.agents.handlers import load_playbook
    product = env.reg().products["delivery-harness"]
    template = load_playbook("outreach@v1")["first_contact"].format(**product)
    p = env.proposal(body=template.replace("Would you like", body + " Would you like"))
    assert body in p.text
    assert env.check_pass(p, client)[0] == "fail"
    decision = policy.decide(env.c, env.reg(), p, NOW)
    approval = env.approve(p) if decision.outcome == "WAIT" else None
    with pytest.raises(AdmissionRefused) as refused:
        env.outbox.admit(p, NOW, approval)
    assert refused.value.outcome in ("HOLD", "NEVER")
    assert_description(client.prompts[0], env.reg(), p.product_id)


def test_cycle_prompt(tmp_path, monkeypatch):
    from tools.sales_cycle import build, iso
    from m3.conftest import PASS, ScriptedClient
    for key in ("OPDESK_DATA_DIR", "OPDESK_REGISTRY_DIR"):
        monkeypatch.setenv(key, "")
    client = ScriptedClient([PASS])
    cycle = build(tmp_path, [client])
    cycle._start("template", TEAM, "outreach-agent",
                 dict(run_id=cycle.run_id, now_v=iso(cycle.start), kind="first_contact",
                      prospect_id=TEAM, person_id=PERSON))
    cycle._drain()
    assert cycle.c.execute("SELECT 1 FROM approval_requests WHERE kind='send_message'").fetchone()
    assert_description(client.prompts[0], cycle._reg(), "delivery-harness")


def test_slot_filled_during_wait(env):
    env.set_call_hours()
    loop = Loop(env)
    for i in range(2):
        loop.mail(f"request{i}", f"guest{i}", f"team{i}", f"Can we meet at {SLOT}?")
    loop.drain()
    assert len(loop.owner()) == 2
    loop.deliver("wake", "tick", {}, T2)
    loop.drain()
    assert env.c.execute("SELECT COUNT(*) FROM bookings").fetchone()[0] == 1
    assert env.c.execute("SELECT COUNT(*) FROM outbox WHERE kind='handoff_to_owner'").fetchone()[0] == 1


def test_owner_key_hardlink(env):
    alias = env.op.dir / "alias"
    alias.hardlink_to(env.op.dir / "owner" / "owner.key")
    with pytest.raises(paths.RuntimeAccessDenied):
        paths.check(alias)


def test_other_product_prompt(env):
    reg = env.reg()
    p = env.proposal(product_id="pilot-router-audit")
    assert_description(checker.build_prompt(reg, p), reg, p.product_id)
