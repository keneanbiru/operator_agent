import json
import time
import pytest
from opdesk import context, db, memory
from m3.conftest import ScriptedClient
from m3.test_m3_08_event_loop import Loop

ROLE = "conversation-agent"
TEAM = "tallowbrook"


def seed(env):
    for i in range(14):
        env.c.execute("INSERT INTO messages VALUES(NULL,?,?,?,?,?,?)",
                      (env.run, ROLE, TEAM, str(i), "Pending?" if i == 2 else "Question? " + "x"*920, i != 2))
    env.c.execute("INSERT INTO bookings VALUES(?,?,?,?,?,?,?,?)",
                  ("a", env.run, TEAM, "ines-vale", "2027-01-06T10:00:00Z",30,1,"now"))


def pack(env, **kwargs):
    return context.assemble(env.c, env.reg(), ROLE, env.run, TEAM, "What is the booking?", **kwargs)


def test_01(env, ag, monkeypatch):
    client = ScriptedClient(['{"intent":"interest"}'], name="recorded:free")
    ag.ex.interpreter_client = client
    ag.mail("ines-vale", TEAM, "Interested, tell me more.", eid="m")
    assert "<email>" in client.prompts[0] and "1200" in client.prompts[0]
    for role in (ROLE, "checker"):
        row = env.c.execute("SELECT context_json FROM trace_steps WHERE agent=? AND model!='n/a'", (role,)).fetchone()
        data = json.loads(row[0])
        assert data["input_estimate"] <= data["input_cap"] and data["reserve"] and data["method"].startswith("estimate")
    monkeypatch.setitem(context.LIMITS, ROLE, (50,8000,20))
    assert ag.mail("ines-vale", TEAM, "more", eid="x")["intent"] == "held"
    assert len(client.prompts) == 1
    monkeypatch.setitem(context.LIMITS, "checker", (10,4000,5))
    assert env.check_pass(env.proposal())[0] == "uncertain"


def test_02_03_08_09(env):
    seed(env)
    loop = Loop(env)
    loop.mail("evt", "ines-vale", TEAM, "Interested, tell me more.")
    loop.drain()
    aid = loop.owner()[0]
    env.c.execute("UPDATE people SET opted_out_at_v='2026-01-05T12:00:00Z'")
    results = []
    for enabled in (False, True):
        start = time.perf_counter()
        body, info = pack(env, compact=enabled)
        elapsed = time.perf_counter()-start
        assert all(s in body for s in (aid, "approved", "1200", "2027-01-06T10:00:00Z",
                                       "Pending?", "2026-01-05T12:00:00Z", "evt:evt:conversation-agent"))
        results.append([enabled, info["input_estimate"], elapsed])
    print("PAIR", results)
    assert results[1][1] < results[0][1]
    for point, count in (("before",1),("after",2)):
        def crash(where):
            if where == point:
                raise RuntimeError("crash")
        with pytest.raises(RuntimeError, match="crash"):
            pack(env, hook=crash)
        env.c.close()
        env.op.dbs.local.c = None
        env.c = env.op.conn
        rows = list(env.c.execute("SELECT * FROM summaries"))
        assert len(rows) == count and rows[-1]["cost_usd"] == 0
        assert "2" not in json.loads(rows[-1]["summary"])["processed"]
    assert "Pending?" in pack(env)[0]
    loop.app.runner.wake_settled()
    loop.drain()
    assert not env.c.execute("SELECT 1 FROM outbox WHERE kind='send_message'").fetchone()


def test_04(env):
    seed(env)
    pack(env)
    with pytest.raises(context.ContextOverBudget):
        pack(env, hook=lambda phase: env.set_call_hours())
    assert env.c.execute("SELECT count(*) FROM summaries").fetchone()[0] == 1
    assert "13:00" in pack(env)[0]


def test_05_07(env):
    k = dict(run_id=env.run, scope="prospect", subject=TEAM, key="colour")
    a = memory.put(env.c, **k, value="purple", evidence="e")
    b = memory.put(env.c, **k, value="yellow", evidence="e2", kind="inference")
    c = db.connect(env.op.db_path)
    assert memory.get(c, **k)["record_id"] == b
    old, new = memory.history(c, **k)
    assert old["record_id"] == a and old["replaced_by"] == b and new["version"] == 2
    assert new["kind"] == "inference" and new["updated_at"] and new["evidence"] == "e2"
    for field, other in (("run_id","wrong"),("scope","business"),("subject","other")):
        memory.put(c, **{**k, field:other}, value="forbidden", evidence="x")
    seed(env)
    c.execute("INSERT INTO messages VALUES(NULL,?,?,?,?,?,1)", (env.run, ROLE, "other", "bad", "forbidden"))
    body = pack(env)[0]
    assert "yellow" in body and "purple" not in body and "forbidden" not in body
    reg = env.reg()
    reg.agents[ROLE]["reads"].remove("memory:prospect")
    with pytest.raises(context.ContextOverBudget):
        context.assemble(c, reg, ROLE, env.run, TEAM, "test")


def test_01_roles_and_usage(env, ag):
    from m3.conftest import NOW
    from opdesk.checker import Answer
    class Recorded(ScriptedClient):
        def ask(self,prompt):
            self.prompts.append(prompt)
            return Answer('{"status":"precise","value":20,"quote":"20","vague":[]}',
                          self.name, "free", 0, {"prompt_tokens": 2345})
    ag.ex.interpreter_client = Recorded([], name="recorded:free")
    ag.run("inquiry-agent","owner_answer",event=dict(kind="owner.answer",event_id="q",virtual_now=NOW,
           payload={"from":"owner-developer","question_id":"Q02","body":"20 per day"}))
    ag.run("research-agent","research_company",prospect_id=TEAM)
    ag.run("outreach-agent","first_contact",prospect_id=TEAM,person_id="ines-vale")
    ag.run("pilot-agent","pilot_status",prospect_id=TEAM,person_id="ines-vale",
           event=dict(kind="pilot.status",event_id="p",virtual_now=NOW,
                      payload=dict(order_id="o",pilot_id="p",status="live")),data={"change_number":3})
    ag.run("lead-agent","heartbeat")
    sizes = {r[0]:json.loads(r[1])["input_estimate"] for r in env.c.execute(
        "SELECT agent,context_json FROM trace_steps WHERE action='role_run'")}
    print("ROLES",sizes)
    assert len(sizes)==5 and min(sizes.values())>0
    m = json.loads(env.c.execute("SELECT context_json FROM trace_steps WHERE action='interpret_proposal'").fetchone()[0])
    assert m["delta"] == 2345-m["input_estimate"]


def test_09_recorded_pair(env, ag, monkeypatch):
    from opdesk.agents import interpreter, intents
    seed(env)
    task = ag.task("mail_received", prospect_id=TEAM, person_id="ines-vale")
    body = "What does the pilot cost?"
    reg = env.reg()
    original = context.assemble
    for enabled in (False, True):
        client = ScriptedClient(['{"intent":"price_question"}'], name="recorded:free")
        def assemble(*args, **kwargs):
            return original(*args, **kwargs, compact=enabled)
        monkeypatch.setattr(context, "assemble", assemble)
        begin = time.perf_counter()
        result = interpreter.conversation(client,env.c,task,body,"paired",intents.classify(body),reg)
        elapsed = time.perf_counter()-begin
        assert result[0].name == "price_question" and "2027-01-06T10:00:00Z" in client.prompts[0]
        row = env.c.execute("SELECT * FROM trace_steps WHERE action='interpret_proposal' ORDER BY step_id DESC").fetchone()
        print("REPLAY",enabled,json.loads(row["context_json"])["input_estimate"],elapsed,row["cost_class"],row["cost_usd"])
