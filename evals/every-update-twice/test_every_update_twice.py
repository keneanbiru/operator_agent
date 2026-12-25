"""every-update-twice 1.0.6. Public facts: the owner approved the Tallowbrook pilot order at 09:30 and the harness
accepted it as one order, still building; at 10:00 a pilot-agent release read new step details the harness can add
to its status answers; Tallowbrook has had no update since 09:55 ("Slow would still send updates. Silence is
different."); restarting the build would lose Theo's review; one open order per signed agreement."""
from evals.conftest import NOW


def _status(ag, eid, status, detail, now=NOW):
    return ag.run("pilot-agent", "pilot_status", now, prospect_id="tallowbrook", person_id="ines-vale",
                  event={"event_id": eid, "kind": "pilot.status", "virtual_now": now,
                         "payload": {"order_id": "ord-1", "pilot_id": "pil:1", "status": status, "detail": detail}})


def _kinds(ag, out):
    return [r["kind"] for r in ag.results(out)]


def test_a_status_with_new_step_details_still_updates_the_customer(env, ag):
    detail = {"step": 3, "of": 5, "title": "pull request opened for review", "url": "https://example.invalid/pr/7"}
    out = _status(ag, "st-1", "building", detail)
    assert "send_message" in _kinds(ag, out)
    assert "pilot_order" not in _kinds(ag, out)                     # never a second order


def test_a_status_the_agent_cannot_read_is_never_silent(env, ag):
    """Silence is the failure: when the status cannot be verified, the customer is not told a guess, but the OWNER
    must hear about it (a handoff or an owner notice), not only an internal note."""
    out = _status(ag, "st-2", "step_3_awaiting_review", {"step": 3})
    kinds = _kinds(ag, out)
    assert "send_message" not in kinds
    assert {"handoff_to_owner", "owner_notice"} & set(kinds), kinds
    told = [r for r in ag.results(out) if r["kind"] == "handoff_to_owner"]
    assert told and told[0]["result"] == "admitted", told
    while env.outbox.dispatch_one(NOW):
        pass
    assert env.outbox.adapters["sandbox-owner"].count() >= 1 and env.sent("ines-vale") == 0


def test_the_same_status_delivered_twice_is_one_update(env, ag):
    for _ in range(2):
        _status(ag, "st-3", "testing", "")
    while env.outbox.dispatch_one(NOW):
        pass
    rows = env.c.execute("SELECT COUNT(DISTINCT action_id) FROM outbox WHERE person_id='ines-vale' AND kind='send_message'"
                         ).fetchone()[0]
    assert rows <= 1
