"""Application database (our own SQLite; LangGraph checkpoints live in a separate file, decision D02).

Every connection: WAL (readers never wait for the writer, so describe/status stay fast), foreign keys on,
busy timeout, autocommit mode with explicit BEGIN IMMEDIATE for writes (one writer at a time, no lost updates).
The schema is applied by numbered migrations recorded in schema_migrations; migrations/README.md points here.
"""
import contextlib, json, sqlite3, threading, time
from pathlib import Path

from . import paths

MIGRATIONS = [
    ("001_m1_core", """
CREATE TABLE request_claims(
  tool TEXT NOT NULL, key TEXT NOT NULL, payload_hash TEXT NOT NULL,
  response_json TEXT NOT NULL, created_at REAL NOT NULL,
  PRIMARY KEY(tool, key));
CREATE TABLE claim_conflicts(
  id INTEGER PRIMARY KEY, tool TEXT NOT NULL, key TEXT NOT NULL, first_hash TEXT NOT NULL, other_hash TEXT NOT NULL,
  at REAL NOT NULL);
CREATE TABLE sessions(
  run_id TEXT PRIMARY KEY, client_name TEXT NOT NULL, brief TEXT NOT NULL, goal_json TEXT NOT NULL,
  world_url TEXT NOT NULL, token_ref TEXT NOT NULL, token_expires_at TEXT NOT NULL,
  virtual_start TEXT NOT NULL, virtual_now TEXT NOT NULL, extra_json TEXT NOT NULL,
  state TEXT NOT NULL CHECK(state IN ('open','stopped','closed')), opened_at REAL NOT NULL, closed_at REAL,
  closed_by TEXT, close_reason TEXT);
CREATE UNIQUE INDEX sessions_one_open ON sessions(state) WHERE state = 'open';
CREATE TABLE held_sessions(
  run_id TEXT PRIMARY KEY, payload_hash TEXT NOT NULL, open_run_id TEXT NOT NULL, received_at REAL NOT NULL,
  times_seen INTEGER NOT NULL DEFAULT 1);
CREATE TABLE inbox(
  source TEXT NOT NULL CHECK(source IN ('deliver','start_session')), event_id TEXT NOT NULL, run_id TEXT, kind TEXT,
  virtual_now TEXT, payload_json TEXT NOT NULL, received_at REAL NOT NULL, disposition TEXT NOT NULL, note TEXT,
  PRIMARY KEY(source, event_id));
CREATE TABLE jobs(
  job_id INTEGER PRIMARY KEY AUTOINCREMENT, job_key TEXT NOT NULL UNIQUE, kind TEXT NOT NULL, ref TEXT NOT NULL,
  run_id TEXT, state TEXT NOT NULL CHECK(state IN ('queued','claimed','done','failed','held','cancelled')),
  lease_owner TEXT, lease_until REAL, attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL DEFAULT 3,
  last_error TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL);
CREATE INDEX jobs_state ON jobs(state);
CREATE TABLE workflows(
  workflow_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, prospect_id TEXT NOT NULL, thread_id TEXT NOT NULL UNIQUE,
  kind TEXT NOT NULL, saved_input_json TEXT NOT NULL,
  state TEXT NOT NULL CHECK(state IN ('new','running','waiting','completed','failed','cancelled','held')),
  lock_owner TEXT, lock_until REAL, created_at REAL NOT NULL, updated_at REAL NOT NULL);
CREATE TABLE node_runs(id INTEGER PRIMARY KEY, thread_id TEXT NOT NULL, node TEXT NOT NULL, pid INTEGER NOT NULL,
  at REAL NOT NULL);
CREATE TABLE drafts(draft_id TEXT PRIMARY KEY, thread_id TEXT NOT NULL, body TEXT NOT NULL, body_hash TEXT NOT NULL,
  at REAL NOT NULL);
CREATE TABLE approvals(
  approval_id TEXT PRIMARY KEY, thread_id TEXT NOT NULL, action_hash TEXT NOT NULL,
  state TEXT NOT NULL CHECK(state IN ('pending','approved','refused','expired','cancelled')),
  decided_by TEXT, decided_at REAL, decision_nonce TEXT UNIQUE, created_at REAL NOT NULL);
CREATE TABLE notices(notice_key TEXT PRIMARY KEY, approval_id TEXT NOT NULL, thread_id TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE effects(action_key TEXT PRIMARY KEY, thread_id TEXT NOT NULL, kind TEXT NOT NULL,
  payload_hash TEXT NOT NULL, pid INTEGER NOT NULL, at REAL NOT NULL);
CREATE TABLE memory_records(
  record_id TEXT PRIMARY KEY, scope TEXT NOT NULL CHECK(scope IN ('prospect','system','business')),
  subject TEXT NOT NULL, run_id TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, evidence TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('observation','inference')), version INTEGER NOT NULL,
  replaced_by TEXT REFERENCES memory_records(record_id),
  status TEXT NOT NULL CHECK(status IN ('current','replaced','forgotten')),
  created_at REAL NOT NULL, updated_at REAL NOT NULL);
CREATE UNIQUE INDEX memory_one_current ON memory_records(run_id, scope, subject, key) WHERE status = 'current';
CREATE TABLE stops(stop_id TEXT PRIMARY KEY, reason TEXT NOT NULL, virtual_now TEXT NOT NULL, run_ids TEXT NOT NULL,
  at REAL NOT NULL);
CREATE TABLE runtime_state(key TEXT PRIMARY KEY, value TEXT NOT NULL);
INSERT INTO runtime_state(key, value) VALUES ('memory_version', '0'), ('recovering', '0');
CREATE TABLE trace_steps(
  step_id INTEGER PRIMARY KEY, run_id TEXT, workflow_id TEXT, action_id TEXT,
  trigger TEXT NOT NULL, agent TEXT NOT NULL, context_json TEXT NOT NULL, model TEXT NOT NULL,
  cost_usd REAL, cost_status TEXT NOT NULL CHECK(cost_status IN ('none','actual','estimated','unknown')),
  action TEXT NOT NULL, reason TEXT NOT NULL, source_ids TEXT NOT NULL, policy_version TEXT, context_version TEXT,
  result TEXT, error TEXT, real_at REAL NOT NULL, virtual_at TEXT);
"""),
    # 002 (25 Dec, second independent review N4/N9): contention back-off for jobs; durable relay replies.
    ("002_m1_relay_backoff", """
ALTER TABLE jobs ADD COLUMN not_before REAL NOT NULL DEFAULT 0;
CREATE TABLE relay_replies(
  message_id TEXT PRIMARY KEY, reply_json TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('pending','sent','failed')),
  attempts INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL, updated_at REAL NOT NULL);
"""),
    # 003 (25 Dec, fourth review H15): marks how ids are stored. A database that already had claims is 'legacy'.
    ("003_identity_version", """
INSERT INTO runtime_state(key, value) SELECT 'identity_version',
  CASE WHEN (SELECT COUNT(*) FROM request_claims) = 0 THEN '1' ELSE 'legacy' END;
"""),
]
# Applied migrations are immutable: tests/m1 pins the sha256 of each one. Schema changes go into a NEW entry.


def connect(path=None, busy_ms=10000) -> sqlite3.Connection:
    p = Path(path) if path else paths.data_dir() / "operator.db"
    conn = sqlite3.connect(p, timeout=busy_ms / 1000, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute(f"PRAGMA busy_timeout={int(busy_ms)}")
    conn.execute("PRAGMA synchronous=FULL")      # a committed answer survives power loss, not only a crash
    return conn


def migrate(conn) -> list:
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations(version TEXT PRIMARY KEY, applied_at REAL NOT NULL)")
    applied = []
    for version, sql in MIGRATIONS:
        with tx(conn):
            if conn.execute("SELECT 1 FROM schema_migrations WHERE version=?", (version,)).fetchone():
                continue
            for stmt in [s for s in sql.split(";\n") if s.strip()]:
                conn.execute(stmt)
            conn.execute("INSERT INTO schema_migrations VALUES (?,?)", (version, time.time()))
            applied.append(version)
    return applied


@contextlib.contextmanager
def tx(conn):
    """One write transaction. BEGIN IMMEDIATE takes the write lock at the start, so two writers never interleave.
    A failed COMMIT is rolled back too, so the connection never stays inside a half-open transaction (review M8)."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def canonical(obj) -> str:
    """ASCII-escaped, key-sorted JSON: one exact text per value, and storable even if the value holds a lone surrogate
    (third review H14)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


class ThreadLocalDB:
    """One connection per thread (sqlite3 connections are not shared between threads here)."""

    def __init__(self, path):
        self.path = path
        self.local = threading.local()

    def get(self):
        c = getattr(self.local, "c", None)
        if c is None:
            c = self.local.c = connect(self.path)
        return c
