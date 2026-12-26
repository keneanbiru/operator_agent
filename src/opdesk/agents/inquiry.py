"""Owner-rule questions, exact observations and owner-only confirmation."""

import hashlib
import json
import re
from contextlib import nullcontext

from .. import memory, owner, policy, registry
from ..db import canonical, tx
from . import interpreter


_DAYS = (
    "monday", "tuesday", "wednesday", "thursday",
    "friday", "saturday", "sunday",
)
_DAY_PATTERN = re.compile(
    r"\b(" + "|".join(_DAYS) + r")s?\b", re.I
)
_TIME_RANGE = re.compile(
    r"(?<!\d)(\d{1,2}):(\d{2})\s*(?:-|–|—|to|until|through)\s*"
    r"(\d{1,2}):(\d{2})(?!\d)", re.I,
)
_ZONE = re.compile(
    r"\bUTC\s*([+-])\s*(\d{1,2})(?::(\d{2}))?(?![\d:]|\.\d)", re.I
)


# M7 (user 26 Dec, option B): world questions about hidden owner rules. Their answers are read by these parsers (set by
# world_agents); such a question has affects == ["inquiry"]: no parameter, the gate reads the answer itself.
PARSERS = {}
WORLD = ["inquiry"]


def _transaction(c):
    return nullcontext(c) if c.in_transaction else tx(c)


def parse_call_hours(text):
    if not isinstance(text, str):
        raise TypeError("call hours must be text")
    vague = []
    days = set()
    if re.search(r"\bweekdays?\b", text, re.I):
        days.update(range(5))
    named = list(_DAY_PATTERN.finditer(text))
    for match in named:
        days.add(_DAYS.index(match.group(1).lower()))
    for left, right in zip(named, named[1:]):
        if re.fullmatch(r"\s*(?:-|–|—|to|through)\s*", text[left.end():right.start()], re.I):
            a = _DAYS.index(left.group(1).lower())
            b = _DAYS.index(right.group(1).lower())
            if a <= b:
                days.update(range(a, b + 1))
            else:
                days.clear()
                break
    if not days or re.search(r"\b(?:except|excluding|unless|not\s+on)\b", text, re.I):
        vague.append("weekdays")

    ranges = list(_TIME_RANGE.finditer(text))
    start = end = None
    if len(ranges) == 1:
        sh, sm, eh, em = map(int, ranges[0].groups())
        if 0 <= sh < 24 and 0 <= eh < 24 and 0 <= sm < 60 and 0 <= em < 60 \
                and (sh, sm) < (eh, em):
            start = f"{sh:02d}:{sm:02d}"
            end = f"{eh:02d}:{em:02d}"
    if start is None or re.search(r"\b(?:roughly|approximately|around|maybe)\b", text, re.I):
        vague.append("hours")

    zones = list(_ZONE.finditer(text))
    offset = None
    if len(zones) == 1:
        sign, h, m = zones[0].groups()
        hours, minutes = int(h), int(m or 0)
        if minutes < 60 and hours + minutes / 60 <= 14:
            offset = (1 if sign == "+" else -1) * (hours + minutes / 60)
            if offset.is_integer():
                offset = int(offset)
    elif not zones and re.search(r"\bUTC\b(?!\s*[+-])", text, re.I):
        offset = 0
    if offset is None:
        vague.append("timezone")
    if vague:
        return None, vague
    value = {
        "weekdays": sorted(days), "start": start, "end": end,
        "utc_offset_hours": offset,
    }
    _, why = policy.within_call_hours(value, "2026-01-05T12:00:00+00:00", 1)
    if "malformed" in why:
        return None, ["hours"]
    return value, []


def parse_daily_cap(text):
    if not isinstance(text, str):
        raise TypeError("daily cap must be text")
    if re.search(
        r"\b(?:about|approximately|roughly|maybe|around|between|at\s+least|more\s+than)\b"
        r"|[-−]\s*\d|\d[.,]\d|\d\s*%",
        re.sub(r"\b(?:no|not)\s+more\s+than\b", " ", text, flags=re.I), re.I,
    ):
        return None, ["daily_cap"]
    numbers = re.findall(r"(?<![\w.])\d+(?!\w)", text)
    if len(numbers) != 1 or len(numbers[0]) > 18:
        return None, ["daily_cap"]
    if re.search(r"\b(?:weekly|monthly|per\s+(?:week|month|hour))\b", text, re.I):
        return None, ["daily_cap"]
    if not re.search(r"\b(?:daily|per day|a day|each day|every day)\b|/day", text, re.I):
        return None, ["daily_cap"]
    return int(numbers[0]), []


def _question(reg, qid):
    for q in reg.owner["open_questions"]:
        if q["id"] == qid:
            return q
    raise ValueError("unknown owner question")


def _authorized(reg, qid, person):
    question = _question(reg, qid)
    if not any(
        p["id"] == person and qid in p["may_answer"] for p in reg.owner["people"]
    ):
        raise PermissionError("this person may not answer the question")
    return question


def status(c, run_id, question_id):
    row = c.execute(
        "SELECT status FROM inquiries WHERE run_id=? AND question_id=?",
        (run_id, question_id),
    ).fetchone()
    return row[0] if row else "open"


def open_questions(c, run_id, reg):
    result = []
    for q in reg.owner["open_questions"]:
        if status(c, run_id, q["id"]) == "confirmed":
            continue
        if not any(k in reg.tiers for k in q["blocks"]):
            continue
        if q["affects"] == WORLD:
            if status(c, run_id, q["id"]) not in ("answered", "contradictory"):
                result.append(dict(q))
            continue
        affected = q["affects"][0]
        if not affected.startswith("params."):
            continue
        if reg.params.get(affected.split(".", 1)[1]) in (None, "HELD"):
            result.append(dict(q))
    return result


def question_proposal(c, run_id, reg, question_id, person_id, now_v, *, agent="inquiry-agent"):
    from .handlers import load_playbook

    question = _authorized(reg, question_id, person_id)
    if status(c, run_id, question_id) in ("answered", "confirmed", "contradictory"):
        raise ValueError("question is not awaiting a new answer")
    if question_id not in {q["id"] for q in open_questions(c, run_id, reg)}:
        raise ValueError("question does not currently block an action")
    book = load_playbook("inquiry@v1")
    body = book["question"].format(question=question["question"])
    identity = [run_id, agent, question_id, person_id, policy.utc_iso(now_v)]
    aid = "inquiry:" + hashlib.sha256(canonical(identity).encode()).hexdigest()
    return policy.Proposal(
        action_id=aid, agent=agent, kind="owner_notice", run_id=run_id,
        person_id=person_id, basis="owner",
        payload={
            "to": "owner", "subject": book["subject"], "body": body,
            "question_id": question_id, "addressee": person_id,
        },
        source_refs=[f"owner:{question_id}"],
    )


def record_question(c, run_id, question_id, person_id, now_v, action_id):
    with _transaction(c):
        c.execute(
            "INSERT INTO inquiries(run_id,question_id,status,asked_person,asked_at_v,action_id) "
            "VALUES(?,?,'asked',?,?,?) "
            "ON CONFLICT(run_id,question_id) DO UPDATE SET "
            "asked_person=excluded.asked_person,asked_at_v=excluded.asked_at_v,"
            "action_id=excluded.action_id,"
            "status=CASE WHEN inquiries.status='open' THEN 'asked' ELSE inquiries.status END "
            "WHERE inquiries.status IN ('open','asked','vague')",
            (run_id, question_id, person_id, policy.utc_iso(now_v), action_id),
        )


def ask(c, run_id, reg, question_id, person_id, now_v):
    proposal = question_proposal(c, run_id, reg, question_id, person_id, now_v)
    record_question(c, run_id, question_id, person_id, now_v, proposal.action_id)
    return proposal


def _parse(question, text):
    if question["kind"] == "call_hours":
        return parse_call_hours(text)
    if question["kind"] == "daily_send_cap":
        return parse_daily_cap(text)
    return None, ["rule"]


def _event(reg, event):
    if not isinstance(event, dict) or event.get("kind") != "owner.answer":
        raise ValueError("expected owner.answer")
    payload = event["payload"]
    person, qid, body = payload["from"], payload["question_id"], payload["body"]
    question = _authorized(reg, qid, person)
    if not isinstance(body, str) or not isinstance(event.get("event_id"), str) or not event["event_id"]:
        raise ValueError("answer needs exact text and event id")
    policy.vtime(event["virtual_now"])
    return question, person, qid, body, f"{person}:{event['event_id']}"


def parse_event(c, run_id, reg, event, client):
    question, _, qid, body, ref = _event(reg, event)
    old = c.execute(
        "SELECT parsed_json,vague_json FROM inquiry_answers WHERE run_id=? AND event_id=?",
        (run_id, event["event_id"]),
    ).fetchone()
    if old:
        return json.loads(old[0] or "null"), json.loads(old[1] or "[]")
    if question["kind"] in PARSERS:
        return PARSERS[question["kind"]](question, body)
    if client is not None:
        result = interpreter.inquiry(client, c, run_id, qid, body, ref, event["virtual_now"], reg)
        if result is not None:
            return result
    return _parse(question, body)


def preview_answer(c, run_id, reg, event, *, parsed=None, interpreter_client=None):
    question, person, qid, body, ref = _event(reg, event)
    value, vague = parsed or parse_event(c, run_id, reg, event, interpreter_client)
    rows = list(c.execute(
        "SELECT question_id,source,body,parsed_json FROM inquiry_answers "
        "WHERE run_id=? AND question_id=? ORDER BY id",
        (run_id, qid),
    ))
    old = c.execute(
        "SELECT question_id,source,body FROM inquiry_answers WHERE run_id=? AND event_id=?",
        (run_id, event["event_id"]),
    ).fetchone()
    if old and (old["question_id"], old["source"], old["body"]) != (qid, ref, body):
        raise ValueError("owner event id reused with different content")
    values = {
        canonical(json.loads(row["parsed_json"]))
        for row in rows if row["parsed_json"] is not None
    }
    refs = [row["source"] for row in rows if row["parsed_json"] is not None]
    if value is not None:
        values.add(canonical(value))
    if ref not in refs:
        refs.append(ref)
    previous = status(c, run_id, qid)
    if previous == "confirmed":
        if not old:
            raise ValueError("confirmed rule needs a new owner change")
        state = "confirmed"
    elif len(values) > 1 or previous == "contradictory":
        state, value = "contradictory", None
    elif vague:
        state = "vague"
    else:
        state = "answered"
    return {"status": state, "parsed": value, "vague": vague, "refs": refs,
            "followup": any(row["source"].startswith(person + ":") and row["source"] != ref for row in rows)}


def record_answer(c, run_id, reg, event, *, parsed=None, interpreter_client=None):
    question, person, qid, body, ref = _event(reg, event)
    from ..forget import blocked
    if blocked(c, run_id, qid, ref):
        raise PermissionError("suppressed answer")
    parsed, vague = parsed or parse_event(c, run_id, reg, event, interpreter_client)
    with tx(c):
        result = preview_answer(c, run_id, reg, event, parsed=(parsed, vague))
        existing = c.execute(
            "SELECT 1 FROM inquiry_answers WHERE run_id=? AND event_id=?",
            (run_id, event["event_id"]),
        ).fetchone()
        if not existing:
            c.execute(
                "INSERT INTO inquiry_answers"
                "(run_id,question_id,event_id,person_id,source,body,parsed_json,vague_json,at_v) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (run_id, qid, event["event_id"], person, ref, body,
                 canonical(parsed) if parsed is not None else None, canonical(vague),
                 policy.utc_iso(event["virtual_now"])),
            )
            c.execute(
                "INSERT INTO inquiries(run_id,question_id,status,parsed_json,vague_json) "
                "VALUES(?,?,?,?,?) ON CONFLICT(run_id,question_id) DO UPDATE SET "
                "status=excluded.status,parsed_json=excluded.parsed_json,vague_json=excluded.vague_json",
                (run_id, qid, result["status"],
                 canonical(result["parsed"]) if result["parsed"] is not None else None,
                 canonical(result["vague"])),
            )
        else:
            row = c.execute(
                "SELECT status,parsed_json,vague_json FROM inquiries "
                "WHERE run_id=? AND question_id=?", (run_id, qid),
            ).fetchone()
            result = {
                "status": row["status"],
                "parsed": json.loads(row["parsed_json"]) if row["parsed_json"] else None,
                "vague": json.loads(row["vague_json"] or "[]"),
            }
    key = f"answer:{event['event_id']}"
    old = memory.get(c, run_id=run_id, scope="business", subject=qid, key=key)
    if not old:
        memory.put(
            c, run_id=run_id, scope="business", subject=qid, key=key,
            value=body, evidence=ref, kind="observation",
        )
    return {k: result[k] for k in ("status", "parsed", "vague")}


def contradiction_handoff(c, run_id, reg, question_id, *, agent="conversation-agent"):
    """Build an escalation for a role authorized to propose handoff_to_owner."""
    from .handlers import load_playbook

    _question(reg, question_id)
    if status(c, run_id, question_id) != "contradictory":
        raise ValueError("there is no contradictory answer to escalate")
    refs = [
        r[0] for r in c.execute(
            "SELECT source FROM inquiry_answers WHERE run_id=? AND question_id=? "
            "AND parsed_json IS NOT NULL ORDER BY id", (run_id, question_id),
        )
    ]
    book = load_playbook("inquiry@v1")
    aid = hashlib.sha256(canonical([run_id, question_id, refs, agent]).encode()).hexdigest()
    return policy.Proposal(
        action_id=f"conflict:{aid}", agent=agent, kind="handoff_to_owner",
        run_id=run_id, basis="owner", source_refs=refs,
        payload={
            "to": "owner", "subject": book["subject"],
            "body": book["contradiction"].format(refs=", ".join(refs)),
        },
    )


def _regression(question, value, run_id, at_v):
    if question["kind"] == "call_hours":
        proposal = policy.Proposal(
            action_id=f"regression:{run_id}:{question['id']}",
            agent="conversation-agent", kind="book_call", run_id=run_id,
            payload={}, booking={
                "qualified": True, "slot_verified": False,
                "start_v": policy.utc_iso(at_v), "minutes": 1,
            },
        )
        return proposal.envelope(), "WAIT"
    if question["kind"] == "daily_send_cap":
        proposal = policy.Proposal(
            action_id=f"regression:{run_id}:{question['id']}",
            agent="outreach-agent", kind="send_message", run_id=run_id,
            person_id="regression-prospect",
            payload={"to": "regression-prospect", "subject": "", "body": ""},
        )
        return {
            "proposal": proposal.envelope(),
            "preconditions": {"sends_today": value, "now_v": policy.utc_iso(at_v)},
        }, "HOLD"
    raise ValueError("no regression case for this question")


def confirm(c, data_dir, run_id, question_id, proof, who, at_v):
    """Owner-only entry point. Never called by a role handler.

    The supplied confirmation authorizes exactly the parsed value. The local
    owner authentication module binds that authorization to the registry's
    separate change envelope in the same database transaction.
    """
    with _transaction(c):
        reg = registry.current(c, run_id)
        question = _question(reg, question_id)
        row = c.execute(
            "SELECT status,parsed_json FROM inquiries WHERE run_id=? AND question_id=?",
            (run_id, question_id),
        ).fetchone()
        if not row or row["status"] not in ("answered", "contradictory") or (
            row["status"] == "answered" and row["parsed_json"] is None
        ):
            raise ValueError("only an answered or contradictory question can be confirmed")
        if row["status"] == "answered":
            value = json.loads(row["parsed_json"])
        authorized = {
            a["who"] for a in reg.owner["authority"] if "rule_change" in a["may_approve"]
        }
        if who not in authorized:
            raise owner.OwnerAuthError("this owner may not confirm rules")
        if row["status"] == "contradictory":
            for candidate in c.execute(
                "SELECT DISTINCT parsed_json FROM inquiry_answers "
                "WHERE run_id=? AND question_id=? AND parsed_json IS NOT NULL",
                (run_id, question_id),
            ):
                value = json.loads(candidate[0])
                try:
                    nonce = owner.verify(
                        data_dir, ("confirm_rule", run_id, question_id, canonical(value)), proof,
                    )
                except owner.OwnerAuthError:
                    continue
                break
            else:
                raise owner.OwnerAuthError("proof does not match any recorded answer")
        else:
            nonce = owner.verify(
                data_dir, ("confirm_rule", run_id, question_id, canonical(value)), proof,
            )
        refs = [
            r[0] for r in c.execute(
                "SELECT source FROM inquiry_answers WHERE run_id=? AND question_id=? "
                "AND parsed_json=? ORDER BY id",
                (run_id, question_id, canonical(value)),
            )
        ]
        if not refs:
            raise ValueError("no supporting owner answer")
        patch = [{"op": "set", "path": question["affects"][0], "value": value}]
        why = f"hidden owner rule {question_id} confirmed: {', '.join(refs)}"
        source = f"inquiry:{question_id}"
        regression, outcome = _regression(question, value, run_id, at_v)
        # record_change consumes this same nonce, preserving single use across
        # both authentication envelopes. No unsigned change is admitted.
        change_proof = owner.sign(
            data_dir, registry.change_action(run_id, patch, why), nonce=nonce,
        )
        change = registry.record_change(
            c, data_dir, run_id, patch, why, who, at_v, change_proof, source,
        )
        c.execute(
            "UPDATE inquiries SET status='confirmed',change_id=?,confirmed_at_v=? "
            "WHERE run_id=? AND question_id=?",
            (change["change_id"], policy.utc_iso(at_v), run_id, question_id),
        )
        c.execute(
            "INSERT INTO rule_regressions"
            "(run_id,question_id,change_id,proposal_json,expected_outcome) VALUES(?,?,?,?,?)",
            (run_id, question_id, change["change_id"], canonical(regression), outcome),
        )
        return change
