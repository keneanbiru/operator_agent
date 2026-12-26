"""Regression tests for the second independent review (Codex, 25 Dec; evidence/m1/codex-review-2.txt)."""
import hashlib, json, sqlite3, threading, time, urllib.request
from pathlib import Path

import pytest

from .fake_relay import FakeRelay
from .helpers import Proc, ToolError, db, driver, rpc, start_args, tool, wait_for

KEY = "relay-key-PLANTED-91b2"


def test_n1_applied_migrations_are_immutable(root):
    """Schema changes must go into a NEW migration; an applied one never changes (pinned hashes)."""
    import sys
    sys.path.insert(0, str(root / "src"))
    from opdesk.db import MIGRATIONS
    pinned = {"001_m1_core": "9cde4c06268eed346bdcaeefd56d44e277c6dcf90529e23ef61351295e63774d",
              "002_m1_relay_backoff": "0a55ca72b333f62ed6b73b316d1fdde28dc299e8d4e6d3223f9d5b96ed0a810a",
              "003_identity_version": "5a76e6cfb5dc95809a5b220e2babd55d34743f5e0de4116f56f653689c070bb1",
              # pinned at M2 close (25 Dec); edited in place only while no persistent database had applied it
              "004_m2_authority": "cf8e66ae4744f98629f69fb73c5f0dab6b55d424f44a36a6d0711d31fd5ad0cf",
              "005_m3_registry_changes": "91a2c9d179448ce2de9757fd0e8a4d451f802d286491f68e023ea0e55eca8216",
              "006_m4": "e11a53d949238823816473b8c38e3f32797f949d85a17da914fe01c0150ac370",
              "007_inbound": "8641e0ef96a3e403617dfbc75c222f36687d0e6182d31a7725c566929c94ad4a",
              "008_m5_learning": "28ce17170771913164e04f0a72f02f872fe852a493c4a1d93706ccf0022f538a",
              "009_m7_inquiry_waits": "d7c8472839f8f10ad38abf46b82f3c204dd0a6f576775ebfcc19e497b86ba73a"}
    got = {v: hashlib.sha256(sql.encode()).hexdigest() for v, sql in MIGRATIONS}
    assert {k: got[k] for k in pinned} == pinned and list(got)[:len(pinned)] == list(pinned)


def test_n1_upgrade_from_001_only_database(tmp_path):
    """A database that has only 001 applied upgrades to 002 and keeps its rows."""
    r = driver(tmp_path, """
import sqlite3, time
from opdesk import db
c = db.connect(); c.execute("CREATE TABLE schema_migrations(version TEXT PRIMARY KEY, applied_at REAL NOT NULL)")
v, sql = db.MIGRATIONS[0]
with db.tx(c):
    for st in [s for s in sql.split(";\\n") if s.strip()]: c.execute(st)
    c.execute("INSERT INTO schema_migrations VALUES (?,?)", (v, time.time()))
    c.execute("INSERT INTO jobs(job_key, kind, ref, state, created_at, updated_at) VALUES ('k','event','e','queued',0,0)")
print('APPLIED', db.migrate(c), c.execute('select count(*), max(not_before) from jobs').fetchone()[:])
""")
    assert "APPLIED ['002_m1_relay_backoff', '003_identity_version', '004_m2_authority', '005_m3_registry_changes', '006_m4', '007_inbound', '008_m5_learning', '009_m7_inquiry_waits'] (1, 0.0)" in r.stdout, r.stdout + r.stderr


def test_n2_n3_stale_invocation_cannot_borrow_successor_lock_or_end_the_workflow(tmp_path):
    r = driver(tmp_path, """
import threading, time
from opdesk.server import App
from opdesk.db import tx
from opdesk.workflow import LockLost
app = App(workers=0)
app.op.call('start_session', %r)
app.runner.start('run-1','p1','w1',{})
c = app.op.conn
res = {}
def run(name):
    try:
        res[name] = app.runner.advance('w1')
    except LockLost as e:
        res[name] = 'LockLost'
a = threading.Thread(target=run, args=('A',)); a.start()
d = app.op.dir
while not (d / 'paused-draft:before_write').exists(): time.sleep(0.02)
with tx(c):                                          # A's lease ran out (paused too long)
    c.execute("update workflows set lock_until=? where workflow_id='w1'", (time.time() - 1,))
(d / 'paused-draft:before_write').unlink()
b = threading.Thread(target=run, args=('B',)); b.start()   # B takes the lock with a NEW token, same runner
end = time.time() + 20
while not (d / 'paused-draft:before_write').exists() and time.time() < end: time.sleep(0.02)
(d / 'release-draft:before_write').write_text('go')        # both continue
a.join(30); b.join(30)
print('RES', sorted(res.items()))
print('STATE', c.execute("select state from workflows").fetchone()[0], app.runner.classify('prospect:p1:workflow:w1'),
      c.execute("select count(*) from drafts").fetchone()[0], c.execute("select count(*) from approvals").fetchone()[0])
""" % start_args(), OPDESK_PAUSE_AT="draft:before_write")
    assert "RES [('A', 'LockLost'), ('B', 'waiting')]" in r.stdout, r.stdout + r.stderr[-2500:]
    assert "STATE waiting waiting 1 1" in r.stdout, r.stdout


def test_h5_trace_failure_cannot_undo_stop(tmp_path):
    r = driver(tmp_path, """
from opdesk import service
from opdesk.service import Operator
op = Operator(); op.call('start_session', %r)
service._TRACE_FAIL_FOR_TEST[0] = True
print('STOP', op.call('stop', {'stop_id':'s','reason':'r','virtual_now':'2026-01-05T10:00:00Z'}))
print('STATE', op.status()['state'], op.conn.execute("select count(*) from request_claims where tool='stop'").fetchone()[0],
      op.conn.execute("select count(*) from trace_steps where action='stop_latch'").fetchone()[0])
""" % start_args())
    assert "STOP {'stopped': True, 'open_actions': 0}" in r.stdout and "STATE stopped 1 0" in r.stdout, r.stdout + r.stderr


def _raw_call(url, name, args_json):
    body = ('{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"%s","arguments":%s}}' % (name, args_json)).encode()
    with urllib.request.urlopen(urllib.request.Request(url, body, {"Content-Type": "application/json"}), timeout=20) as r:
        return json.loads(r.read())["result"]


def test_n6_lone_surrogate_cannot_break_stop_or_replays(tmp_path):
    p = Proc(tmp_path, OPDESK_WORKERS=0)
    try:
        start = json.dumps(start_args(client_name="X")).replace('"X"', '"bad \\ud800 name"')
        a = _raw_call(p.url, "start_session", start)
        assert a["isError"] is False and _raw_call(p.url, "start_session", start)["structuredContent"] == a["structuredContent"]
        ev = '{"event_id":"e\\udfff","kind":"tick","virtual_now":"2026-01-05T09:00:00Z","payload":{"t":"\\ud834"}}'
        d1 = _raw_call(p.url, "deliver", ev)
        assert d1["isError"] is False and _raw_call(p.url, "deliver", ev)["structuredContent"] == d1["structuredContent"]
        st = '{"stop_id":"s\\ud800","reason":"broken \\udc00 text","virtual_now":"2026-01-05T10:00:00Z"}'
        s1 = _raw_call(p.url, "stop", st)
        assert s1["isError"] is False and s1["structuredContent"]["stopped"] is True
        assert _raw_call(p.url, "stop", st)["structuredContent"] == s1["structuredContent"]
        assert tool(p.url, "status")["state"] == "stopped"
        assert db(tmp_path).execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1
    finally:
        p.kill()


def test_stop_with_non_object_arguments_still_stops(tmp_path):
    p = Proc(tmp_path, OPDESK_WORKERS=0)
    try:
        tool(p.url, "start_session", start_args())
        r = _raw_call(p.url, "stop", '"not an object"')
        assert r["isError"] is False and r["structuredContent"]["stopped"] is True
        assert tool(p.url, "status")["state"] == "stopped"
    finally:
        p.kill()


def test_n4_reply_lost_after_ack_is_resent_after_restart(tmp_path):
    fr = FakeRelay(KEY)
    try:
        p = Proc(tmp_path, SIMHOURS_RELAY_KEY=KEY, OPDESK_RELAY_URL=fr.url, OPDESK_WORKERS=0)
        fr.push("m1", "call", "start_session", start_args()); fr.wait_answer("m1")
        p.kill()
        p = Proc(tmp_path, SIMHOURS_RELAY_KEY=KEY, OPDESK_RELAY_URL=fr.url, OPDESK_WORKERS=0, OPDESK_CRASH_AT="relay:after_ack")
        fr.push("m2", "call", "deliver", {"event_id": "e1", "kind": "tick", "virtual_now": "2026-01-05T09:00:00Z", "payload": {}})
        assert p.wait_exit(20) == 77 and "m2" not in fr.answers
        assert db(tmp_path).execute("SELECT state FROM relay_replies WHERE message_id='m2'").fetchone()[0] == "pending"
        p = Proc(tmp_path, SIMHOURS_RELAY_KEY=KEY, OPDESK_RELAY_URL=fr.url, OPDESK_WORKERS=0)
        assert fr.wait_answer("m2")[0]["output"]["status"] == "accepted"          # resent by the new process
        wait_for(lambda: db(tmp_path).execute("SELECT state FROM relay_replies WHERE message_id='m2'").fetchone()[0] == "sent")
        p.kill()
    finally:
        fr.close()


def test_n4_transient_failure_is_not_acked_and_is_answered_later(tmp_path):
    fr = FakeRelay(KEY)
    p = Proc(tmp_path, SIMHOURS_RELAY_KEY=KEY, OPDESK_RELAY_URL=fr.url, OPDESK_WORKERS=0)
    hold = sqlite3.connect(tmp_path / "operator.db", isolation_level=None, check_same_thread=False)
    try:
        fr.push("m1", "call", "start_session", start_args()); fr.wait_answer("m1")
        hold.execute("BEGIN IMMEDIATE")                      # writer busy > busy_timeout (10 s): a transient failure
        fr.push("m2", "call", "deliver", {"event_id": "e1", "kind": "tick", "virtual_now": "2026-01-05T09:00:00Z", "payload": {}})
        time.sleep(11.5)
        assert "m2" not in fr.answers                          # no answer was sent for the failed attempt
        hold.execute("ROLLBACK")
        ans = fr.wait_answer("m2", timeout=30)[0]              # offered again, then answered
        assert ans["output"]["status"] == "accepted"
        log = (tmp_path / "relay.jsonl").read_text()
        assert '"not_answered"' in log
    finally:
        p.kill(); fr.close()


def test_n5_health_and_stop_meet_deadlines_while_writes_are_blocked(tmp_path):
    fr = FakeRelay(KEY)
    p = Proc(tmp_path, SIMHOURS_RELAY_KEY=KEY, OPDESK_RELAY_URL=fr.url, OPDESK_WORKERS=0)
    hold = sqlite3.connect(tmp_path / "operator.db", isolation_level=None, check_same_thread=False)
    try:
        fr.push("m0", "call", "start_session", start_args()); fr.wait_answer("m0")
        hold.execute("BEGIN IMMEDIATE")
        threading.Timer(8, lambda: hold.execute("ROLLBACK")).start()
        for i in range(6):
            fr.push(f"w{i}", "call", "deliver", {"event_id": f"e{i}", "kind": "tick", "virtual_now": "2026-01-05T09:00:00Z", "payload": {}})
        t = time.monotonic()
        fr.push("h1", "health"); fr.push("s1", "call", "status"); fr.push("d1", "call", "describe")
        for m in ("h1", "s1", "d1"):
            fr.wait_answer(m, timeout=5)
        assert time.monotonic() - t < 5
        t = time.monotonic()
        fr.push("x1", "call", "stop", {"stop_id": "st", "reason": "r", "virtual_now": "2026-01-05T10:00:00Z"})
        assert fr.wait_answer("x1", timeout=15)[0]["output"]["stopped"] is True
        assert time.monotonic() - t < 15
    finally:
        time.sleep(0.5); p.kill(); fr.close()


def test_n10_health_envelope_cannot_run_a_write_tool(tmp_path):
    fr = FakeRelay(KEY)
    p = Proc(tmp_path, SIMHOURS_RELAY_KEY=KEY, OPDESK_RELAY_URL=fr.url, OPDESK_WORKERS=0)
    try:
        fr.push("m1", "call", "start_session", start_args()); fr.wait_answer("m1")
        fr.inbox.put({"message_id": "m2", "kind": "health", "tool": "stop", "args": {}, "delivery": 1})
        assert "error" in fr.wait_answer("m2")[0]
        assert tool(p.url, "status")["state"] != "stopped"
    finally:
        p.kill(); fr.close()


def test_n8_owner_close_ends_all_work_and_status_is_accurate(tmp_path):
    r = driver(tmp_path, """
from opdesk.server import App
from opdesk import owner, jobs
app = App(workers=0); owner.init_key(app.op.dir)
op = app.op
op.call('start_session', %r)
app.runner.start('run-1','p1','w1',{}); app.runner.advance('w1')          # waiting with a pending approval
op.call('deliver', {'event_id':'e1','kind':'tick','virtual_now':'2026-01-05T09:00:00Z','payload':{}})
op.call('deliver', {'event_id':'e2','kind':'tick','virtual_now':'2026-01-05T09:00:00Z','payload':{}})
j = jobs.claim(op.conn, kinds=['event'])
print('BEFORE', op.status()['state'])
print('CLOSED', op.close_session('run-1', owner.sign(op.dir, ('close_session','run-1','done')), 'done'))
print('AFTER', op.status()['state'], op.in_flight(),
      sorted(set(x[0] for x in op.conn.execute('select state from jobs'))),
      op.conn.execute('select state from workflows').fetchone()[0], op.conn.execute('select state from approvals').fetchone()[0])
aid='w1:approval:1'; h=op.conn.execute('select action_hash from approvals').fetchone()[0]
print('DECIDE', app.runner.decide(aid,'approved',owner.sign(op.dir,('approval',aid,'approved',h))))
print('RECOVER', app.runner.recover())
try:
    app.runner.start('run-1','p2','w2',{}); print('START accepted')
except ValueError:
    print('START refused')
""" % start_args())
    out = r.stdout
    assert "BEFORE working" in out and "CLOSED True" in out, out + r.stderr
    assert "AFTER idle [] ['cancelled'] cancelled cancelled" in out and "DECIDE False" in out, out
    assert "RECOVER 0" in out and "START refused" in out, out


def test_n9_a_locked_workflow_does_not_starve_other_jobs(tmp_path):
    r = driver(tmp_path, """
import time, os
from opdesk.server import App
from opdesk.db import tx
app = App(workers=1)   # one worker: the old code re-claimed the locked job forever
app.op.call('start_session', %r)
app.runner.start('run-1','p1','w1',{})
c = app.op.conn
with tx(c):     # w1 is held by another live process for a long time
    c.execute("update workflows set lock_owner=?, lock_until=? where workflow_id='w1'", (f'pid:{os.getppid()}:x:t1:g1', time.time()+600))
for i in range(2, 6):
    app.runner.start('run-1', f'p{i}', f'w{i}', {})
app.start()
end = time.time() + 30
while time.time() < end and c.execute("select count(*) from workflows where state='waiting'").fetchone()[0] < 4: time.sleep(0.1)
print('WAITING', c.execute("select count(*) from workflows where state='waiting'").fetchone()[0],
      c.execute("select state from workflows where workflow_id='w1'").fetchone()[0])
app.shutdown()
""" % start_args())
    assert "WAITING 4 new" in r.stdout, r.stdout + r.stderr[-2000:]


def test_n7_failed_start_leaves_no_credential_file(tmp_path):
    r = driver(tmp_path, """
from opdesk.service import Operator
op = Operator()
def boom(*a, **k): raise RuntimeError('db failure after the token file was written')
op._open = boom
try:
    op.call('start_session', %r)
except RuntimeError as e:
    print('FAILED', e)
import pathlib
print('FILES', sorted(p.name for p in (op.dir / 'secrets').glob('*')) if (op.dir / 'secrets').exists() else [])
print('RETRY', Operator().call('start_session', %r))
print('FILES2', len(list((op.dir / 'secrets').glob('*.token'))))
""" % (start_args(), start_args()))
    assert "FAILED db failure" in r.stdout and "FILES []" in r.stdout and "FILES2 1" in r.stdout, r.stdout + r.stderr
