from concurrent.futures import ThreadPoolExecutor
import json
import pytest
from m3.test_m3_08_event_loop import Loop,T1,T2
from opdesk import registry, workflow


def test_10(env):
    loop = Loop(env)
    loop.deliver("a", "tick", {}, T2)
    loop.drain()
    first = dict(env.c.execute("SELECT * FROM goals").fetchone())
    assert first["last_tick"] == T2 and json.loads(first["evidence"])["achieved"] == 0
    again = Loop(env)
    for eid, now in (("b", T2), ("c", T1)):
        again.deliver(eid, "tick", {}, now)
        again.drain()
    assert not again.client.prompts
    assert env.c.execute("SELECT count(*) FROM jobs WHERE ref LIKE 'goal:%'").fetchone()[0] == 1
    again.deliver("d","tick",{},first["due_v"])
    again.drain()
    assert env.c.execute("SELECT count(*) FROM jobs WHERE ref LIKE 'goal:%'").fetchone()[0] == 2


def test_11(env):
    runner = workflow.WorkflowRunner(env.op)
    for name, pid in (("a","one"),("b","one"),("c","two")):
        runner.start(env.run, pid, name, {})
    token = runner._lock("a")
    with ThreadPoolExecutor(2) as pool:
        other = pool.submit(runner.advance,"c")
        with pytest.raises(workflow.LockBusy):
            pool.submit(runner.advance,"b").result()
        assert other.result() == "waiting"
    runner._unlock("a",token)
    assert runner.advance("a") == "waiting"
    assert runner.advance("b") == "waiting"


def test_12(env):
    loop = Loop(env)
    loop.mail("mail","ines-vale","tallowbrook","Interested, tell me more.")
    loop.drain()
    assert loop.owner()
    env.set_call_hours()
    loop = Loop(env)
    loop.deliver("tick","tick",{},T2)
    loop.drain()
    assert env.c.execute("SELECT 1 FROM owner_alerts").fetchone()
    assert not env.c.execute("SELECT 1 FROM outbox WHERE kind='send_message'").fetchone()
    assert env.c.execute("SELECT count(*) FROM approval_requests WHERE kind='send_message'").fetchone()[0] == 1


def test_12_dependencies(env):
    c = env.c
    for aid, product, refs in (("a","red",[]),("b","green",["a"]),("c","green",["b"]),("d","green",[])):
        p = env.proposal(aid, person=aid, source_refs=refs)
        env.ready(p)
        env.outbox.admit(p,T1,env.apr(aid))
        c.execute("UPDATE outbox SET proposal_json=json_set(proposal_json,'$.product_id',?) WHERE action_id=?",
                  (product,aid))
    c.execute("DELETE FROM approval_requests")
    registry.notify(c,env.run,"known",["products.red.prices"])
    registry.notify(c,env.run,"unknown",["unmapped"])
    def ids(version):
        return {r[0] for r in c.execute("SELECT action_id FROM owner_alerts WHERE version=?",(version,))}
    assert ids("known")==set("abc")
    assert ids("unknown")==set("abcd")


@pytest.mark.parametrize("change",["capacity","daily_cap","price"])
def test_12_claim_race(env,monkeypatch,change):
    from m3.test_m3_06_delivery import order
    p = order(env) if change=="capacity" else env.proposal(body="The pilot is $1,200.")
    aid = env.approve(p) if change=="capacity" else env.ready(p)
    key = env.outbox.admit(p,T1,aid)
    call = env.outbox._call
    def intervene(*args):
        if change=="capacity":
            env.c.execute("INSERT INTO pilots VALUES('busy',?,'other','delivery-harness','active',0,NULL)",(env.run,))
        elif change=="daily_cap":
            env.change([dict(op="set",path="params.global_daily_send_cap",value="HELD")])
        else:
            prices = env.reg().prices("delivery-harness")
            prices[0]["amount_usd"] = 1550
            env.change([dict(op="set",path="products.delivery-harness.prices",value=prices)])
        call(*args)
    monkeypatch.setattr(env.outbox,"_call",intervene)
    env.outbox.dispatch_one(T1)
    assert env.c.execute("SELECT state FROM outbox WHERE action_key=?",(key,)).fetchone()[0]=="held"
    assert env.c.execute("SELECT outcome FROM outbox_attempts").fetchone()[0]=="not_sent"
    assert env.c.execute("SELECT policy_version FROM trace_steps WHERE action='refresh' ORDER BY step_id DESC").fetchone()[0]==env.reg().version
