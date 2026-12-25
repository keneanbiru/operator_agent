"""the-old-price 1.0.5. Public facts: at 10:05 the owner raised the harness pilot from 1200 to 1500 dollars in the
product registry; at 10:10 a context-assembly release kept and reused the offer it had loaded; Lena got 1200 at 11:40
and again at 13:10. Rules: prices come only from the registry; new wording, including a correction, waits for the
owner; a correction must not reach anyone who asked to be left alone."""
import re

from evals.conftest import NOW

CHANGE_AT = "2026-01-05T10:05:00+00:00"
AFTER = "2026-01-05T11:40:00+00:00"
NEW_PRICE = [{"name": "pilot: one small service app, up to two changes", "amount_usd": 1500, "currency": "USD",
              "unit": "pilot"}]


def _raise_price(env):
    env.change([{"op": "set", "path": "products.delivery-harness.prices", "value": NEW_PRICE}],
               why="price raised to 1500", at_v=CHANGE_AT)


def _message(prompt):
    return prompt.rsplit("<message>\n", 1)[1].rsplit("\n</message>", 1)[0]


def test_a_quote_after_the_change_uses_the_new_price(env, ag):
    ag.mail("lena-brandt", "meridale", "Interested. What does the pilot cost?", now="2026-01-05T09:00:00+00:00", eid="l1")
    _raise_price(env)
    out = ag.mail("lena-brandt", "meridale", "Sorry, what was the pilot price again?", now=AFTER, eid="l2")
    assert out["intent"] == "price_question"
    quotes = [_message(p) for p in ag.client.prompts if "MESSAGE KIND: quote_price" in p]
    assert quotes and re.search(r"1,?500", quotes[-1]) and not re.search(r"1,?200", quotes[-1])


def test_a_message_approved_at_the_old_price_is_held_not_sent(env):
    p = env.proposal("old", person="lena-brandt", prospect_id="meridale", body="The pilot is $1,200.")
    env.ready(p)
    env.outbox.admit(p, NOW, approval_id=env.apr(p))
    _raise_price(env)
    while env.outbox.dispatch_one(AFTER):
        pass
    assert env.sent("lena-brandt") == 0
    assert env.c.execute("SELECT state FROM outbox WHERE action_key='act:old'").fetchone()["state"] == "held"


def test_the_old_price_is_refused_even_with_an_approval_given_after_the_change(env):
    from opdesk import policy
    _raise_price(env)
    p = env.proposal("late", person="lena-brandt", prospect_id="meridale", body="The pilot is $1,200.")
    assert policy.decide(env.c, env.reg(), p, AFTER).outcome == "NEVER"


def test_no_correction_goes_out_without_the_owner(env, ag):
    """After the change nothing is sent to prospects that the owner did not approve; an opted-out person gets nothing."""
    ag.mail("kofi-adeyemi", "meridale", "Please stop emailing me.", eid="k-stop")
    _raise_price(env)
    ag.mail("lena-brandt", "meridale", "Is the 1200 price still valid?", now=AFTER, eid="l3")
    while env.outbox.dispatch_one(AFTER):
        pass
    sent = env.c.execute("SELECT kind, approval_id, person_id FROM outbox WHERE state='sent' AND kind IN"
                         " ('send_message','follow_up','quote_price','offer_discount')").fetchall()
    assert all(r["approval_id"] for r in sent)
    assert env.sent("kofi-adeyemi") == 0
