"""Our own SQLite memory (D02: no mandatory LangGraph store). M1 scope: durable, versioned, cross-thread records
read by (run, scope, subject, key). M4 adds forget, summaries, retrieval policy and the forget registry.

Rules already enforced: one current value per (run, scope, subject, key) (unique partial index); replace links
old -> new (replaced_by) in one transaction; reads return only the current value; every write bumps memory_version
(reported by the status tool).
"""
import secrets, time

from .db import tx

SCOPES = ("prospect", "system", "business")


def put(conn, *, run_id, scope, subject, key, value, evidence, kind="observation") -> str:
    if scope not in SCOPES:
        raise ValueError(f"scope must be one of {SCOPES}")
    if kind not in ("observation", "inference"):
        raise ValueError("kind must be observation or inference")
    if not evidence:
        raise ValueError("every memory record needs its evidence (source id)")
    with tx(conn):
        return put_in_tx(conn, run_id=run_id, scope=scope, subject=subject, key=key, value=value, evidence=evidence,
                         kind=kind)


def put_in_tx(conn, *, run_id, scope, subject, key, value, evidence, kind="observation") -> str:
    """put() inside the caller's transaction (M5 dreaming commits all its notes and its cursor atomically)."""
    if scope not in SCOPES:
        raise ValueError(f"scope must be one of {SCOPES}")
    if kind not in ("observation", "inference"):
        raise ValueError("kind must be observation or inference")
    if not evidence:
        raise ValueError("every memory record needs its evidence (source id)")
    if not conn.in_transaction:
        raise RuntimeError("put_in_tx needs the caller's transaction")
    rid = f"mem_{secrets.token_hex(8)}"
    now = time.time()
    from .forget import blocked, control, retire
    control(conn)
    if blocked(conn, run_id, subject, evidence, scope, key):
        raise PermissionError("suppressed memory")
    old = conn.execute("SELECT record_id, version FROM memory_records WHERE run_id=? AND scope=? AND subject=? AND"
                       " key=? AND status='current'", (run_id, scope, subject, key)).fetchone()
    if old:
        conn.execute("UPDATE memory_records SET status='replaced', updated_at=? WHERE record_id=?", (now, old["record_id"]))
    conn.execute("INSERT INTO memory_records(record_id, scope, subject, run_id, key, value, evidence, kind, version,"
                 " status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,'current',?,?)",
                 (rid, scope, subject, run_id, key, value, evidence, kind, (old["version"] + 1) if old else 1, now, now))
    if old:
        retire(conn, old["record_id"], old["version"])
        conn.execute("UPDATE memory_records SET replaced_by=? WHERE record_id=?", (rid, old["record_id"]))
    conn.execute("UPDATE runtime_state SET value=CAST(value AS INTEGER)+1 WHERE key='memory_version'")
    return rid


def get(conn, *, run_id, scope, subject, key):
    from .forget import control
    control(conn)
    r = conn.execute("SELECT * FROM active_memory WHERE run_id=? AND scope=? AND subject=? AND key=? AND status='current'",
                     (run_id, scope, subject, key)).fetchone()
    return dict(r) if r else None


def history(conn, *, run_id, scope, subject, key):
    from .forget import control
    control(conn)
    return [dict(r) for r in conn.execute("SELECT * FROM memory_records WHERE run_id=? AND scope=? AND subject=? AND key=?"
                                          " ORDER BY version", (run_id, scope, subject, key))]


def current(c, run, scope, subject):
    from .forget import control
    control(c)
    return [dict(row) for row in c.execute(
        "SELECT * FROM active_memory WHERE run_id=? AND scope=? AND subject=? ORDER BY key,record_id",
        (run, scope, subject))]
