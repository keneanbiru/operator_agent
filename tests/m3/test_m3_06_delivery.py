"""M3-06 and root causes D1/D2 (evidence/m3/root-causes-delivery.md): pilot orders go through the delivery channel
named in the product's registry entry, capacity is reserved in the admission transaction, an order is placed once,
and local and live adapters stay apart. Written BEFORE the fix."""
import pytest

from m3.conftest import NOW

LATER = "2026-01-05T09:00:00+00:00"


def order(env, aid="po1", prospect="tallowbrook", person="ines-vale", product="delivery-harness"):
    from opdesk.policy import Proposal
    return Proposal(action_id=aid, agent="pilot-agent", kind="pilot_order", run_id=env.run, prospect_id=prospect,
                    person_id=person, product_id=product,
                    payload={"order_id": f"ord-{aid}", "kind": "new_product", "client_name": prospect.title(),
                             "request_text": "One small service app for the team's backlog."})


def admitted(env, p, now=NOW):
    aid = env.approve(p, now)
    return env.outbox.admit(p, now, aid)


def assert_held(env, p, why):
    """Held before the owner is even asked (HOLD outranks WAIT), and refused at admission: nothing queued."""
    from opdesk import approvals
    from opdesk.db import tx
    from opdesk.outbox import AdmissionRefused
    with pytest.raises(approvals.ApprovalError, match=why):
        with tx(env.c):
            approvals.create(env.c, env.reg(), p, NOW, "s", "y", "n")
    with pytest.raises(AdmissionRefused) as e:
        env.outbox.admit(p, NOW)
    assert e.value.outcome == "HOLD" and why in str(e.value)
    assert env.c.execute("SELECT COUNT(*) FROM outbox WHERE action_id=?", (p.action_id,)).fetchone()[0] == 0


def factory(env):
    return env.outbox.adapters["sandbox-factory"]


def pilots(env):
    return [dict(r) for r in env.c.execute("SELECT product_id, prospect_id, state FROM pilots ORDER BY created_at")]


def test_d2_pilot_order_goes_to_the_products_named_channel(env):
    from opdesk import outbox
    p = order(env)
    key = admitted(env, p)
    row = env.c.execute("SELECT adapter, state FROM outbox WHERE action_key=?", (key,)).fetchone()
    assert row["adapter"] == "sandbox-factory"
    assert env.outbox.dispatch_one(NOW) == key
    assert env.c.execute("SELECT state FROM outbox WHERE action_key=?", (key,)).fetchone()[0] == "sent"
    st = factory(env).order_status("ord-po1")
    assert st["order_id"] == "ord-po1" and st["state"] == "queued"
    assert set(st) == {"order_id", "state", "stage", "note", "release"}         # Factory v1 order_status fields
    assert outbox.adapter_for(env.reg(), p) == "sandbox-factory"


def test_d2_factory_requires_the_contract_fields(env):
    f = factory(env)
    res = f.send("k-missing", {"order_id": "x1", "kind": "new_product", "client_name": "A"})    # request_text missing
    assert res["accepted"] is False and "request_text" in res["message"]
    assert f.order_status("x1") is None


def test_d1_capacity_reserved_at_admission_blocks_a_second_order(env):
    from opdesk.outbox import AdmissionRefused
    admitted(env, order(env, "po1"))
    assert pilots(env) == [{"product_id": "delivery-harness", "prospect_id": "tallowbrook", "state": "reserved"}]
    p2 = order(env, "po2", prospect="meridale", person="kofi-adeyemi")
    assert_held(env, p2, "capacity")


def test_d1_own_reservation_does_not_block_its_own_dispatch(env):
    key = admitted(env, order(env))
    assert env.outbox.dispatch_one(NOW) == key
    assert env.c.execute("SELECT state FROM outbox WHERE action_key=?", (key,)).fetchone()[0] == "sent"
    assert pilots(env)[0]["state"] == "ordered"


def test_d1_cancelled_order_releases_capacity(env):
    from opdesk import outbox
    from opdesk.db import tx
    key = admitted(env, order(env, "po1"))
    with tx(env.c):
        outbox._cancel(env.c, key, "test: owner cancelled")
    assert pilots(env)[0]["state"] == "released"
    k2 = admitted(env, order(env, "po2", prospect="meridale", person="kofi-adeyemi"))
    assert k2 == "act:po2"


def test_d1_same_prospect_never_gets_a_second_pilot(env):
    from opdesk.outbox import AdmissionRefused
    env.edit_product(lambda d: d["capacity"].__setitem__("pilots_at_once", 5))
    admitted(env, order(env, "po1"))
    assert_held(env, order(env, "po2"), "never ordered twice")      # same prospect and product, another action id


def test_d1_two_threads_cannot_both_reserve_the_last_slot(env):
    import threading
    from opdesk.outbox import AdmissionRefused, Outbox
    from opdesk.service import Operator
    ps = [order(env, f"pc{i}", prospect=f"team{i}", person=f"person{i}") for i in range(4)]
    aids = [env.approve(p) for p in ps]
    res = []

    def go(p, a):
        op = Operator(env.op.dir)
        ob = Outbox(op, env.outbox.reg_loader)
        try:
            res.append(ob.admit(p, NOW, a))
        except AdmissionRefused:
            res.append(None)
    ts = [threading.Thread(target=go, args=(p, a)) for p, a in zip(ps, aids)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sum(r is not None for r in res) == 1
    assert [r["state"] for r in pilots(env)] == ["reserved"]


def test_m3_06_duplicate_and_crash_recovery_place_one_order(env, monkeypatch):
    from opdesk import faults
    key = admitted(env, order(env))

    def crash(name):
        if name == "outbox:after_provider_before_record":
            raise TimeoutError("simulated crash after the provider accepted")
    monkeypatch.setattr(faults, "point", crash)
    env.outbox.dispatch_one(NOW)
    assert env.c.execute("SELECT state FROM outbox WHERE action_key=?", (key,)).fetchone()[0] == "unknown"
    assert pilots(env)[0]["state"] == "reserved"               # an unclear result keeps the reservation
    monkeypatch.undo()
    assert env.outbox.reconcile() == 1
    assert env.c.execute("SELECT state FROM outbox WHERE action_key=?", (key,)).fetchone()[0] == "sent"
    assert factory(env).count() == 1
    assert pilots(env)[0]["state"] == "ordered"
    assert env.outbox.dispatch_one(NOW) is None                 # nothing left to send: never ordered twice


def test_m3_06_timeout_with_no_order_is_held_and_keeps_capacity(env):
    key = admitted(env, order(env))
    factory(env).fail_next = 1
    env.outbox.dispatch_one(NOW)
    assert env.outbox.reconcile() == 1
    row = env.c.execute("SELECT state, hold_reason FROM outbox WHERE action_key=?", (key,)).fetchone()
    assert row["state"] == "held" and row["hold_reason"].startswith("uncertain:")
    assert factory(env).count() == 0
    assert pilots(env)[0]["state"] == "reserved"


def test_m3_06_status_progress_and_failure(env):
    f = factory(env)
    assert f.send("k1", {"order_id": "o1", "kind": "new_product", "client_name": "A", "request_text": "x",
                         "run_id": "r"})["accepted"] is True
    assert [f.advance("o1")["state"] for _ in range(2)] == ["testing", "live"]
    assert f.advance("o1")["state"] == "live"                   # final state stays
    f.send("k2", {"order_id": "o2", "kind": "new_product", "client_name": "B", "request_text": "y", "run_id": "r"})
    f.fail_order("o2", "build failed (simulated)")
    st = f.order_status("o2")
    assert st["state"] == "failed" and "simulated" in st["note"]
    again = f.send("k1", {"order_id": "o1", "kind": "new_product", "client_name": "A", "request_text": "x",
                          "run_id": "r"})
    assert again["accepted"] is True and f.count() == 2         # same order id: the first answer, no new order


def test_m3_07_live_channel_is_never_served_by_a_local_adapter(env):
    env.edit_product(lambda d: d["delivery"].__setitem__("adapter", "factory_world"))
    key = admitted(env, order(env))
    assert env.c.execute("SELECT adapter FROM outbox WHERE action_key=?", (key,)).fetchone()[0] == "factory-world"
    env.outbox.dispatch_one(NOW)
    row = env.c.execute("SELECT state, hold_reason FROM outbox WHERE action_key=?", (key,)).fetchone()
    assert row["state"] == "held"
    assert factory(env).count() == 0


def test_d2_book_call_goes_to_the_sandbox_calendar(env, ag):
    from m3.test_m3_03_agents import qualify
    qualify(ag)
    while env.outbox.dispatch_one(NOW):
        pass
    from opdesk.policy import Proposal
    env.set_call_hours()
    p = Proposal(action_id="bk1", agent="conversation-agent", kind="book_call", run_id=env.run,
                 prospect_id="tallowbrook", person_id="ines-vale", payload={"subject": "Intro call"},
                 booking={"qualified": True, "slot_verified": True, "start_v": "2026-01-06T11:00:00+00:00",
                          "minutes": 30})
    key = env.outbox.admit(p, NOW)                               # ACT_TELL under R09: no approval needed
    assert env.c.execute("SELECT adapter FROM outbox WHERE action_key=?", (key,)).fetchone()[0] == "sandbox-calendar"
    assert env.outbox.dispatch_one(NOW) == key
    assert env.outbox.adapters["sandbox-calendar"].count() == 1


def test_d1_reauthorize_reserves_again(env):
    from opdesk import outbox
    from opdesk.db import tx
    p = order(env)
    key = admitted(env, p)
    with tx(env.c):
        outbox._hold(env.c, key, "test: definite hold")
    assert pilots(env)[0]["state"] == "released"
    first =env.c.execute("SELECT approval_id FROM outbox WHERE action_key=?", (key,)).fetchone()[0]
    env.outbox.reauthorize(p, LATER, first)
    assert pilots(env)[0]["state"] == "reserved"


def test_d3_a_refused_order_is_failed_not_sent(env):
    p = order(env)
    p.payload.pop("request_text")
    key = admitted(env, p)
    env.outbox.dispatch_one(NOW)
    row = env.c.execute("SELECT state, hold_reason FROM outbox WHERE action_key=?", (key,)).fetchone()
    assert row["state"] == "failed" and "request_text" in row["hold_reason"]
    assert pilots(env)[0]["state"] == "released"
    assert env.c.execute("SELECT outcome FROM outbox_attempts WHERE action_key=?", (key,)).fetchone()[0] == "failed"


def test_m3_07_channel_changed_after_admission_is_held_not_rerouted(env):
    key = admitted(env, order(env))                                  # admitted for the local factory
    env.edit_product(lambda d: d["delivery"].__setitem__("adapter", "factory_world"))
    env.outbox.dispatch_one(NOW)
    row = env.c.execute("SELECT state, hold_reason FROM outbox WHERE action_key=?", (key,)).fetchone()
    assert row["state"] == "held" and "adapter" in row["hold_reason"]
    assert factory(env).count() == 0
