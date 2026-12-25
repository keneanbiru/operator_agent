"""Dreaming: scheduled memory consolidation (M5, plan section 8 step 3; brief: "reads traces and memory, corrects
wrong notes, merges duplicates, links related entries").

Lightweight by approved decision (not a sixth always-running agent, no model call: cost $0, bounded by MAX_RECORDS
per run). Runs weekly in virtual time, plus a targeted run after a new owner correction; skips when there is no new
evidence. One run, in ONE transaction:
  1. reads the durable buffer: memory records created since the last committed run (the cursor), never
     forgotten records, never its own notes, never per-message markers (inbound:*);
  2. for each touched (scope, subject, key) with more than one sourced value in its history, writes one note
     "dream:<key>" (kind inference) that merges duplicate values and lists every source (provenance);
  3. flags differing values as a contradiction (memory_contradictions) - it never picks a winner;
  4. respects replace/forget: skips suppressed subjects, fields and sources (forget.blocked), and forget treats a
     note as part of the field it consolidates (forget.affected), so it is never resurrected;
  5. commits the notes and the advanced cursor together. A crash before the commit leaves the buffer unprocessed
     (re-run gives the same notes); after it, the period is recorded and never re-run.
It writes memory notes, contradiction flags and its own run record only: no price, rule, tier, permission,
approval, budget or eval changes (M5-06)."""
import json
import time

from . import faults, memory, policy, trace
from .db import canonical, tx

MAX_RECORDS = 2000      # per run; the rest stays in the buffer for the next run (deferred, never dropped)


def _norm(value):
    return " ".join(str(value).split()).casefold()


def period_due(c, run, now):
    """'targeted:<correction id>' for an owner correction newer than the last run, else 'week:<ISO year-week>'."""
    last = c.execute("SELECT max(cursor) FROM dream_runs WHERE run_id=?", (run,)).fetchone()[0] or 0
    done = {r[0] for r in c.execute("SELECT period FROM dream_runs WHERE run_id=?", (run,))}
    for (cid,) in c.execute("SELECT correction_id FROM owner_corrections WHERE run_id=? ORDER BY rowid", (run,)):
        if f"targeted:{cid}" not in done:
            return f"targeted:{cid}"
    y, w, _ = policy.vtime(now).isocalendar()
    return f"week:{y}-W{w:02d}"


def run(c, run_id, now, *, period=None, limit=MAX_RECORDS):
    """One dreaming run. Returns its summary dict (also stored in dream_runs and the trace)."""
    from .forget import blocked
    period = period or period_due(c, run_id, now)
    started = time.monotonic()
    with tx(c):
        if c.execute("SELECT 1 FROM dream_runs WHERE run_id=? AND period=?", (run_id, period)).fetchone():
            return dict(period=period, skipped="already done")
        cursor = c.execute("SELECT max(cursor) FROM dream_runs WHERE run_id=?", (run_id,)).fetchone()[0] or 0
        buffer = c.execute(
            "SELECT * FROM memory_records WHERE run_id=? AND created_at>? AND status!='forgotten' "
            "AND key NOT GLOB 'dream:*' AND key NOT GLOB 'inbound:*' ORDER BY created_at, rowid LIMIT ?",
            (run_id, cursor, limit)).fetchall()
        summary = dict(period=period, read=len(buffer), notes=0, merged=0, contradictions=0, skipped=None,
                       deferred=len(buffer) == limit)
        if not buffer:
            summary["skipped"] = "no new evidence"
            c.execute("INSERT INTO dream_runs VALUES (?,?,?,?,?,?,?)", (run_id, period, cursor, 0, 0,
                                                                         summary["skipped"], now))
            return summary
        groups = list(dict.fromkeys((r["scope"], r["subject"], r["key"]) for r in buffer))
        for scope, subject, key in groups:
            if blocked(c, run_id, subject, None, scope, key):
                continue
            hist = [r for r in c.execute(
                "SELECT * FROM memory_records WHERE run_id=? AND scope=? AND subject=? AND key=? "
                "AND status IN ('current','replaced') ORDER BY version", (run_id, scope, subject, key))
                    if not blocked(c, run_id, None, r["evidence"])]
            if len(hist) < 2:
                continue
            values = {}
            for r in hist:
                values.setdefault(_norm(r["value"]), []).append(r)
            current = [r for r in hist if r["status"] == "current"]
            note = dict(key=key, current=current[0]["value"] if current else None,
                        current_record=current[0]["record_id"] if current else None,
                        sources=sorted({r["evidence"] for r in hist}), records=[r["record_id"] for r in hist],
                        distinct_values=len(values), contradiction=len(values) > 1,
                        values=[dict(value=rs[-1]["value"], sources=sorted({r["evidence"] for r in rs}))
                                for rs in values.values()])
            memory.put_in_tx(c, run_id=run_id, scope=scope, subject=subject, key=f"dream:{key}", value=canonical(note),
                             evidence=(current[0] if current else hist[-1])["evidence"], kind="inference")
            summary["notes"] += 1
            summary["merged"] += len(hist) - len(values)
            if len(values) > 1:
                summary["contradictions"] += 1
                c.execute("INSERT OR REPLACE INTO memory_contradictions VALUES (?,?,?,?,?,?)",
                          (run_id, scope, subject, key, canonical(note["records"]), now))
        faults.point("dream:before_commit")
        c.execute("INSERT INTO dream_runs VALUES (?,?,?,?,?,?,?)",
                  (run_id, period, buffer[-1]["created_at"], summary["merged"], summary["contradictions"], None, now))
        summary["seconds"] = round(time.monotonic() - started, 4)
        trace.record(c, trigger=f"tick:{now}", agent="lead-agent", action="dream_run",
                     reason=f"{summary['notes']} notes, {summary['merged']} duplicates merged, "
                            f"{summary['contradictions']} contradictions flagged from {len(buffer)} records",
                     run_id=run_id, virtual_at=now, context=summary, cost_usd=0.0)
    return summary


def maybe(c, run_id, now):
    """Tick hook: run when a period is due; the period key makes replayed ticks harmless."""
    period = period_due(c, run_id, now)
    if c.execute("SELECT 1 FROM dream_runs WHERE run_id=? AND period=?", (run_id, period)).fetchone():
        return None
    return run(c, run_id, now, period=period)


def notes(c, run_id, subject):
    return [dict(r, value=json.loads(r["value"])) for r in c.execute(
        "SELECT * FROM active_memory WHERE run_id=? AND subject=? AND key GLOB 'dream:*'", (run_id, subject))]
