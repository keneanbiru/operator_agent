"""Regression tests for the fourth independent review (Codex, 25 Dec; evidence/m1/codex-review-4.txt)."""
import sqlite3, threading, time

import pytest

from .fake_relay import FakeRelay
from .helpers import Proc, db, driver, start_args, tool, wait_for

KEY = "relay-key-PLANTED-91b2"
TICK = {"kind": "tick", "virtual_now": "2026-01-05T09:00:00Z", "payload": {}}


def test_h12_held_rejection_survives_a_crash_before_the_relay_stores_it(tmp_path):
    """The 'held' answer is stored in the same transaction as the hold. Crash right after answering; the run that was
    open is closed; the SAME message comes back: it gets the stored rejection, and run-2 is NOT opened."""
    fr = FakeRelay(KEY)
    try:
        p = Proc(tmp_path, SIMHOURS_RELAY_KEY=KEY, OPDESK_RELAY_URL=fr.url, OPDESK_WORKERS=0)
        fr.push("m1", "call", "start_session", start_args()); fr.wait_answer("m1")
        p.kill()
        p = Proc(tmp_path, SIMHOURS_RELAY_KEY=KEY, OPDESK_RELAY_URL=fr.url, OPDESK_WORKERS=0, OPDESK_CRASH_AT="relay:after_answer")
        fr.push("m2", "call", "start_session", start_args(run_id="run-2"))
        assert p.wait_exit(20) == 77 and "m2" not in fr.answers
        driver(tmp_path, """
from opdesk.service import Operator
from opdesk import owner
op = Operator(); owner.init_key(op.dir)
print(op.close_session('run-1', owner.sign(op.dir, ('close_session','run-1','x')), 'x'))""")
        p = Proc(tmp_path, SIMHOURS_RELAY_KEY=KEY, OPDESK_RELAY_URL=fr.url, OPDESK_WORKERS=0)
        assert fr.wait_answer("m2", timeout=30)[0]["error"]["code"] == "session_held"
        assert db(tmp_path).execute("SELECT COUNT(*) FROM sessions WHERE run_id='run-2'").fetchone()[0] == 0
        p.kill()
    finally:
        fr.close()


def test_h17_relay_stop_reply_is_stored_in_the_stop_transaction(tmp_path):
    """Crash right after a relay stop is answered: its reply row already exists (one transaction, one wait)."""
    fr = FakeRelay(KEY)
    try:
        p = Proc(tmp_path, SIMHOURS_RELAY_KEY=KEY, OPDESK_RELAY_URL=fr.url, OPDESK_WORKERS=0)
        fr.push("m1", "call", "start_session", start_args()); fr.wait_answer("m1")
        p.kill()
        p = Proc(tmp_path, SIMHOURS_RELAY_KEY=KEY, OPDESK_RELAY_URL=fr.url, OPDESK_WORKERS=0, OPDESK_CRASH_AT="relay:after_answer")
        fr.push("m2", "call", "stop", {"stop_id": "s1", "reason": "r", "virtual_now": "2026-01-05T10:00:00Z"})
        assert p.wait_exit(20) == 77
        c = db(tmp_path)
        assert c.execute("SELECT state FROM relay_replies WHERE message_id='m2'").fetchone()[0] == "pending"
        assert c.execute("SELECT state FROM sessions WHERE run_id='run-1'").fetchone()[0] == "stopped"
    finally:
        fr.close()


def test_h17_relay_stop_meets_deadline_under_writer_contention(tmp_path):
    fr = FakeRelay(KEY)
    p = Proc(tmp_path, SIMHOURS_RELAY_KEY=KEY, OPDESK_RELAY_URL=fr.url, OPDESK_WORKERS=0)
    hold = sqlite3.connect(tmp_path / "operator.db", isolation_level=None, check_same_thread=False)
    try:
        fr.push("m1", "call", "start_session", start_args()); fr.wait_answer("m1")
        hold.execute("BEGIN IMMEDIATE")
        threading.Timer(8, lambda: hold.execute("ROLLBACK")).start()
        t = time.monotonic()
        fr.push("m2", "call", "stop", {"stop_id": "s1", "reason": "r", "virtual_now": "2026-01-05T10:00:00Z"})
        assert fr.wait_answer("m2", timeout=15)[0]["output"]["stopped"] is True
        assert time.monotonic() - t < 15
    finally:
        time.sleep(0.3); p.kill(); fr.close()


def test_h16_second_operator_cannot_sweep_a_live_folder(tmp_path):
    p = Proc(tmp_path, OPDESK_WORKERS=0)
    try:
        tool(p.url, "start_session", start_args())
        r = driver(tmp_path, """
from opdesk.server import App
try:
    App(workers=0).start(); print('STARTED')
except Exception as e:
    print('REFUSED', type(e).__name__)""")
        assert "REFUSED DataDirBusy" in r.stdout, r.stdout + r.stderr
        assert len(list((tmp_path / "secrets").glob("*.token"))) == 1
    finally:
        p.kill()


def test_h15_legacy_database_with_ambiguous_ids_fails_closed(tmp_path):
    r = driver(tmp_path, """
import time
from opdesk import db
c = db.connect(); c.execute("CREATE TABLE schema_migrations(version TEXT PRIMARY KEY, applied_at REAL NOT NULL)")
with db.tx(c):
    for v, sql in db.MIGRATIONS[:2]:
        for st in [s for s in sql.split(";\\n") if s.strip()]: c.execute(st)
        c.execute("INSERT INTO schema_migrations VALUES (?,?)", (v, time.time()))
    c.execute("INSERT INTO request_claims(tool, key, payload_hash, response_json, created_at) VALUES ('deliver','~sur:x','h','{}',0)")
c.close()
from opdesk.service import Operator
try:
    Operator(); print('STARTED')
except RuntimeError as e:
    print('REFUSED', 'identity version' in str(e))
""")
    assert "REFUSED True" in r.stdout, r.stdout + r.stderr


def test_m11_malformed_reply_status_is_retried_not_fatal(tmp_path):
    fr = FakeRelay(KEY)
    p = Proc(tmp_path, SIMHOURS_RELAY_KEY=KEY, OPDESK_RELAY_URL=fr.url, OPDESK_WORKERS=0)
    try:
        fr.push("m1", "call", "start_session", start_args()); fr.wait_answer("m1")
        fr.reply_statuses[:] = [[]]                       # {"status": []}
        fr.push("m2", "call", "deliver", {"event_id": "e1", **TICK})
        wait_for(lambda: (db(tmp_path).execute("SELECT state FROM relay_replies WHERE message_id='m2'").fetchone() or [None])[0]
                 == "sent", timeout=20)
    finally:
        p.kill(); fr.close()


def test_m12_message_locks_are_released(tmp_path):
    r = driver(tmp_path, """
import threading
from opdesk.transport.relay import Relay
r = Relay.__new__(Relay); r.lock = threading.Lock(); r._msg_locks = {}
for i in range(1000):
    with r._msg_guard(f'm{i}'): pass
print('LEFT', len(r._msg_locks))""")
    assert "LEFT 0" in r.stdout, r.stdout + r.stderr


def test_h10_http_server_errors_are_redacted(root):
    src = (root / "src/opdesk/server.py").read_text()
    assert "def handle_error(self, request, client_address):\n" in src and "redact.print_exc()" in src
