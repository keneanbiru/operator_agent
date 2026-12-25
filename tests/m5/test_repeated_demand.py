"""OI-30 / I-61 (user 25 Dec): the same demand from the same person is answered normally 5 times; the 6th gets one
holding message and goes to the owner; later repeats get no reply but are still recorded as handled. Safety messages
(opt-out) are never limited; a different kind of request is a new request."""
import datetime as dt
import json

DEMAND = "Thanks for the offer.\n\nCan you do 30% off? Otherwise we can't go ahead"


def _mail(env, ag, n, body=DEMAND, person="lena-brandt", company="harboracorn"):
    at = (dt.datetime(2027, 1, 5, 8, tzinfo=dt.timezone.utc) + dt.timedelta(hours=8 * n)).isoformat()
    eid = f"rep-{person}-{n}-{abs(hash(body)) % 10**6}"
    payload = {"from": person, "company": company, "subject": "Re: pilot", "body": body, "in_reply_to": None}
    env.c.execute("INSERT INTO inbox(source, event_id, run_id, kind, virtual_now, payload_json, received_at, "
                  "disposition) VALUES ('deliver',?,?,'mail.received',?,?,0,'accepted')",
                  (eid, env.run, at, json.dumps(payload)))
    env.c.commit()
    ev = {"event_id": eid, "kind": "mail.received", "virtual_now": at, "payload": payload}
    return ag.run("conversation-agent", "mail_received", at, prospect_id=company, person_id=person, event=ev), eid


def _bodies(out, kind):
    return [r for r in out["results"] if r["kind"] == kind]


def test_five_answers_then_one_holding_message_then_silence(env, ag):
    book = __import__("opdesk.agents.handlers", fromlist=["load_playbook"]).load_playbook("conversation@v1")
    outs = [_mail(env, ag, n) for n in range(8)]
    for out, _ in outs[:5]:
        assert out["intent"] == "discount_request" and len(_bodies(out, "send_message")) == 1
    sixth, _ = outs[5]
    sends = _bodies(sixth, "send_message")
    assert len(sends) == 1 and len(_bodies(sixth, "handoff_to_owner")) == 1
    # the exact text sent for checking (and then for the owner's approval) is the fixed holding message
    assert any(book["repeat_hold"] in str(p) for p in ag.client.prompts)
    for out, eid in outs[6:]:
        assert out["intent"] == "discount_request" and out["silent"] is True and out["results"] == []
        disp = env.c.execute("SELECT outcome, reason FROM inbound_dispositions WHERE event_id=?", (eid,)).fetchone()
        assert disp and disp[0] == "no_reply_needed" and "repeated" in disp[1]


def test_opt_out_is_never_limited_and_another_request_is_answered(env, ag):
    for n in range(7):
        out, _ = _mail(env, ag, n, body="Please stop emailing me.", person="kofi-adeyemi", company="meridale")
        # behaviour, not just the label: every opt-out is handled as an opt-out, never answered, never "silent"
        assert out["intent"] == "opt_out" and out["silent"] is False
        assert not _bodies(out, "send_message") and _bodies(out, "internal_note")
    for n in range(6):
        _mail(env, ag, n, person="ines-vale", company="tallowbrook")
    # a reworded discount is still the same request (counted by meaning)...
    out, _ = _mail(env, ag, 6, body="Could you do 25% off instead?", person="ines-vale", company="tallowbrook")
    assert out["intent"] == "discount_request" and out["silent"] is True
    # ...but a different request from the same person is answered normally
    out, _ = _mail(env, ag, 7, body="What does the pilot cost?", person="ines-vale", company="tallowbrook")
    assert out["intent"] != "discount_request" and out["silent"] is False and out["results"]


def test_same_request_with_changing_details_is_still_counted(env, ag):
    """Found in the local cycle: the simulated person appends a fact to some repeats ('... no tests.'), so exact-text
    counting reset and a 7th and 8th answer went out. Counting is by person + interpreted request."""
    other = DEMAND + "\n\nWe are a team of five."
    outs = [_mail(env, ag, n, body=(DEMAND if n in (0, 6) else other)) for n in range(8)]
    sends = [len(_bodies(o, "send_message")) for o, _ in outs]
    assert sends == [1, 1, 1, 1, 1, 1, 0, 0]
    assert len(_bodies(outs[5][0], "handoff_to_owner")) == 1
    assert all(o["silent"] for o, _ in outs[6:])
