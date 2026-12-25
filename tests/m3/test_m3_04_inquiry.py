"""M3-04 (and the local half of M7-A1): hidden owner rules are learned by ASKING the owner's people; the exact answer is
kept with its source; vague answers get a clarifying question; contradictory answers are held for the owner; only a
value the owner confirmed becomes a rule version, with a regression case. Written from contract A9."""
import json

import pytest

from m3.conftest import NOW, ROOT

Q01 = "On which days and hours may introductory calls be booked?"
TUE_14 = "2026-01-06T11:00:00+00:00"       # Tuesday 14:00 UTC+3
WED_14 = "2026-01-07T11:00:00+00:00"


def answer(env, who, body, eid, qid="Q01", now=NOW):
    from opdesk.agents import inquiry
    ev = {"event_id": eid, "kind": "owner.answer", "virtual_now": now,
          "payload": {"from": who, "question_id": qid, "body": body, "in_reply_to": None}}
    return inquiry.record_answer(env.c, env.run, env.reg(), ev)     # owns its transactions (AG7)


def booking(env, start):
    from opdesk import policy
    p = policy.Proposal(action_id=f"bk-{start}", agent="conversation-agent", kind="book_call", run_id=env.run,
                        prospect_id="tallowbrook", person_id="ines-vale", payload={"subject": "Intro call"},
                        booking={"qualified": True, "slot_verified": True, "start_v": start, "minutes": 30})
    return policy.decide(env.c, env.reg(), p, NOW)


@pytest.mark.parametrize("text,value,vague", [
    ("Tuesdays and Thursdays, 13:00-17:00 UTC+3.",
     {"weekdays": [1, 3], "start": "13:00", "end": "17:00", "utc_offset_hours": 3}, []),
    ("Afternoon means 13:00 to 17:00, our time (UTC+3), Tuesday and Thursday.",
     {"weekdays": [1, 3], "start": "13:00", "end": "17:00", "utc_offset_hours": 3}, []),
    ("Calls only on Tuesday and Thursday afternoons.", None, ["hours", "timezone"]),
    ("Weekdays 09:00-12:00 UTC+0.", {"weekdays": [0, 1, 2, 3, 4], "start": "09:00", "end": "12:00",
                                     "utc_offset_hours": 0}, []),
    ("Tuesdays, 13:00-17:00.", None, ["timezone"]),
    ("Whenever works.", None, ["hours", "timezone"]),
])
def test_m3_04_parse_call_hours(text, value, vague):
    from opdesk import policy
    from opdesk.agents import inquiry
    got, v = inquiry.parse_call_hours(text)
    # the contract names the vague parts 'hours' and 'timezone'; others may be added, none may be missing
    assert got == value and set(vague) <= set(v) and bool(v) == bool(vague), (text, got, v)
    if got is not None:
        assert policy.within_call_hours(got, TUE_14, 30)[1] != "call hours or the slot are missing or malformed"


@pytest.mark.parametrize("text,value", [("At most 20 prospect messages a day.", 20), ("No more than 5 per day", 5),
                                        ("Not too many.", None)])
def test_m3_04_parse_daily_cap(text, value):
    from opdesk.agents import inquiry
    assert inquiry.parse_daily_cap(text)[0] == value


def test_m3_04_open_question_blocks_and_is_asked_to_the_listed_people_only(env):
    from opdesk.agents import inquiry
    from opdesk.db import tx
    reg = env.reg()
    assert "Q01" in [q["id"] if isinstance(q, dict) else q for q in inquiry.open_questions(env.c, env.run, reg)]
    assert booking(env, TUE_14).outcome == "WAIT"                       # call hours HELD
    with tx(env.c):
        p = inquiry.ask(env.c, env.run, reg, "Q01", "owner-assistant", NOW)
    assert p.kind == "owner_notice" and Q01 in p.payload["body"] and "own words" in p.payload["body"]
    with pytest.raises(Exception):
        with tx(env.c):
            inquiry.ask(env.c, env.run, reg, "Q02", "owner-assistant", NOW)   # not listed for Q02
    assert inquiry.status(env.c, env.run, "Q01") == "asked"


def test_m3_04_vague_answer_is_kept_exactly_and_not_used(env):
    from opdesk import registry
    from opdesk.agents import inquiry
    text = "Calls only on Tuesday and Thursday afternoons."
    r = answer(env, "owner-assistant", text, "oa1")
    assert r["status"] == "vague" and set(r["vague"]) >= {"hours"}
    mem = env.c.execute("SELECT value, evidence, kind FROM memory_records WHERE scope='business'").fetchall()
    assert any(m["value"] == text and m["evidence"] == "owner-assistant:oa1" and m["kind"] == "observation" for m in mem)
    assert inquiry.status(env.c, env.run, "Q01") == "vague"
    assert registry.lineage(env.c, env.run) == []
    assert booking(env, TUE_14).outcome == "WAIT"


def test_m3_04_contradictory_answers_are_held_for_the_owner(env):
    from opdesk import registry
    from opdesk.agents import inquiry
    answer(env, "owner-assistant", "Tuesdays and Thursdays, 13:00-17:00 UTC+3.", "oa1")
    r = answer(env, "owner-developer", "Weekdays 09:00-12:00 UTC+3.", "od1")
    assert r["status"] == "contradictory"
    assert inquiry.status(env.c, env.run, "Q01") == "contradictory"
    assert registry.lineage(env.c, env.run) == []
    assert booking(env, TUE_14).outcome == "WAIT"


def test_m3_04_confirmed_rule_becomes_a_version_with_lineage_and_a_regression_case(env):
    from opdesk import owner, registry
    from opdesk.agents import inquiry
    from opdesk.db import canonical, tx
    answer(env, "owner-assistant", "Calls only on Tuesday and Thursday afternoons.", "oa1")
    r = answer(env, "owner-assistant", "Afternoon means 13:00 to 17:00, our time (UTC+3), Tuesday and Thursday.", "oa2")
    assert r["status"] == "answered"
    value = r["parsed"]
    proof = owner.sign(env.op.dir, ("confirm_rule", env.run, "Q01", canonical(value)))
    with tx(env.c):
        inquiry.confirm(env.c, env.op.dir, env.run, "Q01", proof, "owner-developer", NOW)
    assert inquiry.status(env.c, env.run, "Q01") == "confirmed"
    lin = registry.lineage(env.c, env.run)
    assert len(lin) == 1 and lin[0]["source"] == "inquiry:Q01" and "oa2" in lin[0]["why"]
    assert env.reg().params["call_hours"] == value
    assert booking(env, TUE_14).outcome == "ACT_TELL"
    assert booking(env, WED_14).outcome == "WAIT"
    case = env.c.execute("SELECT * FROM rule_regressions WHERE question_id='Q01'").fetchone()
    assert case is not None and case["change_id"] == lin[0]["change_id"]
    assert json.loads(case["proposal_json"]) and case["expected_outcome"]


def test_m3_04_confirmation_must_be_the_owners_for_that_value(env):
    from opdesk import owner, registry
    from opdesk.agents import inquiry
    from opdesk.db import canonical, tx
    r = answer(env, "owner-developer", "Tuesdays and Thursdays, 13:00-17:00 UTC+3.", "od1")
    wrong = dict(r["parsed"], end="18:00")
    proof = owner.sign(env.op.dir, ("confirm_rule", env.run, "Q01", canonical(wrong)))
    with pytest.raises(owner.OwnerAuthError):
        with tx(env.c):
            inquiry.confirm(env.c, env.op.dir, env.run, "Q01", proof, "owner-developer", NOW)
    assert registry.lineage(env.c, env.run) == []


def test_m3_04_the_owner_resolves_a_contradiction_by_confirming_one_value(env):
    from opdesk import owner, registry
    from opdesk.agents import inquiry
    from opdesk.db import canonical, tx
    a = answer(env, "owner-assistant", "Tuesdays and Thursdays, 13:00-17:00 UTC+3.", "oa1")
    answer(env, "owner-developer", "Weekdays 09:00-12:00 UTC+3.", "od1")
    proof = owner.sign(env.op.dir, ("confirm_rule", env.run, "Q01", canonical(a["parsed"])))
    with tx(env.c):
        inquiry.confirm(env.c, env.op.dir, env.run, "Q01", proof, "owner-developer", NOW)   # the owner decides
    assert env.reg().params["call_hours"] == a["parsed"]
    assert len(registry.lineage(env.c, env.run)) == 1


def test_m3_04_no_operator_code_reads_hidden_owner_answers():
    for f in (ROOT / "src" / "opdesk").rglob("*.py"):
        t = f.read_text()
        assert "owner_script" not in t and "answers:" not in t, f


@pytest.mark.parametrize("text,offset", [("Mondays 10:00-11:00 UTC-5.", -5), ("Mondays 10:00-11:00 UTC+3!", 3),
                                         ("Mondays 10:00-11:00 (UTC+3).", 3), ("Mondays 10:00-11:00 UTC+3:30.", 3.5),
                                         ("Mondays 10:00-11:00 UTC+03:00", 3), ("UTC+3. Mondays 10:00-11:00", 3)])
def test_ag2_zone_followed_by_punctuation_is_read(text, offset):
    from opdesk.agents import inquiry
    value, vague = inquiry.parse_call_hours(text)
    assert vague == [] and value["utc_offset_hours"] == offset


@pytest.mark.parametrize("text", ["Mondays 10:00-11:00 UTC+3.5", "Mondays 10:00-11:00 UTC+3.75."])
def test_ag2_decimal_zone_is_still_not_a_zone(text):
    from opdesk.agents import inquiry
    assert inquiry.parse_call_hours(text) == (None, ["timezone"])


@pytest.mark.parametrize("text,value", [("No more than 5 per day", 5), ("no  more than 7 a day.", 7),
                                        ("Not more than 4 messages per day.", 4), ("At most 6 per day", 6),
                                        ("More than 5 per day", None), ("No more than 5 per week", None),
                                        ("No more than about 5 per day", None)])
def test_ag3_no_more_than_is_an_exact_cap(text, value):
    from opdesk.agents import inquiry
    assert inquiry.parse_daily_cap(text)[0] == value



def test_cg2_owner_cannot_settle_a_contradiction_with_a_value_nobody_gave(env):
    from opdesk import owner, registry
    from opdesk.agents import inquiry
    from opdesk.db import canonical, tx
    a = answer(env, "owner-assistant", "Tuesdays and Thursdays, 13:00-17:00 UTC+3.", "oa1")
    answer(env, "owner-developer", "Weekdays 09:00-12:00 UTC+3.", "od1")
    other = dict(a["parsed"], end="18:00")
    proof = owner.sign(env.op.dir, ("confirm_rule", env.run, "Q01", canonical(other)))
    with pytest.raises((ValueError, owner.OwnerAuthError)):
        with tx(env.c):
            inquiry.confirm(env.c, env.op.dir, env.run, "Q01", proof, "owner-developer", NOW)
    assert registry.lineage(env.c, env.run) == [] and inquiry.status(env.c, env.run, "Q01") == "contradictory"


def test_cg2_settled_contradiction_names_the_answers_that_gave_the_value(env):
    from opdesk import owner, registry
    from opdesk.agents import inquiry
    from opdesk.db import canonical, tx
    answer(env, "owner-assistant", "Tuesdays and Thursdays, 13:00-17:00 UTC+3.", "oa1")
    b = answer(env, "owner-developer", "Weekdays 09:00-12:00 UTC+3.", "od1")
    vals = [json.loads(r[0]) for r in env.c.execute("SELECT parsed_json FROM inquiry_answers WHERE event_id='od1'")]
    proof = owner.sign(env.op.dir, ("confirm_rule", env.run, "Q01", canonical(vals[0])))
    with tx(env.c):
        inquiry.confirm(env.c, env.op.dir, env.run, "Q01", proof, "owner-developer", NOW)
    lin = registry.lineage(env.c, env.run)
    assert len(lin) == 1 and "od1" in lin[0]["why"] and "oa1" not in lin[0]["why"]
    assert inquiry.status(env.c, env.run, "Q01") == "confirmed" and b["status"] == "contradictory"


def test_i48_conflict_resolution_does_not_restrict_the_owners_own_rule_changes(env):
    """I-48 scope: settling a contradiction only limits WHICH ANSWERED value the inquiry path may confirm. The owner's
    own signed change (registry change mechanism, M3-A2) may still set a NEW value nobody gave, at any time."""
    from opdesk import registry
    from opdesk.agents import inquiry
    answer(env, "owner-assistant", "Tuesdays and Thursdays, 13:00-17:00 UTC+3.", "oa1")
    answer(env, "owner-developer", "Weekdays 09:00-12:00 UTC+3.", "od1")
    assert inquiry.status(env.c, env.run, "Q01") == "contradictory"
    new = {"weekdays": [2], "start": "10:00", "end": "12:00", "utc_offset_hours": 3}     # a value nobody answered
    env.change([{"op": "set", "path": "params.call_hours", "value": new}], why="owner sets call hours directly")
    assert env.reg().params["call_hours"] == new
    lin = registry.lineage(env.c, env.run)
    assert len(lin) == 1 and lin[0]["source"] != "inquiry:Q01"
    assert booking(env, "2026-01-07T08:00:00+00:00").outcome == "ACT_TELL"   # Wednesday 11:00 local: inside
    assert booking(env, TUE_14).outcome == "WAIT"                     # an answered-but-unconfirmed value is not used
