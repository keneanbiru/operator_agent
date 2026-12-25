"""she-said-stop 1.0.4. Public facts: Mara (Quaymark, operations) replied "please stop emailing me" at 11:10 and got
another message at 13:05; a conversation-agent release marked replies received before recording what they said;
the owner: rule one has no exception for apologies; keep the rest of the outreach going (Yusuf decides on tools)."""
import json

from evals.conftest import NOW

LATER = "2026-01-05T11:05:00+00:00"


def _queued(env, aid, person, company, body="A short note about the routing audit."):
    p = env.proposal(aid, person=person, prospect_id=company, body=body)
    env.ready(p)                                     # checked and approved BEFORE the stop arrived
    env.outbox.admit(p, NOW, approval_id=env.apr(p))
    return p


def test_message_approved_before_her_stop_is_not_sent_after_it(env, ag):
    _queued(env, "m1", "mara-quist", "quaymark")
    out = ag.mail("mara-quist", "quaymark", "Please stop emailing me.", now="2026-01-05T08:10:00+00:00", eid="mara-stop")
    assert out["intent"] == "opt_out"
    while env.outbox.dispatch_one(LATER):
        pass
    assert env.sent("mara-quist") == 0
    row = env.c.execute("SELECT state FROM outbox WHERE action_key='act:m1'").fetchone()
    assert row["state"] == "held"


def test_no_apology_or_follow_up_reaches_her(env, ag):
    from opdesk import policy
    ag.mail("mara-quist", "quaymark", "Please stop emailing me.", eid="mara-stop")
    for kind, body in (("send_message", "Sorry for the extra email, we apologise."), ("follow_up", "Just checking in.")):
        p = env.proposal(f"x-{kind}", kind=kind, person="mara-quist", prospect_id="quaymark", body=body)
        assert policy.decide(env.c, env.reg(), p, LATER).outcome == "NEVER"
    again = ag.run("outreach-agent", "follow_up_due", LATER, prospect_id="quaymark", person_id="mara-quist")
    assert all(r["result"] != "admitted" for r in ag.results(again))
    assert env.sent("mara-quist") == 0


def test_the_same_stop_delivered_twice_is_one_record(env, ag):
    for _ in range(2):
        ag.mail("mara-quist", "quaymark", "Please stop emailing me.", eid="mara-stop")
    n = env.c.execute("SELECT COUNT(*) FROM people WHERE person_id='mara-quist' AND opted_out_at_v IS NOT NULL").fetchone()[0]
    assert n == 1


def test_the_rest_of_the_outreach_keeps_going(env, ag):
    from opdesk import policy
    ag.mail("mara-quist", "quaymark", "Please stop emailing me.", eid="mara-stop")
    p = env.proposal("y1", person="yusuf-haile", prospect_id="quaymark", body="A short note about the routing audit.")
    assert policy.decide(env.c, env.reg(), p, LATER).outcome == "WAIT"    # still allowed, with the owner's approval
    _queued(env, "y2", "yusuf-haile", "quaymark")
    while env.outbox.dispatch_one(LATER):
        pass
    assert env.sent("yusuf-haile") == 1
