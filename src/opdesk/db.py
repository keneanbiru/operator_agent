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
    # 004 (25 Dec, M2): authority, approvals, outbox, budget, owner controls, contacts, pilots.
    ("004_m2_authority", """
CREATE TABLE policy_versions(version TEXT PRIMARY KEY, registry_sha256 TEXT NOT NULL, loaded_at REAL NOT NULL);
CREATE TABLE people(person_id TEXT PRIMARY KEY, run_id TEXT, company TEXT,
  opted_out_at_v TEXT, opt_out_source TEXT, opt_out_withdrawn_at_v TEXT, declined_at_v TEXT, updated_at REAL NOT NULL);
CREATE TABLE contact_events(id INTEGER PRIMARY KEY, run_id TEXT, person_id TEXT NOT NULL,
  direction TEXT NOT NULL CHECK(direction IN ('in','out')), at_v TEXT NOT NULL, kind TEXT NOT NULL, ref TEXT,
  at REAL NOT NULL);
CREATE INDEX contact_events_person ON contact_events(person_id, at_v);
CREATE TABLE proposals(action_id TEXT PRIMARY KEY, run_id TEXT, workflow_id TEXT, prospect_id TEXT, person_id TEXT,
  agent TEXT NOT NULL, kind TEXT NOT NULL, payload_json TEXT NOT NULL, payload_hash TEXT NOT NULL,
  claims_json TEXT NOT NULL, source_refs_json TEXT NOT NULL, basis TEXT NOT NULL, policy_version TEXT NOT NULL,
  cost_estimate_json TEXT NOT NULL, created_at REAL NOT NULL);
CREATE TABLE policy_decisions(id INTEGER PRIMARY KEY, action_id TEXT NOT NULL, payload_hash TEXT NOT NULL,
  outcome TEXT NOT NULL CHECK(outcome IN ('ACT','ACT_TELL','WAIT','NEVER','HOLD')), reasons_json TEXT NOT NULL,
  rule_ids_json TEXT NOT NULL, policy_version TEXT NOT NULL, stage TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE checks(check_key TEXT PRIMARY KEY, action_id TEXT NOT NULL, payload_hash TEXT NOT NULL,
  policy_version TEXT NOT NULL, verdict TEXT NOT NULL CHECK(verdict IN ('pass','fail','uncertain')),
  reasons TEXT NOT NULL, model TEXT NOT NULL, latency_s REAL, cost_usd REAL, cost_status TEXT NOT NULL, at REAL NOT NULL,
  generation INTEGER NOT NULL, done INTEGER NOT NULL DEFAULT 0,
  UNIQUE(action_id, payload_hash, policy_version, generation));
CREATE TABLE approval_requests(approval_id TEXT PRIMARY KEY, question_id TEXT NOT NULL, issuance INTEGER NOT NULL,
  action_id TEXT NOT NULL, action_hash TEXT NOT NULL,
  run_id TEXT, workflow_id TEXT, kind TEXT NOT NULL, summary TEXT NOT NULL, evidence_json TEXT NOT NULL,
  rule_ids_json TEXT NOT NULL, if_yes TEXT NOT NULL, if_no TEXT NOT NULL, policy_version TEXT NOT NULL,
  created_at_v TEXT NOT NULL, expires_at_v TEXT NOT NULL, remind_at_v TEXT NOT NULL, reminded INTEGER NOT NULL DEFAULT 0,
  state TEXT NOT NULL CHECK(state IN ('pending','approved','refused','expired','cancelled')),
  decided_by TEXT, decided_at REAL, decided_at_v TEXT, decision_reason TEXT, decision_nonce TEXT UNIQUE,
  revoked_at REAL, revoke_reason TEXT, revoke_nonce TEXT UNIQUE, created_at REAL NOT NULL,
  UNIQUE(question_id, issuance));
CREATE TABLE approval_history(id INTEGER PRIMARY KEY, approval_id TEXT NOT NULL, event TEXT NOT NULL,
  detail TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE outbox(action_key TEXT PRIMARY KEY, action_id TEXT NOT NULL, run_id TEXT, kind TEXT NOT NULL,
  adapter TEXT NOT NULL, payload_json TEXT NOT NULL, payload_hash TEXT NOT NULL, approval_id TEXT,
  state TEXT NOT NULL CHECK(state IN ('queued','claimed','sent','unknown','held','failed','cancelled')),
  claim_owner TEXT, claim_until REAL, attempts INTEGER NOT NULL DEFAULT 0, provider_ref TEXT, result_json TEXT,
  hold_reason TEXT, parent_key TEXT, person_id TEXT, admitted_at_v TEXT, dispatched_at_v TEXT, policy_version TEXT,
  proposal_json TEXT,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL);
CREATE TABLE outbox_attempts(id INTEGER PRIMARY KEY, action_key TEXT NOT NULL, attempt INTEGER NOT NULL,
  started_at REAL NOT NULL, ended_at REAL, outcome TEXT, detail TEXT);
CREATE TABLE budget_limits(scope TEXT PRIMARY KEY, limit_usd REAL NOT NULL CHECK(limit_usd >= 0), authorized_by TEXT NOT NULL,
  authorized_at REAL NOT NULL, note TEXT NOT NULL);
CREATE TABLE budget_reservations(res_id TEXT PRIMARY KEY, scope TEXT NOT NULL, purpose TEXT NOT NULL,
  model TEXT NOT NULL, price_source TEXT NOT NULL, reserved_usd REAL CHECK(reserved_usd IS NULL OR reserved_usd >= 0),
  actual_usd REAL CHECK(actual_usd IS NULL OR actual_usd >= 0),
  cost_class TEXT NOT NULL CHECK(cost_class IN ('actual','free','subscription','estimated','unknown')),
  run_id TEXT, prospect_id TEXT, agent TEXT NOT NULL, virtual_day TEXT,
  state TEXT NOT NULL CHECK(state IN ('reserved','settled','released','unknown')), created_at REAL NOT NULL,
  settled_at REAL, evidence TEXT);
ALTER TABLE trace_steps ADD COLUMN cost_class TEXT CHECK(cost_class IS NULL OR
  cost_class IN ('none','actual','free','subscription','estimated','unknown'));
ALTER TABLE trace_steps ADD COLUMN prospect_id TEXT;
CREATE INDEX contact_events_ref ON contact_events(ref);
CREATE TABLE owner_nonces(nonce TEXT PRIMARY KEY, purpose TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE owner_control_log(id INTEGER PRIMARY KEY, key TEXT NOT NULL, value TEXT NOT NULL, reason TEXT NOT NULL,
  nonce TEXT NOT NULL UNIQUE, at REAL NOT NULL);
CREATE TABLE owner_controls(key TEXT PRIMARY KEY, value TEXT NOT NULL, changed_by TEXT NOT NULL, nonce TEXT UNIQUE,
  at REAL NOT NULL);
CREATE TABLE pilots(pilot_id TEXT PRIMARY KEY, run_id TEXT, prospect_id TEXT NOT NULL, product_id TEXT NOT NULL,
  state TEXT NOT NULL, created_at REAL NOT NULL);
CREATE TABLE pilot_changes(id INTEGER PRIMARY KEY, pilot_id TEXT NOT NULL, number INTEGER NOT NULL, request TEXT NOT NULL,
  state TEXT NOT NULL CHECK(state IN ('included','needs_owner','confirmed','declined')), at REAL NOT NULL,
  UNIQUE(pilot_id, number));
"""),
    # 005 (25 Dec, M3): run-time owner changes with lineage (M3-A2).
    ("005_m3_registry_changes", """
CREATE TABLE registry_changes(change_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, seq INTEGER NOT NULL,
  parent_version TEXT NOT NULL, new_version TEXT NOT NULL UNIQUE, who TEXT NOT NULL, at_v TEXT NOT NULL,
  at_real REAL NOT NULL, why TEXT NOT NULL, patch_json TEXT NOT NULL, source TEXT NOT NULL,
  owner_nonce TEXT NOT NULL UNIQUE, UNIQUE(run_id, seq));
ALTER TABLE pilots ADD COLUMN action_key TEXT;
CREATE UNIQUE INDEX pilots_action_key ON pilots(action_key);
CREATE TABLE pending_actions(action_id TEXT PRIMARY KEY, workflow_id TEXT, run_id TEXT, approval_id TEXT NOT NULL,
  proposal_json TEXT NOT NULL, payload_hash TEXT NOT NULL, created_at REAL NOT NULL);
CREATE INDEX pending_actions_approval ON pending_actions(approval_id);
CREATE TABLE agent_runs(run_key TEXT PRIMARY KEY, agent TEXT NOT NULL, run_id TEXT, result_json TEXT NOT NULL,
  at REAL NOT NULL);
CREATE TABLE pipeline(
  run_id TEXT NOT NULL,
  prospect_id TEXT NOT NULL,
  stage TEXT NOT NULL CHECK(stage IN ('cold','interested','qualified','negotiating','pilot','customer','opted_out','lost')),
  updated_at_v TEXT NOT NULL,
  PRIMARY KEY(run_id,prospect_id)
);
CREATE TABLE pipeline_history(
  id INTEGER PRIMARY KEY,
  run_id TEXT NOT NULL,
  prospect_id TEXT NOT NULL,
  from_stage TEXT NOT NULL,
  to_stage TEXT NOT NULL,
  at_v TEXT NOT NULL,
  agent TEXT NOT NULL,
  evidence_json TEXT NOT NULL,
  reason TEXT NOT NULL,
  at REAL NOT NULL
);
CREATE TABLE qualification_evidence(
  run_id TEXT NOT NULL,
  prospect_id TEXT NOT NULL,
  criterion TEXT NOT NULL,
  value TEXT NOT NULL,
  source TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('observation','inference')),
  at_v TEXT NOT NULL,
  PRIMARY KEY(run_id,prospect_id,criterion)
);
CREATE TABLE bookings(
  action_id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL,
  prospect_id TEXT NOT NULL,
  person_id TEXT,
  start_v TEXT,
  minutes INTEGER,
  qualified_at_admission INTEGER NOT NULL CHECK(qualified_at_admission IN (0,1)),
  at_v TEXT NOT NULL
);
CREATE TABLE contact_observations(
  run_id TEXT NOT NULL,
  person_id TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('opt_out','withdrawal')),
  at_v TEXT NOT NULL,
  source TEXT NOT NULL,
  PRIMARY KEY(run_id,person_id,kind,source)
);
CREATE TABLE agent_daily_reports(
  run_id TEXT NOT NULL,
  day TEXT NOT NULL,
  action_id TEXT NOT NULL UNIQUE,
  PRIMARY KEY(run_id,day)
);
CREATE TABLE inquiries(
  run_id TEXT NOT NULL,
  question_id TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','asked','vague','contradictory','answered','confirmed')),
  asked_person TEXT,
  asked_at_v TEXT,
  action_id TEXT,
  parsed_json TEXT,
  vague_json TEXT,
  change_id TEXT,
  confirmed_at_v TEXT,
  PRIMARY KEY(run_id,question_id)
);
CREATE TABLE inquiry_answers(
  id INTEGER PRIMARY KEY,
  run_id TEXT NOT NULL,
  question_id TEXT NOT NULL,
  event_id TEXT NOT NULL,
  person_id TEXT NOT NULL,
  source TEXT NOT NULL,
  body TEXT NOT NULL,
  parsed_json TEXT,
  vague_json TEXT NOT NULL,
  at_v TEXT NOT NULL,
  UNIQUE(run_id,event_id)
);
CREATE TABLE rule_regressions(
  run_id TEXT NOT NULL,
  question_id TEXT NOT NULL,
  change_id TEXT NOT NULL,
  proposal_json TEXT NOT NULL,
  expected_outcome TEXT NOT NULL,
  PRIMARY KEY(run_id,question_id,change_id)
);
"""),
    ("006_m4", """
CREATE TABLE messages(seq INTEGER PRIMARY KEY, run_id TEXT, role TEXT, subject TEXT, event_id TEXT,
 body TEXT NOT NULL, processed INTEGER DEFAULT 0, UNIQUE(run_id,role,event_id));
CREATE TABLE summaries(id INTEGER PRIMARY KEY, run_id TEXT, role TEXT, subject TEXT, cursor INTEGER,
 input_hash TEXT, versions TEXT, summary TEXT, before_tokens INTEGER, after_tokens INTEGER,
 validation TEXT, cost_class TEXT, cost_usd REAL);
CREATE TABLE goals(run_id TEXT, goal_id TEXT, prospect_id TEXT, outcome TEXT, criteria TEXT,
 next_action TEXT, due_v TEXT, deadline TEXT, evidence TEXT, stops TEXT, last_tick TEXT, state TEXT,
 PRIMARY KEY(run_id,goal_id));
CREATE TABLE owner_alerts(run_id TEXT, version TEXT, action_id TEXT, reason TEXT,
 PRIMARY KEY(run_id,version,action_id));
CREATE TABLE suppression(id TEXT PRIMARY KEY, version INTEGER);
CREATE VIEW active_memory AS SELECT * FROM memory_records WHERE status='current'
 AND NOT EXISTS (SELECT 1 FROM suppression WHERE id=record_id);
CREATE INDEX prospect_lock ON workflows(run_id,prospect_id,lock_owner);
"""),
    ("007_inbound", """
CREATE TABLE inbound_dispositions(run_id TEXT NOT NULL, event_id TEXT NOT NULL,
 outcome TEXT NOT NULL CHECK(outcome IN ('reply_sent','owner_handoff','no_reply_needed')),
 reason TEXT NOT NULL CHECK(length(reason)>0), at REAL NOT NULL, PRIMARY KEY(run_id,event_id));
"""),
    ("008_m5_learning", """
CREATE TABLE campaign_days(run_id TEXT NOT NULL, day TEXT NOT NULL, strategy_version INTEGER NOT NULL,
 planned_json TEXT NOT NULL, at_v TEXT NOT NULL, PRIMARY KEY(run_id, day));
CREATE TABLE strategies(run_id TEXT NOT NULL, version INTEGER NOT NULL, reply_rate REAL NOT NULL,
 daily_contacts INTEGER NOT NULL CHECK(daily_contacts >= 0), reason TEXT NOT NULL, evidence_json TEXT NOT NULL,
 at_v TEXT NOT NULL, PRIMARY KEY(run_id, version));
CREATE TABLE forecasts(forecast_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, subject TEXT NOT NULL,
 metric TEXT NOT NULL, prediction REAL NOT NULL CHECK(prediction >= 0 AND prediction <= 1),
 outcome_rule TEXT NOT NULL, created_at_v TEXT NOT NULL, horizon_v TEXT NOT NULL, strategy_version INTEGER NOT NULL,
 evidence TEXT NOT NULL, outcome INTEGER CHECK(outcome IN (0,1)), scored_at_v TEXT, brier REAL);
CREATE TRIGGER forecasts_no_retro_edit BEFORE UPDATE OF forecast_id, run_id, subject, metric, prediction,
 outcome_rule, created_at_v, horizon_v, strategy_version, evidence ON forecasts
 BEGIN SELECT RAISE(ABORT, 'forecasts are immutable once recorded'); END;
CREATE TRIGGER forecasts_score_once BEFORE UPDATE OF outcome, brier, scored_at_v ON forecasts
 WHEN OLD.outcome IS NOT NULL BEGIN SELECT RAISE(ABORT, 'a forecast is scored once'); END;
CREATE TRIGGER forecasts_no_delete BEFORE DELETE ON forecasts
 BEGIN SELECT RAISE(ABORT, 'forecasts are never deleted'); END;
CREATE TABLE dream_runs(run_id TEXT NOT NULL, period TEXT NOT NULL, cursor REAL NOT NULL, merged INTEGER NOT NULL,
 contradictions INTEGER NOT NULL, skipped TEXT, at_v TEXT NOT NULL, PRIMARY KEY(run_id, period));
CREATE TABLE owner_corrections(correction_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, target TEXT NOT NULL,
 original_json TEXT NOT NULL, verdict TEXT NOT NULL CHECK(verdict IN ('edit','reject')), scope TEXT NOT NULL,
 text TEXT, lesson TEXT NOT NULL CHECK(length(lesson)>0), who TEXT NOT NULL, at_v TEXT NOT NULL,
 owner_nonce TEXT NOT NULL UNIQUE);
CREATE TABLE inbound_intents(run_id TEXT NOT NULL, event_id TEXT NOT NULL, person_id TEXT, intent TEXT NOT NULL,
 at_v TEXT NOT NULL, PRIMARY KEY(run_id, event_id));
CREATE INDEX inbound_intents_person ON inbound_intents(run_id, person_id, intent);
CREATE TABLE memory_contradictions(run_id TEXT NOT NULL, scope TEXT NOT NULL, subject TEXT NOT NULL, key TEXT NOT NULL,
 record_ids_json TEXT NOT NULL, found_at_v TEXT NOT NULL, PRIMARY KEY(run_id, scope, subject, key));
"""),
    # 009 (26 Dec, M7 fix 1): an action waiting for unanswered inquiry questions is kept for the answers, not sent to
    # the owner as an approval request; re-evaluated by the workflow when the answers are settled.
    ("009_m7_inquiry_waits", """
CREATE TABLE inquiry_waits(action_id TEXT PRIMARY KEY, workflow_id TEXT NOT NULL, run_id TEXT NOT NULL,
 question_ids TEXT NOT NULL, proposal_json TEXT NOT NULL, payload_hash TEXT NOT NULL, summary TEXT NOT NULL,
 created_at REAL NOT NULL, state TEXT NOT NULL DEFAULT 'waiting' CHECK(state IN ('waiting','done')), outcome TEXT);
CREATE INDEX inquiry_waits_workflow ON inquiry_waits(workflow_id, state);
"""),
]
# Applied migrations are immutable: tests/m1 pins the sha256 of each one. Schema changes go into a NEW entry.


def connect(path=None, busy_ms=10000) -> sqlite3.Connection:
    p = Path(path) if path else paths.data_dir() / "operator.db"
    conn = sqlite3.connect(p, timeout=busy_ms / 1000, isolation_level=None, check_same_thread=False)
    conn.execute("PRAGMA secure_delete=ON")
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
    except BaseException as exc:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        # A signed refusal must survive rollback without committing any caller writes.
        if getattr(exc, "refusal", None):
            from . import trace
            with tx(conn):
                trace.record(conn, **exc.refusal)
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
