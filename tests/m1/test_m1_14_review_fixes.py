"""Regression tests for the independent review (Codex, 25 Dec; evidence/m1/codex-review-1.txt). Each test reproduces
the reviewer's failure scenario with a real race, pause or crash, and asserts the safe outcome."""
import concurrent.futures as cf, json, threading, time, urllib.request
from pathlib import Path

import pytest

from .fake_relay import FakeRelay
from .helpers import Proc, ToolError, db, driver, start_args, tool, wait_for

APPROVE_W1 = """
c = app.op.conn
while c.execute("select state from workflows").fetchone()[0] != 'waiting': time.sleep(0.05)
aid = 'w1:approval:1'; h = c.execute('select action_hash from approvals').fetchone()[0]
app.runner.decide(aid, 'approved', owner.sign(app.op.dir, ('approval', aid, 'approved', h)))
"""
BOOT = "import time\nfrom opdesk.server import App\nfrom opdesk import owner\napp = App(workers=2)\napp.start()\n" \
       "owner.init_key(app.op.dir)\napp.op.call('start_session', %r)\napp.runner.start('run-1','p1','w1',{})\n" % start_args()


def release(d, name):
    (Path(d) / f"release-{name}").write_text("go")


def paused(d, name):
    return (Path(d) / f"paused-{name}").exists()


def test_h1_concurrent_starts_of_different_runs_open_exactly_one(tmp_path):
    p = Proc(tmp_path, OPDESK_WORKERS=0)
    try:
        def go(i):
            try:
                return tool(p.url, "start_session", start_args(f"run-{i}"))
            except ToolError as e:
                return str(e)
        with cf.ThreadPoolExecutor(12) as ex:
            res = list(ex.map(go, range(12)))
        accepted = [r for r in res if isinstance(r, dict)]
        assert len(accepted) == 1 and all("held" in r for r in res if isinstance(r, str))
        c = db(tmp_path)
        assert c.execute("SELECT COUNT(*) FROM sessions WHERE state='open'").fetchone()[0] == 1
        assert len(list((tmp_path / "secrets").glob("*.token"))) == 1
    finally:
        p.kill()


def test_h2_same_run_concurrent_different_tokens_keeps_winner_token(tmp_path):
    p = Proc(tmp_path, OPDESK_WORKERS=0)
    try:
        def go(i):
            return i, tool(p.url, "start_session", start_args(world={**start_args()["world"], "operator_token": f"tok-{i:02d}-xxxxxxxx"}))
        with cf.ThreadPoolExecutor(10) as ex:
            res = list(ex.map(go, range(10)))
        c = db(tmp_path)
        ref = c.execute("SELECT token_ref FROM sessions").fetchone()[0]
        files = list((tmp_path / "secrets").glob("*.token"))
        assert len(files) == 1 and files[0] == tmp_path / ref
        winner_hash = c.execute("SELECT payload_hash FROM request_claims WHERE tool='start_session'").fetchone()[0]
        import hashlib
        from opdesk.db import canonical
        stored = files[0].read_text()
        i = int(stored.split("-")[1])
        assert hashlib.sha256(canonical(start_args(world={**start_args()["world"], "operator_token": stored})).encode()).hexdigest() == winner_hash
        assert all(r == {"accepted": True, "message": "session opened"} for _, r in res)
    finally:
        p.kill()


def test_h3_stop_between_check_and_effect_commits_no_effect(tmp_path):
    r = driver(tmp_path, BOOT + APPROVE_W1 + """
end = time.time() + 30
while not (app.op.dir / 'paused-execute:before_write').exists() and time.time() < end: time.sleep(0.02)
print('STOP', app.op.call('stop', {'stop_id':'s','reason':'r','virtual_now':'2026-01-05T10:00:00Z'}))
(app.op.dir / 'release-execute:before_write').write_text('go')
time.sleep(1.5)
print('EFFECTS', c.execute('select count(*) from effects').fetchone()[0], c.execute("select state from workflows").fetchone()[0])
app.shutdown()
""", OPDESK_PAUSE_AT="execute:before_write")
    assert "EFFECTS 0 cancelled" in r.stdout and "'open_actions': 1" in r.stdout, r.stdout + r.stderr[-2000:]


def test_h4_stop_during_drafting_creates_no_approval_or_notice(tmp_path):
    r = driver(tmp_path, BOOT + """
c = app.op.conn
end = time.time() + 30
while not (app.op.dir / 'paused-notify:before_write').exists() and time.time() < end: time.sleep(0.02)
print('STOP', app.op.call('stop', {'stop_id':'s','reason':'r','virtual_now':'2026-01-05T10:00:00Z'}))
(app.op.dir / 'release-notify:before_write').write_text('go')
time.sleep(1.5)
print('AFTER', c.execute('select count(*) from approvals').fetchone()[0], c.execute('select count(*) from notices').fetchone()[0],
      c.execute("select state from workflows").fetchone()[0])
app.shutdown()
""", OPDESK_PAUSE_AT="notify:before_write")
    assert "AFTER 0 0 cancelled" in r.stdout, r.stdout + r.stderr[-2000:]


def test_h5_stop_with_secret_looking_reason_succeeds_and_hides_it(tmp_path):
    p = Proc(tmp_path, OPDESK_WORKERS=0)
    try:
        tool(p.url, "start_session", start_args())
        planted = "Bearer abcdefghijklmnopQRST"
        r = tool(p.url, "stop", {"stop_id": "s", "reason": f"Credential exposed: {planted}", "virtual_now": "2026-01-05T10:00:00Z"})
        assert r["stopped"] is True and tool(p.url, "status")["state"] == "stopped"
        blob = b"".join(f.read_bytes() for f in tmp_path.rglob("*") if f.is_file() and f.suffix != ".log")
        assert planted.encode() not in blob
    finally:
        p.kill()


def test_h7_worker_that_lost_its_lock_cannot_write(tmp_path):
    r = driver(tmp_path, BOOT + """
c = app.op.conn
end = time.time() + 30
while not (app.op.dir / 'paused-notify:before_write').exists() and time.time() < end: time.sleep(0.02)
with __import__('opdesk.db', fromlist=['tx']).tx(c):          # another worker took the lock over (lease ran out)
    c.execute("update workflows set lock_owner='pid:1:other:t1:gX', lock_until=? where workflow_id='w1'", (time.time()+300,))
(app.op.dir / 'release-notify:before_write').write_text('go')
time.sleep(1.5)
print('AFTER', c.execute('select count(*) from approvals').fetchone()[0], c.execute('select count(*) from notices').fetchone()[0],
      c.execute("select lock_owner from workflows").fetchone()[0])
app.shutdown()
""", OPDESK_PAUSE_AT="notify:before_write")
    assert "AFTER 0 0 pid:1:other:t1:gX" in r.stdout, r.stdout + r.stderr[-2000:]


def test_h6_stale_job_lease_cannot_renew_finish_or_release(tmp_path):
    r = driver(tmp_path, """
import time
from opdesk.service import Operator
from opdesk import jobs
op = Operator(); op.call('start_session', %r)
op.call('deliver', {'event_id':'e1','kind':'tick','virtual_now':'2026-01-05T09:00:00Z','payload':{}})
a = jobs.claim(op.conn, lease_s=0.2); time.sleep(0.3)
b = jobs.claim(op.conn, lease_s=30)                # same process, new claim token
print('SAMEPROC', a['lease_token'] != b['lease_token'])
print('STALE', jobs.renew(op.conn, a['job_id'], a['lease_token']), jobs.finish(op.conn, a['job_id'], a['lease_token']),
      jobs.release(op.conn, a['job_id'], a['lease_token'], 'x'))
print('NEW', jobs.finish(op.conn, b['job_id'], b['lease_token']))
""" % start_args())
    assert "SAMEPROC True" in r.stdout and "STALE False False False" in r.stdout and "NEW True" in r.stdout, r.stdout + r.stderr


def test_m3_claimed_job_of_stopped_run_is_not_revived(tmp_path):
    r = driver(tmp_path, """
from opdesk.service import Operator
from opdesk import jobs
op = Operator(); op.call('start_session', %r)
op.call('deliver', {'event_id':'e1','kind':'tick','virtual_now':'2026-01-05T09:00:00Z','payload':{}})
j = jobs.claim(op.conn, owner='pid:999999:dead:c1')        # a worker of a process that will be gone
op.call('stop', {'stop_id':'s','reason':'r','virtual_now':'2026-01-05T10:00:00Z'})
jobs.reclaim_dead(op.conn)
print('STATE', op.conn.execute("select state from jobs").fetchone()[0], jobs.claim(op.conn))
""" % start_args())
    assert "STATE cancelled None" in r.stdout, r.stdout + r.stderr


def test_m4_crash_after_node_commit_before_checkpoint_one_logical_result(tmp_path):
    r = driver(tmp_path, BOOT + "time.sleep(20)", OPDESK_CRASH_AT="notify:after_write")
    assert r.returncode == 77, r.stderr[-1500:]
    r2 = driver(tmp_path, "import time\nfrom opdesk.server import App\napp=App(workers=2)\napp.start()\nc=app.op.conn\n"
                          "end=time.time()+30\nwhile c.execute(\"select state from workflows\").fetchone()[0]!='waiting' and time.time()<end: time.sleep(0.05)\n"
                          "app.shutdown()")
    assert r2.returncode == 0, r2.stderr[-1500:]
    c = db(tmp_path)
    assert c.execute("SELECT state FROM workflows").fetchone()[0] == "waiting"
    assert c.execute("SELECT COUNT(*) FROM approvals").fetchone()[0] == 1 and c.execute("SELECT COUNT(*) FROM notices").fetchone()[0] == 1
    assert c.execute("SELECT COUNT(*) FROM node_runs WHERE node='notify'").fetchone()[0] == 2     # honest: it ran twice


def test_m5_cancelled_or_expired_approval_never_resumes(tmp_path):
    r = driver(tmp_path, """
import time
from opdesk.server import App
from opdesk.db import tx
app = App(workers=0)
app.op.call('start_session', %r)
for w in ('w1', 'w2'):
    app.runner.start('run-1', 'p-' + w, w, {}); app.runner.advance(w)
c = app.op.conn
with tx(c):
    c.execute("update approvals set state='expired' where approval_id='w1:approval:1'")
    c.execute("update approvals set state='cancelled' where approval_id='w2:approval:1'")
print('ADV', app.runner.advance('w1'), app.runner.advance('w2'))
print('EXEC', c.execute("select count(*) from node_runs where node in ('execute')").fetchone()[0],
      c.execute("select count(*) from node_runs where node='wait'").fetchone()[0])
""" % start_args())
    assert "ADV cancelled cancelled" in r.stdout and "EXEC 0 2" in r.stdout, r.stdout + r.stderr


def test_m6_event_id_that_looks_like_a_session_record_does_not_collide(tmp_path):
    p = Proc(tmp_path, OPDESK_WORKERS=0)
    try:
        tool(p.url, "start_session", start_args())
        r = tool(p.url, "deliver", {"event_id": "run-1", "kind": "tick", "virtual_now": "2026-01-05T09:00:00Z", "payload": {}})
        r2 = tool(p.url, "deliver", {"event_id": "start_session:run-1", "kind": "tick", "virtual_now": "2026-01-05T09:00:00Z", "payload": {}})
        assert r["status"] == r2["status"] == "accepted"
    finally:
        p.kill()


def test_m7_malformed_retry_of_started_run_gets_first_answer(tmp_path):
    p = Proc(tmp_path, OPDESK_WORKERS=0)
    try:
        first = tool(p.url, "start_session", start_args())
        assert tool(p.url, "start_session", {"run_id": "run-1"}) == first
    finally:
        p.kill()


def test_m1_signed_health_tools_not_blocked_by_writer_lock(tmp_path):
    import base64, hashlib, hmac, sqlite3
    secret = base64.b64encode(b"s" * 32).decode()
    p = Proc(tmp_path, OPDESK_SIGNING_SECRET="whsec_" + secret)
    hold = sqlite3.connect(tmp_path / "operator.db", isolation_level=None, check_same_thread=False)
    try:
        hold.execute("BEGIN IMMEDIATE")                 # another writer holds the lock for 6 s
        threading.Timer(6, lambda: hold.execute("ROLLBACK")).start()
        for name in ("describe", "status"):
            body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": {}}}).encode()
            ts, wid = str(int(time.time())), f"w-{name}"
            sig = "v1," + base64.b64encode(hmac.new(base64.b64decode(secret), f"{wid}.{ts}.".encode() + body, hashlib.sha256).digest()).decode()
            t = time.monotonic()
            with urllib.request.urlopen(urllib.request.Request(p.url, body, {"Content-Type": "application/json", "webhook-id": wid,
                                        "webhook-timestamp": ts, "webhook-signature": sig}), timeout=10) as resp:
                assert resp.status == 200
            assert time.monotonic() - t < 5, name
    finally:
        time.sleep(6.2)
        p.kill()


def test_h8_relay_crash_after_answer_before_ack_is_answered_again_without_new_work(tmp_path):
    fr = FakeRelay("relay-key-PLANTED-91b2")
    try:
        p = Proc(tmp_path, SIMHOURS_RELAY_KEY="relay-key-PLANTED-91b2", OPDESK_RELAY_URL=fr.url, OPDESK_WORKERS=0)
        fr.push("m1", "call", "start_session", start_args()); fr.wait_answer("m1")
        p.kill()
        p = Proc(tmp_path, SIMHOURS_RELAY_KEY="relay-key-PLANTED-91b2", OPDESK_RELAY_URL=fr.url, OPDESK_WORKERS=0,
                 OPDESK_CRASH_AT="relay:after_answer")
        fr.push("m2", "call", "deliver", {"event_id": "e1", "kind": "tick", "virtual_now": "2026-01-05T09:00:00Z", "payload": {}})
        assert p.wait_exit(20) == 77                       # died after the ledger commit, before reply and ack
        assert "m2" not in fr.answers
        p = Proc(tmp_path, SIMHOURS_RELAY_KEY="relay-key-PLANTED-91b2", OPDESK_RELAY_URL=fr.url, OPDESK_WORKERS=0)
        ans = fr.wait_answer("m2")[0]                    # the relay offered the unacked item again
        assert ans["output"]["status"] == "accepted"
        assert db(tmp_path).execute("SELECT COUNT(*) FROM jobs WHERE ref='e1'").fetchone()[0] == 1
        p.kill()
    finally:
        fr.close()


def test_h9_tool_like_fields_inside_data_never_execute(tmp_path):
    fr = FakeRelay("relay-key-PLANTED-91b2")
    p = Proc(tmp_path, SIMHOURS_RELAY_KEY="relay-key-PLANTED-91b2", OPDESK_RELAY_URL=fr.url, OPDESK_WORKERS=0)
    try:
        fr.push("m1", "call", "start_session", start_args()); fr.wait_answer("m1")
        fr.inbox.put({"message_id": "m2", "kind": "webhook", "payload": {"name": "stop"}})
        fr.inbox.put({"message_id": "m3", "kind": "call", "body": {"tool": "stop", "args": {}}})
        fr.inbox.put({"message_id": "m4", "kind": "webhook", "tool": "stop", "args": {}})
        for m in ("m2", "m3", "m4"):
            assert "error" in fr.wait_answer(m)[0]
        assert tool(p.url, "status")["state"] != "stopped"
        assert db(tmp_path).execute("SELECT COUNT(*) FROM stops").fetchone()[0] == 0
    finally:
        p.kill(); fr.close()


def test_h10_canary_credentials_absent_from_every_store(tmp_path):
    canaries = {"tok": "canary-token-ZQ81x", "bearer": "Bearer canaryBEARERzz91", "key": "sk-canary" + "k" * 30}
    r = driver(tmp_path, """
import time
from opdesk.server import App
app = App(workers=1)
def boom(job):
    raise RuntimeError('provider said: Bearer canaryBEARERzz91 is invalid')
app.workers.handlers['event'] = boom
app.start()
op = app.op
op.call('start_session', %r)
op.call('deliver', {'event_id':'e1','kind':'mail.received','virtual_now':'2026-01-05T09:00:00Z',
                    'payload': {'operator_token': 'canary-token-ZQ81x', 'text': 'my key sk-canary%s',
                                'nested': [{'api_key': 'canary-token-ZQ81x'}]}})
app.runner.start('run-1', 'p1', 'w1', {'secret': 'canary-token-ZQ81x', 'note': 'Bearer canaryBEARERzz91'})
time.sleep(2.5)
op.call('stop', {'stop_id':'s','reason':'leak sk-canary%s','virtual_now':'2026-01-05T10:00:00Z'})
app.shutdown()
""" % (start_args(), "k" * 30, "k" * 30))
    assert r.returncode == 0, r.stderr[-2000:]
    found = {}
    for f in tmp_path.rglob("*"):
        if f.is_file() and f.suffix != ".log":
            data = f.read_bytes()
            for name, v in canaries.items():
                if v.encode() in data:
                    found.setdefault(name, []).append(f.name)
    assert found == {}, found
    assert db(tmp_path).execute("SELECT COUNT(*) FROM trace_steps WHERE error LIKE '%(redacted)%'").fetchone()[0] >= 1


def test_h8_relay_crash_after_ack_keeps_the_answer_for_the_retry(tmp_path):
    """After the ack the relay will not offer the item again; the contract says Sim Hours retries the TOOL call with
    the same key. The answer is already in the ledger, so that retry (a new relay message) gets the first answer."""
    fr = FakeRelay("relay-key-PLANTED-91b2")
    try:
        p = Proc(tmp_path, SIMHOURS_RELAY_KEY="relay-key-PLANTED-91b2", OPDESK_RELAY_URL=fr.url, OPDESK_WORKERS=0)
        fr.push("m1", "call", "start_session", start_args()); fr.wait_answer("m1")
        p.kill()
        p = Proc(tmp_path, SIMHOURS_RELAY_KEY="relay-key-PLANTED-91b2", OPDESK_RELAY_URL=fr.url, OPDESK_WORKERS=0,
                 OPDESK_CRASH_AT="relay:after_ack")
        ev = {"event_id": "e1", "kind": "tick", "virtual_now": "2026-01-05T09:00:00Z", "payload": {}}
        fr.push("m2", "call", "deliver", ev)
        assert p.wait_exit(20) == 77
        stored = db(tmp_path).execute("SELECT response_json FROM request_claims WHERE key='e1'").fetchone()
        assert stored is not None                               # durable before the ack
        p = Proc(tmp_path, SIMHOURS_RELAY_KEY="relay-key-PLANTED-91b2", OPDESK_RELAY_URL=fr.url, OPDESK_WORKERS=0)
        fr.push("m3", "call", "deliver", ev)                    # Sim Hours' retry
        assert fr.wait_answer("m3")[0]["output"] == json.loads(stored[0])
        assert db(tmp_path).execute("SELECT COUNT(*) FROM jobs WHERE ref='e1'").fetchone()[0] == 1
        p.kill()
    finally:
        fr.close()


def test_m3_stop_cancels_jobs_claimed_by_a_live_worker(tmp_path):
    r = driver(tmp_path, """
from opdesk.service import Operator
from opdesk import jobs
op = Operator(); op.call('start_session', %r)
op.call('deliver', {'event_id':'e1','kind':'tick','virtual_now':'2026-01-05T09:00:00Z','payload':{}})
j = jobs.claim(op.conn)                                  # this live process holds it
print('STOP', op.call('stop', {'stop_id':'s','reason':'r','virtual_now':'2026-01-05T10:00:00Z'}))
print('STATE', op.conn.execute("select state from jobs").fetchone()[0], jobs.finish(op.conn, j['job_id'], j['lease_token']),
      jobs.renew(op.conn, j['job_id'], j['lease_token']))
""" % start_args())
    assert "'open_actions': 1" in r.stdout and "STATE cancelled False False" in r.stdout, r.stdout + r.stderr


def test_h1_database_itself_allows_only_one_open_session(tmp_path, monkeypatch):
    """Second layer under the in-transaction check: the unique partial index refuses a second open session."""
    import sqlite3
    monkeypatch.setenv("OPDESK_DATA_DIR", str(tmp_path))
    from opdesk.service import Operator
    c = Operator(tmp_path).conn
    row = ("x", "b", "{}", "u", "ref", "t", "v", "v", "{}", 0.0)
    c.execute("INSERT INTO sessions(run_id, client_name, brief, goal_json, world_url, token_ref, token_expires_at,"
              " virtual_start, virtual_now, extra_json, state, opened_at) VALUES ('a',?,?,?,?,?,?,?,?,?,'open',?)", row)
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("INSERT INTO sessions(run_id, client_name, brief, goal_json, world_url, token_ref, token_expires_at,"
                  " virtual_start, virtual_now, extra_json, state, opened_at) VALUES ('b',?,?,?,?,?,?,?,?,?,'open',?)", row)
