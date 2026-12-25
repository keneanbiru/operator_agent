import json
import threading
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from opdesk import checker, context
from opdesk.agents import interpreter
from m3.conftest import ScriptedClient
from m3.test_m3_08_event_loop import Loop, T2, PASS
from m4.test_context import TEAM, ROLE, seed, pack

PERSON = "ines-vale"
ASK = "Interested, tell me more."
CASES = {"length": '{"partial":', "empty": "", "malformed": "{bad",
         "missing": '{"intent":"interest"}', "schema": '{"intent":[],"facts":false,"slot":null}'}


@pytest.mark.parametrize("role", ["checker","conversation","inquiry"])
@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("repair", [False, True])
def test_replay(env, ag, monkeypatch, role, case, repair):
    calls = []
    good = dict(checker=PASS, conversation='{"intent":"interest","facts":[],"slot":null}',
                inquiry='{"status":"precise","value":20,"quote":"20","vague":[]}')[role]
    def post(url, **kw):
        calls.append(kw["json"])
        fixed = repair and len(calls) == 2
        raw = good if fixed else CASES[case]
        if role == "checker" and not fixed:
            raw = dict(missing='{"verdict":"pass"}',schema='{"verdict":"pass","reasons":1}').get(case,raw)
        if role == "inquiry" and not fixed:
            raw = dict(missing='{"status":"vague"}',schema='{"status":[],"value":20,"quote":"","vague":1}').get(case,raw)
        return httpx.Response(200,json={"choices":[{"finish_reason":"length" if case=="length" and not fixed else "stop",
                                                    "message":{"content":raw}}]})
    monkeypatch.setenv("OPENROUTER_API_KEY","dummy")
    monkeypatch.setattr(httpx,"post",post)
    if role == "checker":
        result = env.check_pass(env.proposal(), checker.OpenRouterFree("a:free"))[0]
    elif role == "conversation":
        ag.ex.interpreter_client = interpreter.default_client()
        result = ag.mail(PERSON, TEAM, "How much?",eid="x")["intent"]
    else:
        result = interpreter.inquiry(interpreter.default_client(),env.c,env.run,"Q02","20 daily","owner:x",T2,env.reg())
    limits = [r["max_tokens"] for r in calls]
    print(role,case,repair,limits,result)
    retry = role == "checker" or case != "length"
    assert limits == ([4000,8000 if case=="length" else 4000] if role=="checker" else [8000]*(1+retry))
    if case != "length":
        assert "validation" in calls[1]["messages"][0]["content"].lower()
    ok = repair and retry
    assert result == dict(checker="pass" if ok else "uncertain",conversation="interest" if ok else "price_question",
                          inquiry=(20,[]) if ok else None)[role]
    assert env.c.execute("SELECT count(*) FROM budget_reservations WHERE model LIKE '%openrouter/%' AND state='settled'").fetchone()[0] == len(calls)


def outcomes(env):
    return [tuple(r) for r in env.c.execute("SELECT event_id,outcome FROM inbound_dispositions ORDER BY event_id")]


def test_hold_and_recovery(env):
    loop = Loop(env,[PASS, TimeoutError()])
    loop.mail("x",PERSON,TEAM,ASK+" private")
    env.c.execute("DELETE FROM jobs WHERE ref='x'")
    for tick in ("one","two"):
        loop.deliver(tick,"tick",{},T2)
        loop.drain()
    assert outcomes(env)==[("x","owner_handoff")]
    alerts = list(env.c.execute("SELECT * FROM owner_alerts"))
    assert len(alerts)==1 and "private" not in str(tuple(alerts[0]))
    assert sum("MESSAGE KIND: send_message" in p for p in loop.client.prompts)==1
    assert not env.c.execute("SELECT 1 FROM outbox WHERE kind='send_message'").fetchone()


def test_delivery(env):
    loop = Loop(env)
    loop.mail("x",PERSON,TEAM,"How much?")
    loop.drain()
    assert loop.owner()
    loop.deliver("tick","tick",{},T2)
    loop.drain()
    assert not outcomes(env)
    assert not env.c.execute("SELECT 1 FROM jobs WHERE ref IN ('x','evt:x:conversation-agent') AND state='done'").fetchone()
    while env.outbox.dispatch_one(T2):
        pass
    assert outcomes(env)==[("x","reply_sent")]
    assert not env.c.execute("SELECT 1 FROM jobs WHERE ref IN ('x','evt:x:conversation-agent') AND state!='done'").fetchone()
    prices = env.reg().prices("delivery-harness")
    prices[0]["amount_usd"] = 1550
    env.change([dict(op="set",path="products.delivery-harness.prices",value=prices)])
    data=json.loads(pack(env)[0].splitlines()[1])
    assert "1200" in str(data["historical_quotes"]) and "1550" in str(data["current"]["prices"])
    assert "1200" not in str(data["current"]["prices"])
    # a sent quote is history only: it never appears among current commitments (break: superseded quote)
    assert not [a for a in data["current"].get("actions", []) if a["kind"] == "quote_price"]


@pytest.mark.parametrize("failure",[TimeoutError(), "length"])
def test_parallel(env, failure, monkeypatch):
    loop=Loop(env)
    entered, release = threading.Event(), threading.Event()
    def ask(prompt):
        entered.set()
        assert release.wait(10)
        if failure=="length":
            raise checker.Truncated("length")
        raise failure
    monkeypatch.setattr(loop.client,"ask",ask)
    loop.mail("x",PERSON,TEAM,ASK)
    work=loop.app.workers.run_one
    work()
    with ThreadPoolExecutor(2) as pool:
        first=pool.submit(work)
        try:
            assert entered.wait(5)
            loop.mail("y","someone","other","No thanks")
            pool.submit(work).result(4)
            pool.submit(work).result(4)
            assert loop.wf("y")["state"]=="completed" and not first.done()
        finally:
            release.set()
    assert outcomes(env)==[("x","owner_handoff"),("y","no_reply_needed")]


def test_long(env,ag):
    client=ScriptedClient([],name="fixture:free")
    ag.ex.interpreter_client=client
    assert ag.mail(PERSON,TEAM,"x"*100000+" end",eid="long")["intent"]=="held"
    assert not client.prompts
    assert env.c.execute("SELECT length(body) FROM messages").fetchone()[0]==100004


def test_commitments(env):
    for i in range(250):
        env.c.execute("INSERT INTO bookings VALUES(?,?,?,?,?,?,?,?)",
                      (f"commit-{i}",env.run,TEAM,PERSON,"2027-01-06T10:00:00Z",30,1,"now"))
        if i==39:
            assert len(json.loads(pack(env)[0].splitlines()[1])["current"]["bookings"])==40
    with pytest.raises(context.ContextOverBudget):
        pack(env)


def test_recall(env,ag):
    seed(env)
    env.c.execute("UPDATE messages SET body=? WHERE event_id='0'",("intro "*100+"Warehouse code is AZ-219.",))
    for body,needed in [("What's our warehouse code?",True),("How much?",False)]:
        client=ScriptedClient(['{"intent":"unclear"}'],name="recorded:free")
        task=ag.task("mail_received",prospect_id=TEAM,person_id=PERSON)
        interpreter.conversation(client,env.c,task,body,"new",interpreter.intents.classify(body),env.reg())
        prompt=client.prompts[0]
        print(body,context.estimate_tokens(prompt),"AZ-219" in prompt)
        assert ("AZ-219" in prompt)==needed and body in prompt


@pytest.mark.parametrize("verdict",['{"verdict":"uncertain","reasons":["private"]}', TimeoutError()])
def test_checker_hold(env, verdict):
    loop = Loop(env,[verdict])
    loop.mail("original",PERSON,TEAM,ASK+" private")
    loop.drain()
    assert outcomes(env)==[("original","owner_handoff")]
    assert env.c.execute("SELECT count(*) FROM jobs WHERE state='done'").fetchone()[0]==2
    assert "private" not in str(tuple(env.c.execute("SELECT * FROM owner_alerts").fetchone()))
    assert not list(env.c.execute("SELECT * FROM outbox"))


def test_lost_workflow_job(env):
    loop = Loop(env)
    loop.mail("lost",PERSON,TEAM,"No thanks")
    loop.app.workers.run_one()
    env.c.execute("UPDATE jobs SET state='failed' WHERE kind='workflow'")
    for tick in ("a","b"):
        loop.deliver(tick,"tick",{},T2)
        loop.drain()
    assert outcomes(env)==[("lost","no_reply_needed")]
    assert env.c.execute("SELECT reason FROM inbound_dispositions").fetchone()[0]=="decline"
    assert env.c.execute("SELECT count(*) FROM jobs WHERE job_key LIKE 'inbound-recovery:%'").fetchone()[0]==1


def test_recovery_after_completion(env):
    loop = Loop(env)
    loop.mail("old",PERSON,TEAM,"No thanks")
    loop.drain()
    env.c.execute("DELETE FROM inbound_dispositions")
    for tick in ("a","b"):
        loop.deliver(tick,"tick",{},T2)
        loop.drain()
    assert outcomes(env)==[("old","no_reply_needed")]
    assert env.c.execute("SELECT count(*) FROM jobs WHERE job_key LIKE 'inbound-recovery:%'").fetchone()[0]==1


def test_recovery_exhaustion(env):
    loop = Loop(env)
    loop.mail("missing",PERSON,TEAM,ASK)
    env.c.execute("DELETE FROM jobs")
    loop.deliver("a","tick",{},T2)
    loop.app.workers.run_one()
    loop.app.workers.run_one()
    loop.app.workers.run_one()
    env.c.execute("UPDATE jobs SET state='failed' WHERE ref='evt:missing:conversation-agent'")
    loop.deliver("b","tick",{},T2)
    loop.app.workers.run_one()
    env.c.execute("UPDATE jobs SET state='failed' WHERE ref='evt:missing:conversation-agent'")
    loop.deliver("c","tick",{},T2)
    loop.drain()
    assert outcomes(env)==[("missing","owner_handoff")]


def test_wrong_setting_shape(env,monkeypatch):
    responses = iter([{},20])
    def post(url,**kw):
        value = json.dumps(dict(status="precise",value=next(responses),quote="20",vague=[]))
        return httpx.Response(200,json={"choices":[{"message":{"content":value}}]})
    monkeypatch.setenv("OPENROUTER_API_KEY","dummy")
    monkeypatch.setattr(httpx,"post",post)
    assert interpreter.inquiry(interpreter.default_client(),env.c,env.run,"Q02","20 daily","owner:x",T2,env.reg())==(20,[])


def test_outbox_backfill(env):
    loop=Loop(env)
    loop.mail("sent",PERSON,TEAM,ASK)
    loop.drain()
    loop.owner()
    loop.deliver("a","tick",{},T2)
    loop.drain()
    while env.outbox.dispatch_one(T2):
        pass
    env.c.execute("DELETE FROM inbound_dispositions")
    loop.deliver("b","tick",{},T2)
    loop.drain()
    assert outcomes(env)==[("sent","reply_sent")]
    assert not list(env.c.execute("SELECT * FROM jobs WHERE job_key LIKE 'inbound-recovery:%'"))
    assert env.c.execute("SELECT count(*) FROM outbox WHERE kind='send_message'").fetchone()[0]==1
