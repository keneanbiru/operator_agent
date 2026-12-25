"""Crash and restart recovery with a REAL process kill (os._exit at a named point, like kill -9) and a NEW process.

M1-03 kill after the inbox/registry commit, before the first checkpoint -> new PID recovers the saved input once.
M1-04 kill after durable nodes -> same thread resumes, completed nodes do not run again.
M1-05 interrupt, then kill -> waiting persists; an authenticated decision resumes without a new draft or notice;
      forged and replayed decisions are refused.
M1-11 kill after the answer is committed but before it is returned -> the retry gets the stored answer; the job is
      neither lost nor duplicated.
"""
import pytest

from .helpers import Proc, ToolError, db, driver, start_args, tool, wait_for

BOOT = """
import sys, time
from opdesk.server import App
from opdesk import owner
app = App(workers=2)
app.start()
owner.init_key(app.op.dir)
"""
OPEN = BOOT + """
app.op.call("start_session", %r)
"""


def run_until(cond_sql, value, extra=""):
    return BOOT + extra + f"""
c = app.op.conn
end = time.time() + 30
while time.time() < end:
    r = c.execute({cond_sql!r}).fetchone()
    if r and r[0] == {value!r}:
        break
    time.sleep(0.05)
app.shutdown()
print("STATE", r[0] if r else None)
"""


def node_counts(d):
    return {r[0]: r[1] for r in db(d).execute("SELECT node, COUNT(*) FROM node_runs GROUP BY node")}


def test_m1_03_kill_before_first_checkpoint_recovers_saved_input_once(tmp_path):
    r = driver(tmp_path, OPEN % start_args() + "app.runner.start('run-1','p1','w1',{'note':'saved'})\ntime.sleep(20)",
               OPDESK_CRASH_AT="workflow:before_first_invoke")
    assert r.returncode == 77, r.stderr[-1500:]
    c = db(tmp_path)
    assert c.execute("SELECT state FROM workflows").fetchone()[0] == "running"
    assert node_counts(tmp_path) == {}
    import sqlite3
    ck = sqlite3.connect(tmp_path / "checkpoints.db")
    assert ck.execute("SELECT COUNT(*) FROM checkpoints").fetchone()[0] == 0
    r2 = driver(tmp_path, run_until("SELECT state FROM workflows WHERE workflow_id='w1'", "waiting"))
    assert "STATE waiting" in r2.stdout, r2.stdout + r2.stderr[-1500:]
    assert node_counts(tmp_path) == {"research": 1, "draft": 1, "policy": 1, "notify": 1, "wait": 1}
    # the saved input itself was read by the recovered run, once (added 25 Dec after review M9 showed the old
    # version of this test did not check the input reached the workflow)
    import hashlib, json
    want = hashlib.sha256(json.dumps({"note": "saved"}, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    got = [json.loads(x[0])["input_hash"] for x in c.execute("SELECT context_json FROM trace_steps WHERE action='input_loaded'")]
    assert got == [want]


@pytest.mark.parametrize("crash_before,done", [("policy", ["research", "draft"]), ("notify", ["research", "draft", "policy"]),
                                               ("execute", None)])
def test_m1_04_kill_after_durable_nodes_resumes_without_repeating(tmp_path, crash_before, done):
    if crash_before == "execute":
        # reach waiting, approve in a new process, crash just before execute, then recover in a third process
        r = driver(tmp_path, OPEN % start_args() + "app.runner.start('run-1','p1','w1',{})\n" +
                   "c=app.op.conn\nwhile c.execute(\"select state from workflows\").fetchone()[0]!='waiting': time.sleep(0.05)\n"
                   "aid='w1:approval:1'; h=c.execute('select action_hash from approvals').fetchone()[0]\n"
                   "app.runner.decide(aid,'approved',owner.sign(app.op.dir,('approval',aid,'approved',h)))\ntime.sleep(20)",
                   OPDESK_CRASH_AT="before:execute")
        assert r.returncode == 77, r.stderr[-1500:]
        assert db(tmp_path).execute("SELECT COUNT(*) FROM effects").fetchone()[0] == 0
        r2 = driver(tmp_path, run_until("SELECT state FROM workflows WHERE workflow_id='w1'", "completed"))
        assert "STATE completed" in r2.stdout, r2.stdout + r2.stderr[-1500:]
        n = node_counts(tmp_path)
        assert n["research"] == n["draft"] == n["policy"] == n["notify"] == 1 and n["execute"] == 1
        assert db(tmp_path).execute("SELECT COUNT(*) FROM effects").fetchone()[0] == 1
        return
    r = driver(tmp_path, OPEN % start_args() + "app.runner.start('run-1','p1','w1',{})\ntime.sleep(20)",
               OPDESK_CRASH_AT=f"before:{crash_before}")
    assert r.returncode == 77, r.stderr[-1500:]
    assert set(node_counts(tmp_path)) == set(done)
    r2 = driver(tmp_path, run_until("SELECT state FROM workflows WHERE workflow_id='w1'", "waiting"))
    assert "STATE waiting" in r2.stdout, r2.stdout + r2.stderr[-1500:]
    n = node_counts(tmp_path)
    assert all(n[x] == 1 for x in ("research", "draft", "policy", "notify")), n
    assert db(tmp_path).execute("SELECT COUNT(*) FROM drafts").fetchone()[0] == 1


def test_m1_05_interrupt_then_kill_then_authenticated_decision(tmp_path):
    p = Proc(tmp_path)
    tool(p.url, "start_session", start_args())
    r = driver(tmp_path, "from opdesk.server import App\nfrom opdesk import owner\napp=App(workers=0)\n"
                         "owner.init_key(app.op.dir)\napp.runner.start('run-1','p1','w1',{})")
    assert r.returncode == 0, r.stderr
    c = db(tmp_path)
    wait_for(lambda: c.execute("SELECT state FROM workflows").fetchone()[0] == "waiting")
    p.kill()                                                             # kill -9 while waiting
    p2 = Proc(tmp_path)
    try:
        wait_for(lambda: c.execute("SELECT COUNT(*) FROM jobs WHERE state IN ('queued','claimed')").fetchone()[0] == 0)
        assert c.execute("SELECT state FROM workflows").fetchone()[0] == "waiting"    # recovery did not resume it
        assert c.execute("SELECT COUNT(*) FROM effects").fetchone()[0] == 0
        forged = driver(tmp_path, "from opdesk.workflow import WorkflowRunner\nfrom opdesk.service import Operator\n"
                                  "r=WorkflowRunner(Operator())\n"
                                  "print(r.decide('w1:approval:1','approved',{'nonce':'n1','mac':'00'*32}))")
        assert "OwnerAuthError" in forged.stderr
        wrong_action = driver(tmp_path, "from opdesk.workflow import WorkflowRunner\nfrom opdesk.service import Operator\n"
                                        "from opdesk import owner\nop=Operator(); r=WorkflowRunner(op)\n"
                                        "print(r.decide('w1:approval:1','approved',owner.sign(op.dir,('approval','w1:approval:1','approved','other-hash'))))")
        assert "OwnerAuthError" in wrong_action.stderr
        ok = driver(tmp_path, "import sys\nfrom opdesk.cli import main\nsys.exit(main(['decide','w1:approval:1','approved']))")
        assert ok.returncode == 0 and "recorded" in ok.stdout, ok.stdout + ok.stderr
        again = driver(tmp_path, "import sys\nfrom opdesk.cli import main\nsys.exit(main(['decide','w1:approval:1','refused']))")
        assert again.returncode == 1 and "not pending" in again.stdout
        wait_for(lambda: c.execute("SELECT state FROM workflows").fetchone()[0] == "completed")
        n = node_counts(tmp_path)
        assert n["draft"] == 1 and n["notify"] == 1 and n["execute"] == 1
        assert c.execute("SELECT COUNT(*) FROM notices").fetchone()[0] == 1
        assert c.execute("SELECT COUNT(*) FROM drafts").fetchone()[0] == 1
        assert c.execute("SELECT COUNT(*) FROM effects").fetchone()[0] == 1
    finally:
        p2.kill()


def test_m1_05_replayed_nonce_refused(tmp_path):
    r = driver(tmp_path, OPEN % start_args() + """app.runner.start('run-1','p1','w1',{})
c=app.op.conn
while c.execute("select state from workflows").fetchone()[0]!='waiting': time.sleep(0.05)
aid='w1:approval:1'; h=c.execute('select action_hash from approvals').fetchone()[0]
proof=owner.sign(app.op.dir,('approval',aid,'refused',h),nonce='fixed-nonce')
print('first', app.runner.decide(aid,'refused',proof))
import sqlite3
try:
    print('replay', app.runner.decide(aid,'refused',proof))
except sqlite3.IntegrityError as e:
    print('replay refused', e)
app.shutdown()
""")
    assert "first True" in r.stdout and ("replay False" in r.stdout or "replay refused" in r.stdout), r.stdout + r.stderr


@pytest.mark.parametrize("tool_name,args", [
    ("start_session", start_args()),
    ("deliver", {"event_id": "ev-x", "kind": "tick", "virtual_now": "2026-01-05T09:00:00Z", "payload": {}}),
    ("stop", {"stop_id": "st-x", "reason": "r", "virtual_now": "2026-01-05T09:30:00Z"})])
def test_m1_11_kill_after_answer_commit_before_return(tmp_path, tool_name, args):
    if tool_name != "start_session":
        p0 = Proc(tmp_path); tool(p0.url, "start_session", start_args()); p0.kill()
    p = Proc(tmp_path, OPDESK_CRASH_AT=f"{tool_name}:after_commit")
    with pytest.raises(Exception):
        tool(p.url, tool_name, args, timeout=10)                  # the process died before answering
    assert p.wait_exit() == 77
    p2 = Proc(tmp_path, OPDESK_WORKERS=0)
    try:
        stored = db(tmp_path).execute("SELECT response_json FROM request_claims WHERE tool=?", (tool_name,)).fetchone()[0]
        import json
        again = tool(p2.url, tool_name, args)
        assert again == json.loads(stored)
        c = db(tmp_path)
        if tool_name == "deliver":
            assert c.execute("SELECT COUNT(*) FROM jobs WHERE ref='ev-x'").fetchone()[0] == 1
            assert c.execute("SELECT state FROM jobs WHERE ref='ev-x'").fetchone()[0] == "queued"
        if tool_name == "start_session":
            assert c.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 1
        if tool_name == "stop":
            assert c.execute("SELECT COUNT(*) FROM stops").fetchone()[0] == 1
    finally:
        p2.kill()
