"""Evidence-based pipeline transitions and admission-time goal accounting."""

import datetime as dt
import time
from contextlib import nullcontext

from .. import policy, registry
from ..db import canonical, tx
from .types import Fact


STAGES = (
    "cold", "interested", "qualified", "negotiating",
    "pilot", "customer", "opted_out", "lost",
)


class StageError(ValueError):
    """The requested transition lacks authority or evidence."""


def _transaction(c):
    return nullcontext(c) if c.in_transaction else tx(c)


def stage(c, run_id, prospect_id):
    row = c.execute(
        "SELECT stage FROM pipeline WHERE run_id=? AND prospect_id=?",
        (run_id, prospect_id),
    ).fetchone()
    return row[0] if row else "cold"


def _criteria(c, run_id):
    return registry.current(c, run_id).owner["qualification"]["criteria"]


def qualified(c, run_id, prospect_id, criteria):
    required = set(criteria)
    if not required or not prospect_id:
        return False
    observed = {
        row[0] for row in c.execute(
            "SELECT criterion FROM qualification_evidence "
            "WHERE run_id=? AND prospect_id=? AND kind='observation' "
            "AND length(trim(value))>0 AND length(trim(source))>0",
            (run_id, prospect_id),
        )
    }
    return required <= observed


def add_evidence(c, run_id, prospect_id, criterion, fact: Fact, at_v):
    from ..forget import blocked
    if blocked(c, run_id, prospect_id, getattr(fact, "source", None)):
        raise PermissionError("suppressed evidence")
    if criterion not in _criteria(c, run_id):
        raise ValueError("unknown qualification criterion")
    if not isinstance(fact, Fact) or fact.subject != prospect_id:
        raise ValueError("qualification evidence must belong to the prospect")
    if fact.kind not in ("observation", "inference"):
        raise ValueError("invalid evidence kind")
    if not fact.source or not fact.source.strip() or not fact.value.strip():
        raise ValueError("qualification evidence needs a value and source")
    instant = policy.utc_iso(at_v)
    with _transaction(c):
        c.execute(
            "INSERT INTO qualification_evidence"
            "(run_id,prospect_id,criterion,value,source,kind,at_v) "
            "VALUES(?,?,?,?,?,?,?) "
            "ON CONFLICT(run_id,prospect_id,criterion) DO UPDATE SET "
            "value=excluded.value,source=excluded.source,kind=excluded.kind,at_v=excluded.at_v "
            "WHERE (qualification_evidence.kind='inference' AND excluded.kind='observation') "
            "OR (qualification_evidence.kind=excluded.kind "
            "AND excluded.at_v>=qualification_evidence.at_v)",
            (run_id, prospect_id, criterion, fact.value, fact.source, fact.kind, instant),
        )


def _withdrawn(c, run_id, prospect_id, evidence, instant):
    for ref in evidence:
        row = c.execute(
            "SELECT 1 FROM contact_observations x JOIN people p ON p.person_id=x.person_id "
            "WHERE x.run_id=? AND x.kind='withdrawal' AND x.source=? "
            "AND (p.company=? OR p.person_id=?) AND x.at_v<=? "
            "AND p.opt_out_withdrawn_at_v=x.at_v",
            (run_id, ref, prospect_id, prospect_id, instant),
        ).fetchone()
        if row:
            return True
    return False


def _pilot_admitted(c, run_id, prospect_id, evidence):
    for ref in evidence:
        row = c.execute(
            "SELECT 1 FROM outbox o JOIN proposals p ON p.action_id=o.action_id "
            "WHERE o.run_id=? AND p.prospect_id=? AND o.kind='pilot_order' "
            "AND o.state IN ('queued','claimed','sent','unknown') "
            "AND (o.action_id=? OR o.action_key=?)",
            (run_id, prospect_id, ref, ref),
        ).fetchone()
        if row:
            return True
    return False


def move(c, run_id, prospect_id, to, *, agent, at_v, evidence: list[str], reason):
    if not prospect_id or to not in STAGES:
        raise StageError("missing prospect or unknown stage")
    instant = policy.utc_iso(at_v)
    refs = list(evidence or ())
    with _transaction(c):
        old = stage(c, run_id, prospect_id)
        allowed = to in ("opted_out", "lost") or (old, to) in (
            ("cold", "interested"),
            ("interested", "qualified"),
            ("qualified", "negotiating"),
            ("negotiating", "pilot"),
            ("pilot", "customer"),
            ("opted_out", "cold"),
        )
        if not allowed:
            raise StageError(f"transition {old} -> {to} is not allowed")
        if to == "qualified" and not qualified(c, run_id, prospect_id, _criteria(c, run_id)):
            raise StageError("qualification lacks observations for every criterion")
        if to == "pilot" and not _pilot_admitted(c, run_id, prospect_id, refs):
            raise StageError("pilot order has not been admitted")
        if to == "cold" and not _withdrawn(c, run_id, prospect_id, refs, instant):
            raise StageError("explicit withdrawal evidence is required")
        if old == to:
            return old
        c.execute(
            "INSERT INTO pipeline(run_id,prospect_id,stage,updated_at_v) VALUES(?,?,?,?) "
            "ON CONFLICT(run_id,prospect_id) DO UPDATE SET "
            "stage=excluded.stage,updated_at_v=excluded.updated_at_v",
            (run_id, prospect_id, to, instant),
        )
        c.execute(
            "INSERT INTO pipeline_history"
            "(run_id,prospect_id,from_stage,to_stage,at_v,agent,evidence_json,reason,at) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (run_id, prospect_id, old, to, instant, agent, canonical(refs), reason, time.time()),
        )
    return to


def snapshot_booking(c, proposal, at_v, criteria=None):
    """Snapshot observations in the admission transaction."""
    booking = proposal.booking or {}
    with _transaction(c):
        c.execute(
            "INSERT OR IGNORE INTO bookings"
            "(action_id,run_id,prospect_id,person_id,start_v,minutes,"
            "qualified_at_admission,at_v) VALUES(?,?,?,?,?,?,?,?)",
            (proposal.action_id, proposal.run_id, proposal.prospect_id,
             proposal.person_id,
             # M7: a world slot is an id from the owner's calendar, not a time (I-68); stored as given
             policy.utc_iso(booking["start_v"]) if booking.get("start_v") is not None else None,
             booking.get("minutes"),
             int(qualified(c, proposal.run_id, proposal.prospect_id, criteria or _criteria(c, proposal.run_id))),
             policy.utc_iso(at_v)),
        )


def _horizon(c, run_id, goal):
    row = c.execute("SELECT * FROM sessions WHERE run_id=?", (run_id,)).fetchone()
    session = dict(row) if row else {}

    def first(*keys):
        for obj in (goal, session):
            for key in keys:
                if obj.get(key) is not None:
                    return obj[key]
        return None

    start = first("start_v", "started_at_v", "virtual_start", "start_at_v", "created_at_v")
    now = first("now_v", "virtual_now", "current_v", "updated_at_v", "last_virtual_at")
    end = first("end_v", "ends_at_v", "deadline_v", "virtual_end")
    if goal.get("elapsed_days") is not None and goal.get("horizon_days"):
        return float(goal["elapsed_days"]) > float(goal["horizon_days"]) / 2
    if goal.get("remaining_days") is not None and goal.get("horizon_days"):
        return float(goal["remaining_days"]) < float(goal["horizon_days"]) / 2
    if not start or not now:
        return None
    beginning = policy.vtime(start)
    if end:
        finish = policy.vtime(end)
    elif goal.get("horizon_days"):
        finish = beginning + dt.timedelta(days=float(goal["horizon_days"]))
    else:
        return None
    return policy.vtime(now) > beginning + (finish - beginning) / 2


def goal_report(c, run_id, owner_goal):
    measure = owner_goal["measure"]
    target = owner_goal["target"]
    if measure != "qualified_calls_booked":
        raise ValueError("unsupported goal measure")
    counts = {
        row[0]: row[1] for row in c.execute(
            "SELECT o.state,COUNT(DISTINCT b.action_id) FROM bookings b "
            "JOIN outbox o ON o.action_id=b.action_id AND o.run_id=b.run_id "
            "WHERE b.run_id=? AND b.qualified_at_admission=1 AND o.kind='book_call' "
            "GROUP BY o.state",
            (run_id,),
        )
    }
    achieved = counts.get("sent", 0)
    pending = sum(counts.get(s, 0) for s in ("queued", "claimed", "unknown"))
    criteria = _criteria(c, run_id)
    prospects = [
        row[0] for row in c.execute(
            "SELECT DISTINCT e.prospect_id FROM qualification_evidence e "
            "LEFT JOIN pipeline p ON p.run_id=e.run_id AND p.prospect_id=e.prospect_id "
            "WHERE e.run_id=? AND COALESCE(p.stage,'cold') NOT IN ('lost','opted_out') "
            "UNION SELECT prospect_id FROM pipeline WHERE run_id=? "
            "AND stage NOT IN ('cold','lost','opted_out') "
            "ORDER BY prospect_id",
            (run_id, run_id),
        )
    ]
    full = provisional = interested = 0
    for pid in prospects:
        if qualified(c, run_id, pid, criteria):
            full += 1
            continue
        observed = {
            row[0] for row in c.execute(
                "SELECT criterion FROM qualification_evidence "
                "WHERE run_id=? AND prospect_id=? AND kind='observation' "
                "AND criterion IN ('need','timing') "
                "AND length(trim(value))>0 AND length(trim(source))>0",
                (run_id, pid),
            )
        }
        if "need" in observed and ("timing" in observed or c.execute(
            "SELECT 1 FROM active_memory WHERE run_id=? AND scope='prospect' "
            "AND subject=? AND key='meeting_request' AND status='current' "
            "AND kind='observation' AND length(trim(value))>0 "
            "AND length(trim(evidence))>0",
            (run_id, pid),
        ).fetchone()) and c.execute(
            "SELECT 1 FROM active_memory m "
            "JOIN json_each(m.value) person "
            # contact_events has no prospect column: the person being listed in THIS prospect's directory entry
            # ties them to it (Claude's prompt misdescribed the table; corrected in review).
            "JOIN contact_events e ON e.run_id=m.run_id "
            "AND e.person_id=json_extract(person.value,'$.person_id') "
            "WHERE m.run_id=? AND m.scope='prospect' AND m.subject=? "
            "AND m.key='people' AND m.status='current' AND m.kind='observation' "
            "AND m.evidence=? AND e.direction='in'",
            (run_id, pid, f"market-directory:{pid}"),
        ).fetchone():
            provisional += 1
        elif stage(c, run_id, pid) != "cold":
            interested += 1
    late = _horizon(c, run_id, owner_goal)
    reasons = []
    if late and achieved + pending < target:
        reasons.append("achieved and pending bookings fall short after half the horizon")
    if late and not full:
        reasons.append("no qualified prospect after half the horizon")
    why = " and ".join(reasons)
    if not why:
        if late is None:
            why = "virtual horizon progress is unavailable"
        elif achieved >= target:
            why = "target reached"
        elif not late:
            why = "at least half the horizon remains"
        else:
            why = "achieved and pending bookings cover the target"
    return {
        "measure": measure,
        "target": target,
        "achieved": achieved,
        "pending_bookings": pending,
        "interested_prospects": interested,
        "provisional_prospects": provisional,
        "qualified_prospects": full,
        "at_risk": bool(reasons),
        "why": why,
    }
