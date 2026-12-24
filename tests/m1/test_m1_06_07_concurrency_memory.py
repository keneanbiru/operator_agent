"""M1-06: one worker per thread at a time; separate workflows progress in parallel; SQLite contention measured and
integrity checked. M1-07: our own SQLite memory survives a restart and is read across threads within its scope."""
import concurrent.futures as cf, json, subprocess, threading, time

import pytest

from .helpers import PY, ROOT, Proc, db, driver, env_for, start_args, tool, wait_for


def test_same_thread_cannot_be_advanced_twice_at_once(tmp_path):
    r = driver(tmp_path, """
import threading, time
from opdesk.server import App
from opdesk.workflow import LockBusy
app = App(workers=0)
app.op.call('start_session', %r)
app.runner.start('run-1','p1','w1',{})
app.runner._lock('w1')                    # this thread holds it
res = []
def other():
    try:
        app.runner.advance('w1'); res.append('ran')
    except LockBusy:
        res.append('busy')
t = threading.Thread(target=other); t.start(); t.join()
print('OTHER', res)
""" % start_args())
    assert "OTHER ['busy']" in r.stdout, r.stdout + r.stderr


def test_separate_workflows_progress_in_parallel(tmp_path):
    p = Proc(tmp_path, OPDESK_WORKERS=4)
    try:
        tool(p.url, "start_session", start_args())
        r = driver(tmp_path, "from opdesk.server import App\napp=App(workers=0)\n"
                             "[app.runner.start('run-1',f'p{i}',f'w{i}',{}) for i in range(12)]")
        assert r.returncode == 0, r.stderr
        c = db(tmp_path)
        wait_for(lambda: c.execute("SELECT COUNT(*) FROM workflows WHERE state='waiting'").fetchone()[0] == 12, timeout=60)
        per = {row[0]: row[1] for row in c.execute("SELECT thread_id, COUNT(*) FROM node_runs WHERE node='draft' GROUP BY thread_id")}
        assert len(per) == 12 and set(per.values()) == {1}
        pids = {row[0] for row in c.execute("SELECT DISTINCT pid FROM node_runs")}
        assert len(pids) == 1
    finally:
        p.kill()


def test_sqlite_contention_many_processes(tmp_path, root):
    """8 processes x 40 deliver calls each at once against one data folder: every call answered once, no lost or
    duplicated rows, integrity_check ok. Latencies are recorded as evidence (measured, not assumed)."""
    d = tmp_path
    r0 = driver(d, "from opdesk.service import Operator\nOperator().call('start_session', %r)" % start_args())
    assert r0.returncode == 0, r0.stderr
    script = """
import json, sys, time
from opdesk.service import Operator
op = Operator(); w = int(sys.argv[1]); lat = []
for i in range(40):
    t = time.monotonic()
    op.call('deliver', {'event_id': f'e-{i % 20}-{w % 4}', 'kind': 'tick', 'virtual_now': '2026-01-05T09:00:00Z', 'payload': {}})
    lat.append(time.monotonic() - t)
print(json.dumps(lat))
"""
    procs = [subprocess.Popen([PY, "-c", script, str(w)], cwd=ROOT, env=env_for(d), stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True) for w in range(8)]
    lats = []
    for p in procs:
        out, err = p.communicate(timeout=120)
        assert p.returncode == 0, err[-1500:]
        lats += json.loads(out)
    c = db(d)
    assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert c.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 80            # 20 x 4 distinct event ids
    assert c.execute("SELECT COUNT(*) FROM request_claims WHERE tool='deliver'").fetchone()[0] == 80
    lats.sort()
    stats = {"calls": len(lats), "p50_s": round(lats[len(lats) // 2], 6), "p95_s": round(lats[int(len(lats) * .95)], 6),
             "max_s": round(lats[-1], 6)}
    (root / "evidence" / "m1").mkdir(parents=True, exist_ok=True)
    (root / "evidence" / "m1" / "sqlite-contention.json").write_text(json.dumps(stats, indent=1))
    assert stats["max_s"] < 60


def test_m1_07_memory_survives_restart_and_is_read_across_threads(tmp_path):
    w = driver(tmp_path, """
from opdesk.service import Operator
from opdesk import memory
op = Operator()
memory.put(op.conn, run_id='run-1', scope='prospect', subject='p1', key='budget', value='5k', evidence='mail:1')
memory.put(op.conn, run_id='run-1', scope='prospect', subject='p1', key='budget', value='8k', evidence='mail:2')
memory.put(op.conn, run_id='run-2', scope='prospect', subject='p1', key='budget', value='OTHER RUN', evidence='mail:9')
""")
    assert w.returncode == 0, w.stderr
    r = driver(tmp_path, """
import threading
from opdesk.service import Operator
from opdesk import memory
op = Operator(); out = []
def read():
    out.append(memory.get(op.conn, run_id='run-1', scope='prospect', subject='p1', key='budget')['value'])
ts = [threading.Thread(target=read) for _ in range(4)]; [t.start() for t in ts]; [t.join() for t in ts]
h = memory.history(op.conn, run_id='run-1', scope='prospect', subject='p1', key='budget')
print('READ', sorted(set(out)), [(x['value'], x['status'], x['version']) for x in h], h[0]['replaced_by'] == h[1]['record_id'])
print('OTHERSCOPE', memory.get(op.conn, run_id='run-1', scope='business', subject='p1', key='budget'))
print('STATUS', op.status()['memory_version'])
""")
    assert "READ ['8k'] [('5k', 'replaced', 1), ('8k', 'current', 2)] True" in r.stdout, r.stdout + r.stderr
    assert "OTHERSCOPE None" in r.stdout and "STATUS 3" in r.stdout


def test_m1_07_no_langgraph_store_dependency(root):
    for p in (root / "src" / "opdesk").rglob("*.py"):
        t = p.read_text()
        assert "langgraph.store" not in t and "InMemoryStore" not in t and "SqliteStore" not in t, p


def test_memory_rejects_bad_scope_and_missing_evidence(tmp_path):
    r = driver(tmp_path, """
from opdesk.service import Operator
from opdesk import memory
op = Operator()
for kw in (dict(scope='global'), dict(evidence=''), dict(kind='guess')):
    a = dict(run_id='r', scope='prospect', subject='s', key='k', value='v', evidence='e'); a.update(kw)
    try:
        memory.put(op.conn, **a); print('ACCEPTED', kw)
    except ValueError:
        print('REFUSED')
""")
    assert r.stdout.count("REFUSED") == 3, r.stdout + r.stderr
