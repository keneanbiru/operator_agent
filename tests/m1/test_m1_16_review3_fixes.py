"""Regression tests for the third independent review (Codex, 25 Dec; evidence/m1/codex-review-3.txt)."""
import base64, hashlib, hmac, json, sqlite3, time, urllib.request

from .fake_relay import FakeRelay
from .helpers import Proc, db, driver, start_args, tool, wait_for

KEY = "relay-key-PLANTED-91b2"
TICK = {"kind": "tick", "virtual_now": "2026-01-05T09:00:00Z", "payload": {}}


def _raw(url, name, args_json, headers=None):
    body = ('{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"%s","arguments":%s}}' % (name, args_json)).encode()
    req = urllib.request.Request(url, body, {"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())["result"]


def test_h14_distinct_ids_never_share_an_answer(tmp_path):
    """'\\ud800' and '?' (and '\\ufffd', and the literal marker text) are four different events."""
    p = Proc(tmp_path, OPDESK_WORKERS=0)
    try:
        tool(p.url, "start_session", start_args())
        ids = ['"\\ud800"', '"?"', '"\\ufffd"', '"~sur:\\\\ud800"']
        for i in ids:
            body = json.dumps(TICK)[:-1] + ', "event_id": %s}' % i
            r = _raw(p.url, "deliver", body)
            assert r["isError"] is False and r["structuredContent"]["status"] == "accepted", (i, r)
        assert db(tmp_path).execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 4
        assert db(tmp_path).execute("SELECT COUNT(DISTINCT key) FROM request_claims WHERE tool='deliver'").fetchone()[0] == 4
    finally:
        p.kill()


def test_h14_payload_keys_do_not_merge(tmp_path):
    r = driver(tmp_path, """
from opdesk.service import clean, idkey
print('KEYS', len(clean({'\\ud800': 1, '?': 2, '\\ufffd': 3})), idkey('\\ud800') != idkey('?'), idkey('~sur:x') != idkey('~esc:~sur:x'))
""")
    assert "KEYS 3 True True" in r.stdout, r.stdout + r.stderr


def test_h11_failing_optional_steps_still_store_the_first_answer(tmp_path):
    """The stop row and trace fail; the stop and its first answer still commit, and a retry after a new run opened
    replays it instead of stopping the new run."""
    r = driver(tmp_path, """
from opdesk import service, owner
from opdesk.service import Operator
op = Operator(); owner.init_key(op.dir)
op.call('start_session', %r)
from opdesk.db import tx
with tx(op.conn):   # a real failure of the optional audit row: one with this stop_id already exists
    op.conn.execute("insert into stops(stop_id, reason, virtual_now, run_ids, at) values ('s1','old','','[]',0)")
service._TRACE_FAIL_FOR_TEST[0] = True      # and the trace fails too
print('STOP1', op.call('stop', {'stop_id':'s1','reason':'r','virtual_now':'2026-01-05T10:00:00Z'}))
service._TRACE_FAIL_FOR_TEST[0] = False
print('CLAIM', op.conn.execute("select count(*) from request_claims where tool='stop' and key='s1'").fetchone()[0])
op.call('start_session', %r)
print('RETRY', op.call('stop', {'stop_id':'s1','reason':'r','virtual_now':'2026-01-05T10:00:00Z'}))
print('RUN2', op.conn.execute("select state from sessions where run_id='run-2'").fetchone()[0])
""" % (start_args(), start_args(run_id="run-2")))
    out = r.stdout
    assert "STOP1 {'stopped': True, 'open_actions': 0}" in out and "CLAIM 1" in out, out + r.stderr
    assert "RUN2 open" in out, out


def test_h11_stop_that_cannot_commit_raises_and_stops_nothing_half(tmp_path):
    """With the database locked past busy_timeout the stop raises (the caller retries); no unrecorded stop happens."""
    p = Proc(tmp_path, OPDESK_WORKERS=0)
    hold = sqlite3.connect(tmp_path / "operator.db", isolation_level=None, check_same_thread=False)
    try:
        tool(p.url, "start_session", start_args())
        hold.execute("BEGIN IMMEDIATE")
        r = _raw(p.url, "stop", '{"stop_id":"s1","reason":"r","virtual_now":"2026-01-05T10:00:00Z"}')
        assert r["isError"] is True
        hold.execute("ROLLBACK")
        assert tool(p.url, "status")["state"] != "stopped"
        assert tool(p.url, "stop", {"stop_id": "s1", "reason": "r", "virtual_now": "2026-01-05T10:00:00Z"})["stopped"] is True
        assert tool(p.url, "status")["state"] == "stopped"
    finally:
        hold.close(); p.kill()


def _sig(secret_b64, wid, ts, body):
    return "v1," + base64.b64encode(hmac.new(base64.b64decode(secret_b64), f"{wid}.{ts}.".encode() + body,
                                             hashlib.sha256).digest()).decode()


def test_h13_signed_stop_has_no_extra_database_wait(tmp_path):
    secret = base64.b64encode(b"k" * 32).decode()
    p = Proc(tmp_path, OPDESK_SIGNING_SECRET="whsec_" + secret, OPDESK_WORKERS=0)
    try:
        for i, (name, args) in enumerate([("start_session", start_args()),
                                          ("stop", {"stop_id": "s", "reason": "r", "virtual_now": "2026-01-05T10:00:00Z"})]):
            body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}).encode()
            ts = str(int(time.time()))
            h = {"Content-Type": "application/json", "webhook-id": f"w{i}", "webhook-timestamp": ts,
                 "webhook-signature": _sig(secret, f"w{i}", ts, body)}
            with urllib.request.urlopen(urllib.request.Request(p.url, body, h), timeout=30) as r:
                assert json.loads(r.read())["result"]["isError"] is False
        assert [r[0] for r in db(tmp_path).execute("SELECT id FROM webhook_ids ORDER BY id")] == ["w0"]
    finally:
        p.kill()


def test_h12_redelivered_message_replays_its_stored_answer(tmp_path):
    """A held start is answered session_held; the open run is closed; the SAME message is offered again: it gets the
    stored answer and the run is NOT opened by the redelivery."""
    fr = FakeRelay(KEY)
    p = Proc(tmp_path, SIMHOURS_RELAY_KEY=KEY, OPDESK_RELAY_URL=fr.url, OPDESK_WORKERS=0)
    try:
        fr.push("m1", "call", "start_session", start_args()); fr.wait_answer("m1")
        fr.push("m2", "call", "start_session", start_args(run_id="run-2"))
        first = fr.wait_answer("m2")[0]
        assert first["error"]["code"] == "session_held"
        driver(tmp_path, """
from opdesk.service import Operator
from opdesk import owner
op = Operator(); owner.init_key(op.dir)
print(op.close_session('run-1', owner.sign(op.dir, ('close_session','run-1','x')), 'x'))""")
        fr.inbox.put({"message_id": "m2", "kind": "call", "tool": "start_session", "args": start_args(run_id="run-2"), "delivery": 2})
        again = fr.wait_answer("m2", n=2)[1]
        assert again == first
        assert db(tmp_path).execute("SELECT COUNT(*) FROM sessions WHERE run_id='run-2'").fetchone()[0] == 0
    finally:
        p.kill(); fr.close()


def test_m8_unknown_reply_is_retried_without_restart_and_expired_is_final(tmp_path):
    fr = FakeRelay(KEY)
    p = Proc(tmp_path, SIMHOURS_RELAY_KEY=KEY, OPDESK_RELAY_URL=fr.url, OPDESK_WORKERS=0)
    try:
        fr.push("m1", "call", "start_session", start_args()); fr.wait_answer("m1")
        fr.reply_statuses[:] = ["unknown", "unknown"]     # resent by the running process after 4 s, then 8 s
        fr.push("m2", "call", "deliver", {"event_id": "e1", **TICK})
        wait_for(lambda: (db(tmp_path).execute("SELECT state FROM relay_replies WHERE message_id='m2'").fetchone() or [None])[0]
                 == "sent", timeout=30)
        assert len(fr.answers["m2"]) >= 3
        fr.reply_statuses[:] = ["expired", "expired"]
        fr.push("m3", "call", "deliver", {"event_id": "e2", **TICK})
        wait_for(lambda: (db(tmp_path).execute("SELECT state FROM relay_replies WHERE message_id='m3'").fetchone() or [None])[0] == "failed")
        n = len(fr.answers["m3"])
        time.sleep(6)
        assert len(fr.answers["m3"]) == n                            # never re-sent after 'expired'
    finally:
        p.kill(); fr.close()


def test_m9_saved_input_survives_a_crash_before_the_first_checkpoint(tmp_path):
    script = """
from opdesk.server import App
app = App(workers={w})
{body}
"""
    r = driver(tmp_path, script.format(body="""
app.op.call('start_session', %r)
app.runner.start('run-1','p1','w1',{'company':'Acme','note':'keep me'})
app.runner.advance('w1')""" % start_args(), w=0), OPDESK_CRASH_AT="workflow:before_first_invoke")
    assert r.returncode == 77, r.stdout + r.stderr
    r = driver(tmp_path, script.format(body="""
app.start()
import time
end = time.time() + 20
while time.time() < end and app.runner.classify('prospect:p1:workflow:w1') != 'waiting': time.sleep(0.1)
import hashlib, json
from opdesk.db import canonical
want = hashlib.sha256(canonical({'company':'Acme','note':'keep me'}).encode()).hexdigest()
rows = [json.loads(r[0]) for r in app.op.conn.execute("select context_json from trace_steps where action='input_loaded'")]
print('INPUT', [r.get('input_hash') == want for r in rows], 'in_state', 'saved_input' in app.runner.graph.get_state(app.runner._config('prospect:p1:workflow:w1')).values)
ck = b''.join(f.read_bytes() for f in app.op.dir.glob('checkpoints.db*'))
print('CKPT_HAS_TEXT', len(ck) > 0 and b'keep me' in ck)
app.shutdown()""", w=1))
    assert "INPUT [True] in_state False" in r.stdout and "CKPT_HAS_TEXT False" in r.stdout, r.stdout + r.stderr[-2000:]


def test_m10_h6_h7_expired_holders_change_nothing(tmp_path):
    r = driver(tmp_path, """
import time
from opdesk.server import App
from opdesk import jobs
from opdesk.db import tx
from opdesk.workflow import LockLost
app = App(workers=0)
op, rn = app.op, app.runner
op.call('start_session', %r)
rn.start('run-1','p1','w1',{})
tok = rn._lock('w1'); c = op.conn
with tx(c): c.execute("update workflows set lock_until=? where workflow_id='w1'", (time.time()-1,))
try:
    rn._set_state('w1', 'running', tok); print('SET allowed')
except LockLost: print('SET refused')
with tx(c): n = c.execute("UPDATE workflows SET lock_until=? WHERE workflow_id=? AND lock_owner=? AND lock_until >= ?",
                          (time.time()+60, 'w1', tok, time.time())).rowcount
print('RENEW', n)
try:
    rn.saver.put(rn._config('prospect:p1:workflow:w1', tok) | {}, {}, {}, {}); print('PUT allowed')
except LockLost: print('PUT refused')
j = jobs.claim(c, kinds=['workflow'], lease_s=0.1); time.sleep(0.3)
print('FINISH', jobs.finish(c, j['job_id'], j['lease_token']), 'RELEASE', jobs.release(c, j['job_id'], j['lease_token'], 'x'),
      'STATE', c.execute('select state from jobs where job_id=?', (j['job_id'],)).fetchone()[0])
""" % start_args())
    assert "SET refused" in r.stdout and "RENEW 0" in r.stdout and "PUT refused" in r.stdout, r.stdout + r.stderr
    assert "FINISH False RELEASE False STATE claimed" in r.stdout, r.stdout


def test_n7_crash_after_token_file_is_swept_at_next_start(tmp_path):
    r = driver(tmp_path, """
from opdesk.service import Operator
Operator().call('start_session', %r)""" % start_args(), OPDESK_CRASH_AT="start_session:after_token_file")
    assert r.returncode == 77
    assert len(list((tmp_path / "secrets").glob("*.token"))) == 1
    p = Proc(tmp_path, OPDESK_WORKERS=0)
    try:
        assert list((tmp_path / "secrets").glob("*.token*")) == []
        tool(p.url, "start_session", start_args())
        assert len(list((tmp_path / "secrets").glob("*.token"))) == 1
    finally:
        p.kill()


def test_h10_printed_tracebacks_are_redacted(tmp_path, root):
    """Every traceback the operator prints goes through redaction; none is printed raw."""
    import re
    raw = [str(p) for p in (root / "src").rglob("*.py")
           if p.name != "redact.py" and re.search(r"traceback\.print_exc\(", p.read_text())]     # redact.py: the wrapper
    assert raw == []
    secret = "sk-" + "Q" * 30
    r = driver(tmp_path, """
from opdesk import redact
try:
    raise RuntimeError('upstream said %s')
except RuntimeError:
    redact.print_exc()
print('DONE')""" % secret)
    assert "DONE" in r.stdout and "RuntimeError" in r.stderr and "(redacted)" in r.stderr, r.stdout + r.stderr
    assert secret not in r.stdout + r.stderr


def test_guard_refuses_stale_expired_and_foreign_tokens(tmp_path):
    """The business-write guard on its own (the checkpoint fence must not be the only protection)."""
    r = driver(tmp_path, """
import time
from opdesk.server import App
from opdesk.db import tx
from opdesk.workflow import LockLost
app = App(workers=0); rn, c = app.runner, app.op.conn
app.op.call('start_session', %r)
rn.start('run-1','p1','w1',{})
st = {'workflow_id': 'w1', 'run_id': 'run-1', 'prospect_id': 'p1'}
old = rn._lock('w1')
def check(tok):
    try:
        with tx(c): return rn._guard(c, st, tok)
    except LockLost: return 'LockLost'
print('LIVE', check(old))
with tx(c): c.execute("update workflows set lock_until=? where workflow_id='w1'", (time.time()-1,))
print('EXPIRED', check(old))
new = rn._lock('w1')
print('STALE', check(old), 'NEW', check(new), 'NONE', check(None))
""" % start_args())
    assert "LIVE True" in r.stdout and "EXPIRED LockLost" in r.stdout, r.stdout + r.stderr
    assert "STALE LockLost NEW True NONE LockLost" in r.stdout, r.stdout
