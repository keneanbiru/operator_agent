"""Owner-only maintenance. The control directory is excluded from data snapshots."""
import json
import sqlite3
from . import owner, paths
from .context import digest
from .db import canonical, tx


def ident(kind, run, *parts):
    return kind + ":" + digest([run, *parts])


def blocked(c, run, subject=None, source=None, scope=None, key=None):
    ids = (ident("subject", run, subject), ident("source", run, source),
           ident("field", run, scope, subject, key))
    return bool(c.execute("SELECT 1 FROM suppression WHERE id IN (?,?,?)", ids).fetchone())


def ledger(folder):
    return folder / "control" / "suppression.json"


def read(folder):
    try:
        data = json.loads(paths.read_private(ledger(folder)))
        if not isinstance(data, dict) or data.get("format") != 1 or not all(type(v) is int for v in data.values()):
            raise ValueError
        return data
    except (OSError, ValueError) as exc:
        raise RuntimeError("quarantine: suppression registry unavailable") from exc


def control(c):
    from pathlib import Path
    filename = c.execute("PRAGMA database_list").fetchone()[2]
    if not filename or Path(filename).name != "operator.db":
        return None
    folder = Path(filename).parent
    if not ledger(folder).is_file():
        raise RuntimeError("quarantine: suppression registry unavailable")
    data = read(folder)
    if len(data)-1 != c.execute("SELECT count(*) FROM suppression WHERE id NOT LIKE 'action:%'").fetchone()[0]:
        raise RuntimeError("quarantine: pending registry reconciliation")
    return folder


def retire(c, rid, version):
    folder = control(c)
    if folder:
        data = read(folder)
        data["retired:"+rid] = version
        paths.write_private(ledger(folder), canonical(data))
        c.execute("INSERT INTO suppression VALUES(?,?)", ("retired:"+rid, version))


def initialize(c, folder, fresh):
    if fresh and not ledger(folder).exists():
        paths.write_private(ledger(folder), canonical({"format": 1}))
    entries = read(folder)
    if any(entries.get(r[0], -1) < r[1] for r in c.execute("SELECT * FROM suppression WHERE id NOT LIKE 'action:%'")):
        raise RuntimeError("quarantine: registry behind database")
    for r in c.execute("SELECT record_id FROM active_memory"):
        if "retired:"+r[0] in entries and r[0] not in entries:
            raise RuntimeError("quarantine: snapshot predates replacement, restore newer data")
    if any(k != "format" and not k.startswith("retired:") for k in entries):
        reconcile(c, folder)


def forget(op, run, kind, target, proof, hook=None):
    nonce = owner.verify(op.dir, ("forget", run, kind, target), proof)
    c = op.conn
    with tx(c):
        owner.consume(c, nonce, "forget")
        data = read(op.dir)
        for person, in c.execute("SELECT person_id FROM people WHERE opted_out_at_v IS NOT NULL "
                                 "AND opt_out_withdrawn_at_v IS NULL"):
            data[ident("latch", None, person)] = 1
        if kind == "entry":
            row = c.execute("SELECT * FROM memory_records WHERE run_id=? AND record_id=?", (run, target)).fetchone()
            if not row:
                raise KeyError(target)
            data[ident("field", run, row["scope"], row["subject"], row["key"])] = row["version"]
        elif kind == "prospect":
            data[ident("subject", run, target)] = 1
            for person, in c.execute("SELECT person_id FROM people WHERE company=? AND run_id=?", (target,run)):
                data[ident("subject", run, person)] = 1

        else:
            raise ValueError("expected entry or prospect")
        for r in c.execute("SELECT * FROM memory_records WHERE run_id=?", (run,)):
            if affected(data, r):
                data[r["record_id"]] = r["version"]
                data[ident("source", run, r["evidence"])] = 1
                if r["scope"] == "business" and r["key"].startswith("answer:"):
                    data[ident("source", run, r["key"][7:])] = 1
        if c.execute("SELECT 1 FROM workflows WHERE lock_owner IS NOT NULL UNION ALL "
                     "SELECT 1 FROM jobs WHERE state='claimed' UNION ALL SELECT 1 FROM outbox WHERE state='claimed'").fetchone():
            raise RuntimeError("drain active work before maintenance")
        paths.write_private(ledger(op.dir), canonical(data))
        if hook:
            hook("intent")
        apply(c, op.dir, data)
    reconcile(c, op.dir, hook)


def affected(data, r):
    run, subject = r["run_id"], r["subject"]
    # an M5 dreaming note "dream:<key>" consolidates field <key>: forgetting the field forgets the note too
    base = r["key"][6:] if r["key"].startswith("dream:") else None
    return (r["record_id"] in data or ident("subject", run, subject) in data or
            ident("field", run, r["scope"], subject, r["key"]) in data or
            (base is not None and ident("field", run, r["scope"], subject, base) in data))


# Only content columns may change. Identity, proof digests and reservation rows survive.
COLUMNS = {
    "inbox": "payload_json note", "workflows": "saved_input_json", "drafts": "body",
    "jobs": "last_error", "agent_runs": "result_json", "trace_steps": "context_json reason result error",
    "outbox": "payload_json proposal_json result_json hold_reason", "outbox_attempts": "detail",
    "pending_actions": "proposal_json", "inquiry_waits": "proposal_json summary", "proposals": "payload_json claims_json source_refs_json",
    "approval_requests": "summary evidence_json if_yes if_no decision_reason revoke_reason",
    "approval_history": "detail", "checks": "reasons", "policy_decisions": "reasons_json",
    "messages": "body", "request_claims": "response_json", "relay_replies": "reply_json",
    "inquiry_answers": "body parsed_json vague_json", "inquiries": "parsed_json vague_json",
    "pipeline_history": "reason evidence_json", "budget_reservations": "evidence purpose",
    "pilot_changes": "request", "rule_regressions": "proposal_json", "goals": "evidence",
}


def scrub_json(obj, value):
    if isinstance(obj, list):
        return [scrub_json(item, value) for item in obj]
    if isinstance(obj, dict):
        return {k: scrub_json(v, value) for k, v in obj.items()}
    if isinstance(obj, str):
        return obj.replace(value, "") if len(value) >= 5 else ("" if obj == value else obj)
    return obj


def scrub(c, values, columns, runs=None, subjects=None):
    for table, names in columns.items():
        fields = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
        for name in names.split():
            for value in sorted(values, key=len, reverse=True):
                if not value:
                    continue
                hits = c.execute(f"SELECT rowid,{name} FROM {table} WHERE instr({name},?) OR instr({name},?)",
                                 (value, canonical(value)[1:-1])).fetchall()
                for rid, raw in hits:
                    if runs and "run_id" in fields:
                        run = c.execute(f"SELECT run_id FROM {table} WHERE rowid=?", (rid,)).fetchone()[0]
                        if run and run not in runs:
                            continue
                        if "prospect_id" in fields:
                            pid = c.execute(f"SELECT prospect_id FROM {table} WHERE rowid=?", (rid,)).fetchone()[0]
                            if pid and (run, pid) not in subjects:
                                continue
                    try:
                        clean = canonical(scrub_json(json.loads(raw), value)) if name.endswith("_json") else scrub_json(raw, value)
                    except ValueError:
                        clean = scrub_json(raw, value)
                    if raw != clean:
                        c.execute(f"UPDATE {table} SET {name}=? WHERE rowid=?", (clean, rid))


def apply(c, folder, data):
    c.executemany("INSERT OR REPLACE INTO suppression VALUES(?,?)",
                  [(k, v) for k, v in data.items() if k != "format"])
    values, sources, subjects = set(), set(), set()
    for r in c.execute("SELECT * FROM memory_records WHERE status!='forgotten'").fetchall():
        if not affected(data, r):
            continue
        run, subject = r["run_id"], r["subject"]
        subjects.add((run, subject))
        sources.add((run, r["evidence"]))
        if r["scope"]=="business" and r["key"].startswith("answer:"):
            sources.add((run,r["key"][7:]))
            c.execute("UPDATE inquiries SET status='open',parsed_json=NULL,vague_json=NULL "
                      "WHERE run_id=? AND question_id=? AND status!='confirmed'", (run,subject))
        if not r["key"].startswith("inbound:") and r["key"] not in {
                "opted_out_at_v", "opt_out_withdrawn_at_v", "declined_at_v"}:
            values.add(r["value"])
        c.execute("UPDATE memory_records SET value='',evidence='',key='',subject='',run_id='',status='forgotten',"
                  "created_at=0,updated_at=0,replaced_by=NULL WHERE record_id=?", (r["record_id"],))
    for r in c.execute("SELECT * FROM people").fetchall():
        run, person = r["run_id"], r["person_id"]
        if ident("latch", None, person) in data and not r["opted_out_at_v"]:
            c.execute("UPDATE people SET opted_out_at_v=(SELECT virtual_now FROM sessions WHERE run_id=?),"
                      "opt_out_withdrawn_at_v=NULL WHERE person_id=?", (run, person))
        if (run, person) in subjects:
            subjects.add((run, r["company"]))
    for table in ("messages", "inbox"):
        for r in c.execute(f"SELECT * FROM {table}").fetchall():
            run, source = r["run_id"], r["event_id"]
            payload = json.loads(r["payload_json"]) if table == "inbox" else dict(r)
            if not isinstance(payload, dict):
                continue
            subject = payload.get("company") if table == "inbox" else r["subject"]
            if (run, source) in sources or blocked(c, run, subject, source):
                sources.add((run, source))
                if subject:
                    subjects.add((run, subject))
                if isinstance(payload.get("body"), str):
                    values.add(payload["body"])
                if table == "messages":
                    c.execute("DELETE FROM messages WHERE seq=?", (r["seq"],))
                else:
                    c.execute("UPDATE inbox SET payload_json='{}' WHERE source='deliver' AND event_id=?", (source,))
                    c.execute("UPDATE jobs SET state='cancelled' WHERE kind='event' AND ref=? AND state!='done'", (source,))
    for r in c.execute("SELECT * FROM workflows").fetchall():
        run, pid, tid = r["run_id"], r["prospect_id"], r["thread_id"]
        whole = blocked(c, run, pid)
        if whole or (run, pid) in subjects or any(
                source_run == run and canonical(ref) in r["saved_input_json"] for source_run,ref in sources):
            c.execute("UPDATE workflows SET state=CASE WHEN state='completed' THEN state ELSE 'cancelled' END,"
                      "saved_input_json='{}',lock_owner=NULL,lock_until=NULL WHERE thread_id=?", (tid,))
            c.execute("UPDATE jobs SET state='cancelled' WHERE kind='workflow' AND ref=? AND state!='done'",
                      (r["workflow_id"],))
            c.execute("DELETE FROM agent_runs WHERE run_id=? AND run_key=?||':'||agent", (run, r["workflow_id"]))
            c.execute("DELETE FROM drafts WHERE thread_id=?", (tid,))
            c.execute("UPDATE approvals SET state='cancelled' WHERE thread_id=? AND state IN ('approved','pending')", (tid,))
    for r in c.execute("SELECT * FROM proposals").fetchall():
        run, pid, aid = r["run_id"], r["prospect_id"], r["action_id"]
        if (blocked(c, run, pid) or (run, pid) in subjects or
                any((run, ref) in sources or ref in data for ref in json.loads(r["source_refs_json"]))):
            c.execute("INSERT OR IGNORE INTO suppression VALUES(?,1)", (ident("action", run, aid),))
            c.execute("UPDATE approval_requests SET state='cancelled' WHERE action_id=? AND state IN ('approved','pending')", (aid,))
            c.execute("DELETE FROM pending_actions WHERE action_id=?", (aid,))
            c.execute("DELETE FROM inquiry_waits WHERE action_id=?", (aid,))
            from .outbox import _cancel
            for queued in c.execute("SELECT action_key FROM outbox WHERE action_id=? AND state='queued'", (aid,)):
                _cancel(c, queued[0], "forgotten source")
            if blocked(c, run, pid):
                c.execute("UPDATE proposals SET payload_json='{}' WHERE action_id=?", (aid,))
                c.execute("UPDATE outbox SET payload_json='{}',proposal_json=NULL WHERE action_id=?", (aid,))
    for run, ref in sources:
        c.execute("DELETE FROM qualification_evidence WHERE run_id=? AND source=?", (run, ref))
        c.execute("DELETE FROM inquiry_answers WHERE run_id=? AND event_id=?", (run, ref))
    for run, pid in subjects:
        if blocked(c, run, pid):
            c.execute("DELETE FROM qualification_evidence WHERE run_id=? AND prospect_id=?", (run, pid))
    c.execute("DELETE FROM summaries")
    c.execute("UPDATE runtime_state SET value=value+1 WHERE key='memory_version'")
    scrub(c, values, COLUMNS, {run for run, _ in subjects}, subjects)
    for path in (folder / "sandbox").glob("*.db"):
        with sqlite3.connect(path) as store:
            if store.execute("SELECT 1 FROM sqlite_master WHERE name='messages'").fetchone():
                scrub(store, values, {"messages": "body subject"})
            if store.execute("SELECT 1 FROM sqlite_master WHERE name='orders'").fetchone():
                scrub(store, values, {"orders": "request_text note release"})
        store.close()
    for pattern in ("*.log", "logs/**/*", "exports/**/*"):
        for path in folder.glob(pattern):
            if path.is_file():
                raw = paths.read_private(path)
                clean = raw
                for value in values:
                    if value:
                        clean = clean.replace(value, "").replace(canonical(value)[1:-1], "")
                if clean != raw:
                    paths.write_private(path, clean)


def reconcile(c, folder, hook=None):
    from langgraph.checkpoint.sqlite import SqliteSaver
    with tx(c):
        data = read(folder)
        if any(not c.execute("SELECT 1 FROM suppression WHERE id=? AND version=?", (k,v)).fetchone()
               for k,v in data.items() if k != "format"):
            apply(c, folder, data)
        threads = [r["thread_id"] for r in c.execute("SELECT * FROM workflows WHERE state IN ('completed','cancelled')")
                   if blocked(c, r["run_id"], r["prospect_id"])]
        if hook:
            hook("checkpoint")
        if threads:
            ck = sqlite3.connect(folder / "checkpoints.db")
            ck.execute("PRAGMA secure_delete=ON")
            saver = SqliteSaver(ck)
            for tid in threads:
                saver.delete_thread(tid)
            ck.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            ck.close()
        export = [dict(r) for r in c.execute("SELECT * FROM active_memory ORDER BY record_id")]
        paths.write_private(folder / "exports" / "memory.json", canonical(export))
    c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
