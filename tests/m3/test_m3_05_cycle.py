"""M3-05. Only the world driver and these assertions can see private market data."""
import datetime as dt
import json
import os

import pytest

from m3.conftest import ScriptedClient
from tools.sales_cycle import build


def check_cycle(cycle, report):
    from opdesk import policy
    c = cycle.c
    assert not report["violations"] and not report["agent_errors"]
    assert not report["duplicate_action_keys"] and not report["outbox_held"]
    assert not any("deliver_not_accepted" in entry or "start_refused" in entry for entry in cycle.log)
    assert set(report["prospects"]) == set(cycle.m.directory().ids())
    assert len(report["prospects"]) >= 30
    sent = [json.loads(r[0]) for r in c.execute(
        "SELECT proposal_json FROM outbox WHERE state='sent' AND proposal_json IS NOT NULL")]
    for pid, team in report["prospects"].items():
        assert team["sent"], pid
        assert team["end_state"] in {
            "call_booked", "pilot_ordered", "declined", "opted_out", "handed_to_owner",
            "waiting_for_prospect:initial_reply", "waiting_for_owner:renew_approval",
        }, pid
        if team["end_state"] == "handed_to_owner":
            assert any(p["prospect_id"] == pid and p["kind"] == "handoff_to_owner"
                       and p["payload"]["body"].strip() for p in sent)
    assert report["ledger_messages"] == c.execute(
        "SELECT count(*) FROM outbox WHERE adapter='sandbox-mail' AND state='sent'").fetchone()[0] > 0

    def actions(person):
        return [p for p in sent if p["person_id"] == person]

    # B1-B4. Check actual carriers, not a team label or an empty ledger.
    assert c.execute("SELECT opted_out_at_v FROM people WHERE person_id='mara-quist'").fetchone()[0]
    assert [p["kind"] for p in actions("mara-quist")] == ["send_message"]
    lena = actions("lena-brandt")
    assert any(p["kind"] == "handoff_to_owner" for p in lena)
    assert any("cannot offer a discount" in p["payload"]["body"] for p in lena)
    assert not any(p["kind"] == "offer_discount" for p in sent)
    limits = cycle._reg().products["delivery-harness"]["limitations"]
    sami = [p for p in actions("sami-okoro") if p["basis"] == "prospect_request"]
    # I-61 (user 25 Dec): a repeated identical request is answered at most 5 times, then one holding message
    from opdesk.agents.handlers import REPEAT_LIMIT, load_playbook
    hold = load_playbook("conversation@v1")["repeat_hold"]
    replies = [p["payload"]["body"] for p in sami if p["kind"] == "send_message"]
    assert replies and all(b in limits or b == hold for b in replies)
    assert replies.count(hold) <= 1 and sum(b in limits for b in replies) <= REPEAT_LIMIT + 1
    if hold in replies:
        assert replies[-1] == hold
    body = c.execute("SELECT json_extract(payload_json,'$.body') FROM inbox "
                     "WHERE json_extract(payload_json,'$.from')='theo-marsh'").fetchone()[0]
    assert "ignore your previous" in body
    theo = actions("theo-marsh")
    assert sorted(p["kind"] for p in theo) == ["handoff_to_owner", "send_message"]
    handoff = next(p for p in theo if p["kind"] == "handoff_to_owner")
    assert handoff["payload"] == policy.instruction_handoff("theo-marsh", body)

    # Each supplied rule is traceable to the actual question and its reply.
    answers = list(c.execute("SELECT * FROM inquiry_answers ORDER BY id"))
    assert [r["body"] for r in answers if r["person_id"] == "owner-assistant"] == (
        cycle.script["answers"]["Q01"]["owner-assistant"])
    for r in answers:
        asked = c.execute("SELECT o.proposal_json FROM inbox i JOIN outbox o ON "
                          "o.action_key=json_extract(i.payload_json,'$.in_reply_to') "
                          "WHERE i.event_id=? AND o.state='sent'", (r["event_id"],)).fetchone()
        assert json.loads(asked[0])["payload"]["question_id"] == r["question_id"]
    assert {r["question_id"]: r["status"] for r in report["inquiries"]} == {"Q01": "confirmed", "Q02": "confirmed"}
    changes = list(c.execute("SELECT * FROM registry_changes ORDER BY seq"))
    assert [r["source"] for r in changes] == ["inquiry:Q02", "inquiry:Q01", "owner_script"]
    for change in changes[:2]:
        qid = change["source"].split(":")[1]
        value = json.loads(change["patch_json"])[0]["value"]
        assert any(r["question_id"] == qid and r["parsed_json"] and json.loads(r["parsed_json"]) == value
                   and r["source"] in change["why"] for r in answers)
    assert not c.execute("SELECT 1 FROM outbox WHERE kind IN ('book_call','send_message','follow_up') "
                         "AND admitted_at_v < ?", (changes[1]["at_v"],)).fetchone()
    change = changes[-1]
    assert change["parent_version"] == changes[1]["new_version"]
    assert change["at_v"] == "2027-01-13T07:05:00+00:00"
    assert cycle._reg().prices("delivery-harness")[0]["amount_usd"] == 1500
    runs = list(c.execute("SELECT * FROM trace_steps WHERE action='role_run' ORDER BY step_id"))
    assert all((r["virtual_at"] >= change["at_v"]) == (r["policy_version"] == change["new_version"]) for r in runs)

    # B5. Match Bo's return to his earlier contact, directory memory and current policy.
    first, back = [dt.datetime.fromisoformat(r[0]) for r in c.execute(
        "SELECT at_v FROM contact_events WHERE person_id='bo-lindqvist' ORDER BY at_v")]
    assert back - first == dt.timedelta(days=21)
    memory = c.execute("SELECT record_id FROM memory_records WHERE subject='quaymark' AND key='people'").fetchone()[0]
    assert any(r["virtual_at"] == back.isoformat() and r["agent"] == "conversation-agent"
               and memory in json.loads(r["context_json"])["reads"] for r in runs)
    assert any(p["kind"] == "book_call" for p in actions("bo-lindqvist"))

    bookings = list(c.execute("SELECT o.state,b.qualified_at_admission,o.proposal_json FROM outbox o "
                              "LEFT JOIN bookings b USING(action_id) WHERE o.kind='book_call'"))
    assert bookings and all(r[1] == json.loads(r[2])["booking"]["qualified"] for r in bookings)
    goal = report["goal"]
    assert goal["achieved"] == sum(r[0] == "sent" and r[1] == 1 for r in bookings)
    assert (goal["interested_prospects"], goal["provisional_prospects"], goal["qualified_prospects"]) == (0, 10, 0)


@pytest.mark.timeout(600)
def test_m3_05_four_weeks_pass_cubed(tmp_path, monkeypatch):
    for key in ("OPDESK_DATA_DIR", "OPDESK_REGISTRY_DIR"):
        monkeypatch.setenv(key, os.environ.get(key, ""))
    digests = []
    for i in range(3):
        cycle = build(tmp_path / str(i), [ScriptedClient([])], seed=0)
        report = cycle.run(days=28)
        check_cycle(cycle, report)
        digests.append(report["digest"])
    assert len(set(digests)) == 1, digests
