import sqlite3
import pytest
from opdesk import forget, memory, paths
from opdesk.service import Operator
from m3.test_m3_08_event_loop import Loop, T1, T2

TEXT = "JadeBeacon_731902"
PID = "tallowbrook"


def put(env, value, key="note"):
    return memory.put(env.c, run_id=env.run, scope="prospect", subject=PID,
                      key=key, value=value, evidence="mail1" if key == "note" else "distinct")


def erase(env, kind, target, hook=None):
    forget.forget(env.op, env.run, kind, target, env.sign(("forget", env.run, kind, target)), hook)


def scan(c, table):
    for row in c.execute(f"SELECT * FROM {table}"):
        assert TEXT not in str(tuple(row)), table


def test_06_16(env):
    loop = Loop(env)
    loop.mail("mail1", "ines-vale", PID, "Interested, tell me more. " + TEXT)
    loop.drain()
    rid = put(env, TEXT)
    put(env, TEXT+"new")
    put(env, "unrelated", "other")
    c = env.c
    for table, name in [("jobs","last_error"),("trace_steps","error"),("agent_runs","result_json"),
                        ("pending_actions","proposal_json"),("request_claims","response_json")]:
        assert c.execute(f"UPDATE {table} SET {name}=?", (TEXT,)).rowcount
    c.execute("INSERT INTO outbox_attempts(action_key,attempt,started_at,detail) VALUES('a',1,0,?)",(TEXT,))
    paths.write_private(env.op.dir/"logs"/"test.log",TEXT)
    paths.write_private(env.op.dir/"exports"/"memory.json",TEXT)
    erase(env,"entry",rid)
    with pytest.raises(PermissionError):
        put(env,TEXT)
    c = Operator(env.op.dir).conn
    for table in [*forget.COLUMNS,"memory_records","summaries"]:
        scan(c, table)
    for table in ("checkpoints","writes"):
        scan(loop.app.runner.ck_conn,table)
    assert TEXT not in paths.read_private(env.op.dir/"logs"/"test.log")
    export = paths.read_private(env.op.dir/"exports"/"memory.json")
    assert "unrelated" in export and TEXT not in export
    assert not c.execute("SELECT * FROM approval_requests WHERE state='pending'").fetchone()


def test_13_14_15(env):
    loop = Loop(env)
    runner = loop.app.runner
    runner.start(env.run, PID, "w", {"body": TEXT})
    assert runner.advance("w") == "waiting"
    for table in ("checkpoints", "writes"):
        assert runner.ck_conn.execute(f"SELECT 1 FROM {table}").fetchone()
        scan(runner.ck_conn,table)
    put(env,TEXT)
    env.c.execute("INSERT INTO people(person_id,run_id,company,opted_out_at_v,updated_at) VALUES('p',?,?,?,0)",
                  (env.run, PID, T1))
    folder = env.op.dir
    for name, c in (("operator",env.c), ("checkpoints",runner.ck_conn)):
        backup = sqlite3.connect(folder/(name+".old"))
        c.backup(backup)
        backup.close()
    erase(env,"prospect",PID)
    for name, c in (("operator",env.c), ("checkpoints",runner.ck_conn)):
        assert c.execute("PRAGMA secure_delete").fetchone()[0] == 1
        for suffix in (".db",".db-wal"):
            path = folder/(name+suffix)
            if path.exists():
                assert TEXT.encode() not in path.read_bytes()
        backup = sqlite3.connect(folder/(name+".old"))
        backup.backup(c)
        backup.close()
    assert TEXT in str(tuple(env.c.execute("SELECT * FROM memory_records").fetchone()))
    ledger = forget.ledger(folder)
    data = paths.read_private(ledger)
    ledger.unlink()
    with pytest.raises(RuntimeError, match="quarantine"):
        Operator(folder)
    paths.write_private(ledger,data)
    c = Operator(folder).conn
    assert not c.execute("SELECT * FROM active_memory").fetchone()
    assert c.execute("SELECT opted_out_at_v FROM people").fetchone()[0] == T1
    assert runner.advance("w") == "cancelled"
    for table in ("checkpoints","writes"):
        assert not runner.ck_conn.execute(f"SELECT 1 FROM {table}").fetchone()


@pytest.mark.parametrize("point",["intent","checkpoint"])
def test_15_interrupted(env,point):
    rid = put(env,TEXT)
    def crash(phase):
        if phase == point:
            raise RuntimeError("interrupted")
    with pytest.raises(RuntimeError, match="interrupted"):
        erase(env,"entry",rid,crash)
    c = Operator(env.op.dir).conn
    assert not c.execute("SELECT 1 FROM active_memory").fetchone()


def test_13_error_and_resume(env, monkeypatch):
    loop = Loop(env)
    runner = loop.app.runner
    loop.mail("mail1","ines-vale",PID,"Interested, tell me more. "+TEXT)
    original = runner.executor.run
    def fail(*args,**kwargs):
        raise ValueError(TEXT)
    monkeypatch.setattr(runner.executor,"run",fail)
    loop.app.workers.run_one()
    wid = loop.wf("mail1")["workflow_id"]
    with pytest.raises(ValueError):
        runner.advance(wid)
    for table in ("checkpoints","writes"):
        scan(runner.ck_conn,table)
    monkeypatch.setattr(runner.executor,"run",original)
    assert runner.advance(wid) == "waiting"
    assert loop.owner()
    restarted = Loop(env).app.runner
    assert restarted.advance(wid) == "completed"
    for table in ("checkpoints","writes"):
        scan(restarted.ck_conn,table)


def test_15_replacement_snapshot(env):
    put(env,"old")
    snapshot = sqlite3.connect(":memory:")
    env.c.backup(snapshot)
    put(env,"current")
    snapshot.backup(env.c)
    with pytest.raises(RuntimeError,match="predates replacement"):
        Operator(env.op.dir)


def test_06_16_queued_copy(env):
    rid = put(env,TEXT)
    p = env.proposal(body=TEXT, prospect_id=PID, source_refs=[rid])
    aid = env.ready(p)
    env.outbox.admit(p,T1,aid)
    assert TEXT in env.c.execute("SELECT payload_json FROM outbox").fetchone()[0]
    erase(env,"entry",rid)
    for table in ("checks","proposals","outbox","approval_requests","trace_steps"):
        scan(env.c,table)
    assert env.c.execute("SELECT state FROM outbox").fetchone()[0]=="cancelled"
    assert env.outbox.dispatch_one(T2) is None
    assert not env.sent()
