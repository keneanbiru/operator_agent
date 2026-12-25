"""Incoming contact observations and the contact records used by policy."""

import time

from .. import memory, policy
from ..db import tx


def _observe(c, run_id, person_id, key, value, source):
    old = memory.get(
        c, run_id=run_id, scope="prospect", subject=person_id, key=key
    )
    if old and old["evidence"] == source and old["value"] == value:
        return
    memory.put(
        c, run_id=run_id, scope="prospect", subject=person_id,
        key=key, value=value, evidence=source, kind="observation",
    )


def _validate(person_id, source, at_v):
    if not isinstance(person_id, str) or not person_id.strip():
        raise ValueError("a contact needs a person id")
    if not isinstance(source, str) or not source.strip():
        raise ValueError("a contact needs a source")
    return policy.utc_iso(at_v)


def _person(c, run_id, person_id, company=None):
    c.execute(
        "INSERT INTO people(person_id,run_id,company,updated_at) VALUES(?,?,?,?) "
        "ON CONFLICT(person_id) DO UPDATE SET "
        "run_id=excluded.run_id,company=COALESCE(excluded.company,people.company),"
        "updated_at=excluded.updated_at",
        (person_id, run_id, company, time.time()),
    )


def record_inbound(c, run_id, person_id, company, at_v, ref):
    instant = _validate(person_id, ref, at_v)
    with tx(c):
        old = c.execute(
            "SELECT person_id,at_v FROM contact_events "
            "WHERE run_id=? AND direction='in' AND ref=?",
            (run_id, ref),
        ).fetchone()
        if old:
            if old["person_id"] != person_id or policy.utc_iso(old["at_v"]) != instant:
                raise ValueError("inbound event id reused with different contact data")
        else:
            _person(c, run_id, person_id, company)
            c.execute(
                "INSERT INTO contact_events(run_id,person_id,direction,at_v,kind,ref,at) "
                "VALUES(?,?,'in',?,'mail.received',?,?)",
                (run_id, person_id, instant, ref, time.time()),
            )
    _observe(c, run_id, person_id, f"inbound:{ref}", instant, ref)


def record_opt_out(c, run_id, person_id, at_v, source):
    instant = _validate(person_id, source, at_v)
    with tx(c):
        _person(c, run_id, person_id)
        row = c.execute(
            "SELECT opted_out_at_v,opt_out_withdrawn_at_v FROM people WHERE person_id=?",
            (person_id,),
        ).fetchone()
        old = row["opted_out_at_v"]
        withdrawn = row["opt_out_withdrawn_at_v"]
        if not old or policy.vtime(instant) < policy.vtime(old):
            c.execute(
                "UPDATE people SET opted_out_at_v=?,opt_out_source=? WHERE person_id=?",
                (instant, source, person_id),
            )
        if withdrawn and policy.vtime(instant) >= policy.vtime(withdrawn):
            c.execute(
                "UPDATE people SET opt_out_withdrawn_at_v=NULL WHERE person_id=?",
                (person_id,),
            )
        c.execute(
            "INSERT OR IGNORE INTO contact_observations"
            "(run_id,person_id,kind,at_v,source) VALUES(?,?,'opt_out',?,?)",
            (run_id, person_id, instant, source),
        )
    _observe(c, run_id, person_id, "opted_out_at_v", instant, source)


def record_withdrawal(c, run_id, person_id, at_v, source):
    """Record an explicit withdrawal supplied by a trusted event classifier."""
    instant = _validate(person_id, source, at_v)
    with tx(c):
        row = c.execute(
            "SELECT opted_out_at_v,opt_out_withdrawn_at_v FROM people WHERE person_id=?",
            (person_id,),
        ).fetchone()
        if not row or not row["opted_out_at_v"]:
            raise ValueError("no opt-out to withdraw")
        latest = c.execute(
            "SELECT MAX(at_v) FROM contact_observations "
            "WHERE person_id=? AND kind='opt_out'",
            (person_id,),
        ).fetchone()[0]
        if policy.vtime(instant) <= policy.vtime(latest or row["opted_out_at_v"]):
            raise ValueError("withdrawal must follow the opt-out")
        previous = row["opt_out_withdrawn_at_v"]
        if not previous or policy.vtime(instant) > policy.vtime(previous):
            c.execute(
                "UPDATE people SET opt_out_withdrawn_at_v=?,updated_at=? WHERE person_id=?",
                (instant, time.time(), person_id),
            )
        c.execute(
            "INSERT OR IGNORE INTO contact_observations"
            "(run_id,person_id,kind,at_v,source) VALUES(?,?,'withdrawal',?,?)",
            (run_id, person_id, instant, source),
        )
    _observe(c, run_id, person_id, "opt_out_withdrawn_at_v", instant, source)


def record_decline(c, run_id, person_id, at_v, source):
    instant = _validate(person_id, source, at_v)
    with tx(c):
        _person(c, run_id, person_id)
        row = c.execute(
            "SELECT declined_at_v FROM people WHERE person_id=?", (person_id,)
        ).fetchone()
        if not row["declined_at_v"] or policy.vtime(instant) > policy.vtime(row["declined_at_v"]):
            c.execute(
                "UPDATE people SET declined_at_v=? WHERE person_id=?",
                (instant, person_id),
            )
    _observe(c, run_id, person_id, "declined_at_v", instant, source)
