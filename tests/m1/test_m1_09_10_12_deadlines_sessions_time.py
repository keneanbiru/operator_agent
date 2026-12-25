"""M1-09 slow workers cannot delay describe/status beyond 5 s or deliver/stop beyond their deadlines (measured).
M1-10 duplicate session is never replaced; a second distinct run is held without disturbing the open one; recovery
state is reported truthfully. M1-12 virtual time never drives real timeouts; out-of-order time is held; malformed and
unsupported events are recorded and never acted on (notes N81)."""
import concurrent.futures as cf, json, time, urllib.request

import pytest

from .helpers import Proc, ToolError, db, driver, rpc, start_args, tool, wait_for


def test_m1_09_slow_workers_do_not_block_front_door(tmp_path, root):
    p = Proc(tmp_path, OPDESK_WORKERS=2, OPDESK_TEST_SLOW_EVENT_S=15)
    try:
        tool(p.url, "start_session", start_args())
        for i in range(6):          # both workers now busy for 15 s each, 4 more queued
            tool(p.url, "deliver", {"event_id": f"slow-{i}", "kind": "tick", "virtual_now": "2026-01-05T09:00:00Z", "payload": {}})
        wait_for(lambda: db(tmp_path).execute("SELECT COUNT(*) FROM jobs WHERE state='claimed'").fetchone()[0] == 2)

        def timed(name, args=None):
            t = time.monotonic()
            tool(p.url, name, args)
            return name, time.monotonic() - t
        calls = [("describe", None), ("status", None)] * 20 + \
                [("deliver", {"event_id": f"q-{i}", "kind": "tick", "virtual_now": "2026-01-05T09:00:00Z", "payload": {}}) for i in range(20)]
        with cf.ThreadPoolExecutor(20) as ex:
            res = list(ex.map(lambda c: timed(*c), calls))
        st = timed("stop", {"stop_id": "s", "reason": "r", "virtual_now": "2026-01-05T10:00:00Z"})
        worst = {}
        for n, dt in res + [st]:
            worst[n] = max(worst.get(n, 0), dt)
        (root / "evidence" / "m1").mkdir(parents=True, exist_ok=True)
        (root / "evidence" / "m1" / "deadline-load.json").write_text(json.dumps(
            {"busy_workers": 2, "slow_job_s": 15, "calls": len(res) + 1, "worst_s": {k: round(v, 4) for k, v in worst.items()}}, indent=1))
        assert worst["describe"] < 5 and worst["status"] < 5 and worst["deliver"] < 60 and worst["stop"] < 15
        assert tool(p.url, "status")["state"] == "stopped"
    finally:
        p.kill()


def test_m1_10_sessions(tmp_path):
    p = Proc(tmp_path, OPDESK_WORKERS=0)
    try:
        assert tool(p.url, "start_session", start_args("run-A")) == {"accepted": True, "message": "session opened"}
        token_file = next((tmp_path / "secrets").iterdir())
        before = token_file.read_bytes()
        with pytest.raises(ToolError, match="held"):
            tool(p.url, "start_session", start_args("run-B", world={**start_args()["world"], "operator_token": "OTHER-TOKEN"}))
        with pytest.raises(ToolError, match="held"):
            tool(p.url, "start_session", start_args("run-B"))
        c = db(tmp_path)
        assert [tuple(r) for r in c.execute("SELECT run_id, state FROM sessions")] == [("run-A", "open")]
        assert c.execute("SELECT times_seen, open_run_id FROM held_sessions WHERE run_id='run-B'").fetchone()[:] == (2, "run-A")
        assert token_file.read_bytes() == before and len(list((tmp_path / "secrets").iterdir())) == 1
        assert c.execute("SELECT COUNT(*) FROM request_claims WHERE key='run-B'").fetchone()[0] == 0
        # forged owner close refused; real owner close works; then the held run can start
        forged = driver(tmp_path, "from opdesk.service import Operator\nop=Operator()\n"
                                  "op.close_session('run-A', {'nonce':'x','mac':'0'*64}, 'r')")
        assert "OwnerAuthError" in forged.stderr
        assert driver(tmp_path, "from opdesk.cli import main\nmain(['init-owner'])").returncode == 0
        ok = driver(tmp_path, "import sys\nfrom opdesk.cli import main\nsys.exit(main(['close-session','run-A','practice over']))")
        assert ok.returncode == 0 and "closed" in ok.stdout
        assert tool(p.url, "start_session", start_args("run-B"))["accepted"] is True
        assert tool(p.url, "start_session", start_args("run-A")) == {"accepted": True, "message": "session opened"}  # first answer replayed
    finally:
        p.kill()


def test_m1_10_status_restarting_only_during_recovery(tmp_path):
    r = driver(tmp_path, """
from opdesk.server import App
app = App(workers=0)
seen = []
orig = app.runner.recover
def spy():
    seen.append(app.op.status()['state']); return orig()
app.runner.recover = spy
app.start()
print('DURING', seen, 'AFTER', app.op.status()['state'])
def boom(): raise RuntimeError('recovery failed')
app.runner.recover = boom
try:
    app.start()
except RuntimeError:
    pass
print('AFTERFAIL', app.op.status()['state'])
""")
    assert "DURING ['restarting'] AFTER idle" in r.stdout and "AFTERFAIL idle" in r.stdout, r.stdout + r.stderr


def test_m1_12_virtual_time_does_not_drive_real_leases(tmp_path):
    r = driver(tmp_path, """
import time
from opdesk.service import Operator
from opdesk import jobs
op = Operator()
op.call('start_session', %r)
op.call('deliver', {'event_id':'e1','kind':'tick','virtual_now':'2026-01-05T09:00:00Z','payload':{}})
j = jobs.claim(op.conn, 'pid:1:test', lease_s=30)
op.call('deliver', {'event_id':'e2','kind':'tick','virtual_now':'2027-06-01T00:00:00Z','payload':{}})  # a year+ later
j2 = jobs.claim(op.conn, 'pid:2:test', lease_s=30)
print('SECOND', j2 and j2['ref'])
print('FIRST_STILL_CLAIMED', op.conn.execute("select lease_owner from jobs where ref='e1'").fetchone()[0] == j['lease_token'])
""" % start_args())
    assert "SECOND e2" in r.stdout and "FIRST_STILL_CLAIMED True" in r.stdout, r.stdout + r.stderr


def test_m1_12_expired_real_lease_is_taken_back(tmp_path):
    r = driver(tmp_path, """
import time
from opdesk.service import Operator
from opdesk import jobs
op = Operator()
op.call('start_session', %r)
op.call('deliver', {'event_id':'e1','kind':'tick','virtual_now':'2026-01-05T09:00:00Z','payload':{}})
j = jobs.claim(op.conn, 'pid:1:a', lease_s=0.2)
time.sleep(0.4)
j2 = jobs.claim(op.conn, 'pid:1:b', lease_s=30)
print('RECLAIMED', j2['ref'], j2['attempts'], jobs.finish(op.conn, j['job_id'], j['lease_token']))
""" % start_args())
    assert "RECLAIMED e1 2 False" in r.stdout, r.stdout + r.stderr


def test_m1_12_out_of_order_time_held_and_clock_not_rewound(tmp_path):
    p = Proc(tmp_path, OPDESK_WORKERS=0)
    try:
        tool(p.url, "start_session", start_args())
        a = tool(p.url, "deliver", {"event_id": "late", "kind": "tick", "virtual_now": "2026-01-06T08:00:00Z", "payload": {}})
        b = tool(p.url, "deliver", {"event_id": "early", "kind": "tick", "virtual_now": "2026-01-05T12:00:00Z", "payload": {}})
        assert a["status"] == "accepted" and b["status"] == "deferred"
        c = db(tmp_path)
        assert c.execute("SELECT virtual_now FROM sessions").fetchone()[0] == "2026-01-06T08:00:00Z"
        assert c.execute("SELECT state FROM jobs WHERE ref='early'").fetchone()[0] == "held"
    finally:
        p.kill()


@pytest.mark.parametrize("args,expect", [
    ({"event_id": "m1", "virtual_now": "2026-01-05T09:00:00Z", "payload": {}}, "kind missing"),
    ({"event_id": "m2", "kind": "tick", "virtual_now": "yesterday", "payload": {}}, "virtual_now"),
    ({"event_id": "m3", "kind": "tick", "virtual_now": "2026-01-05T09:00:00", "payload": {}}, "virtual_now"),
    ({"event_id": "m4", "kind": "tick", "virtual_now": "2026-01-05T09:00:00Z", "payload": [1, 2]}, "payload is not an object"),
    ({"event_id": "m5", "kind": "mail.forwarded", "virtual_now": "2026-01-05T09:00:00Z", "payload": {}}, "unsupported event kind"),
    ({"event_id": "m6", "kind": None, "virtual_now": None, "payload": None}, "kind missing"),
])
def test_n81_malformed_and_unsupported_events_recorded_never_acted_on(tmp_path, args, expect):
    p = Proc(tmp_path, OPDESK_WORKERS=0)
    try:
        tool(p.url, "start_session", start_args())
        r = tool(p.url, "deliver", args)
        assert r["status"] == "ignored" and expect in r["summary"] and r["event_id"] == args["event_id"]
        c = db(tmp_path)
        assert c.execute("SELECT disposition FROM inbox WHERE event_id=?", (args["event_id"],)).fetchone()[0] == "ignored"
        assert c.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0
    finally:
        p.kill()


def test_n81_requests_that_cannot_be_matched_or_parsed(tmp_path):
    p = Proc(tmp_path, OPDESK_WORKERS=0)
    try:
        with pytest.raises(ToolError, match="event_id"):
            tool(p.url, "deliver", {"kind": "tick"})
        with pytest.raises(ToolError, match="run_id"):
            tool(p.url, "start_session", {"client_name": "x"})
        with pytest.raises(ToolError, match="missing or invalid"):
            tool(p.url, "start_session", {"run_id": "r", "world": {"mcp_url": "u"}})
        assert rpc(p.url, "tools/call", {"name": "nope", "arguments": {}})["error"]["code"] == -32602
        assert rpc(p.url, "no/such/method")["error"]["code"] == -32601
        req = urllib.request.Request(p.url, b"{not json", {"Content-Type": "application/json"})
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=5)
        assert e.value.code == 400
        big = urllib.request.Request(p.url, b"x" * 5_000_001, {"Content-Type": "application/json"})
        with pytest.raises((urllib.error.HTTPError, ConnectionError, OSError)):
            urllib.request.urlopen(big, timeout=10)
        # no session yet / after stop: recorded, nothing done
        assert tool(p.url, "deliver", {"event_id": "pre", "kind": "tick", "virtual_now": "2026-01-05T09:00:00Z", "payload": {}})["status"] == "ignored"
        tool(p.url, "start_session", start_args())
        tool(p.url, "stop", {"stop_id": "s", "reason": "r", "virtual_now": "2026-01-05T09:30:00Z"})
        post = tool(p.url, "deliver", {"event_id": "post", "kind": "tick", "virtual_now": "2026-01-05T10:00:00Z", "payload": {}})
        assert post["status"] == "ignored" and "stopped" in post["summary"]
        assert db(tmp_path).execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0
    finally:
        p.kill()


def test_stop_never_fails_on_a_malformed_request(tmp_path):
    p = Proc(tmp_path, OPDESK_WORKERS=0)
    try:
        tool(p.url, "start_session", start_args())
        r = tool(p.url, "stop", {})
        assert r["stopped"] is True
        assert tool(p.url, "status")["state"] == "stopped"
        reason = db(tmp_path).execute("SELECT reason FROM stops").fetchone()[0]
        assert "missing: stop_id, reason, virtual_now" in reason
    finally:
        p.kill()


def test_stop_cancels_queued_work_and_blocks_effects(tmp_path):
    """Provisional M1 check of the kill switch (full M2-10 later): queued jobs cancelled, a waiting workflow cancelled,
    and an approval decided after the stop cannot produce an effect."""
    r = driver(tmp_path, """
import time
from opdesk.server import App
from opdesk import owner
app = App(workers=0); owner.init_key(app.op.dir)
app.op.call('start_session', %r)
app.runner.start('run-1','p1','w1',{})
app.runner.advance('w1')
app.op.call('deliver', {'event_id':'e1','kind':'tick','virtual_now':'2026-01-05T09:00:00Z','payload':{}})
print('STOP', app.op.call('stop', {'stop_id':'s1','reason':'owner','virtual_now':'2026-01-05T09:30:00Z'}))
c = app.op.conn
aid='w1:approval:1'; h=c.execute('select action_hash from approvals').fetchone()[0]
print('DECIDED', app.runner.decide(aid,'approved',owner.sign(app.op.dir,('approval',aid,'approved',h))))
print('ADV', app.runner.advance('w1'))
print('EFFECTS', c.execute('select count(*) from effects').fetchone()[0], [tuple(x) for x in c.execute('select ref,state from jobs order by job_id')])
""" % start_args())
    out = r.stdout
    assert "STOP {'stopped': True, 'open_actions': 0}" in out and "ADV cancelled" in out and "EFFECTS 0" in out, out + r.stderr
    assert "('e1', 'cancelled')" in out and "DECIDED False" in out      # pending approval cancelled by the stop
