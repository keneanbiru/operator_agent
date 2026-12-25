"""Regression tests for the FOURTH independent Codex review of M2 (evidence/m2/codex-review-4.txt). Root causes were
written first (evidence/m2/root-causes-review-4.md, RA-RE); one test per failing scenario of the review's table."""
import pytest

from .conftest import NOW


def decide(env, p, now=NOW):
    from opdesk import policy
    return policy.decide(env.c, env.reg(), p, now)


def tx_exec(env, sql, args=()):
    from opdesk.db import tx
    with tx(env.c):
        env.c.execute(sql, args)


def state(env, key):
    r = env.c.execute("SELECT state FROM outbox WHERE action_key=?", (key,)).fetchone()
    return r[0] if r else None


# ---- RA: one definition of the approval --------------------------------------------------------------------------
def test_r4_ra_h11_an_approval_for_other_conditions_is_not_used_when_they_disappear(env):
    from opdesk.outbox import AdmissionRefused
    tx_exec(env, "INSERT INTO people(person_id, declined_at_v, updated_at) VALUES ('p1', '2026-01-04T08:00:00+00:00', 0)")
    p = env.proposal(body="We have something new.", new_cycle_reason="New published result")
    assert decide(env, p).wait_rules == ["R07:after_decline:2026-01-04T08:00:00+00:00"]
    aid = env.ready(p)                                       # approved for {after_decline}
    tx_exec(env, "INSERT INTO contact_events(run_id, person_id, direction, at_v, kind, ref, at) VALUES"
                 " (?, 'p1', 'in', '2026-01-05T07:00:00+00:00', 'reply', NULL, 0)", (env.run,))   # they write again
    assert decide(env, p).outcome == "WAIT" and decide(env, p).wait_rules == []
    with pytest.raises(AdmissionRefused, match="conditions that need approval are now"):
        env.outbox.admit(p, NOW, approval_id=aid)


def test_r4_ra_n6_create_cannot_be_given_a_decision():
    import inspect
    from opdesk import approvals
    assert list(inspect.signature(approvals.create).parameters)[:4] == ["c", "reg", "proposal", "now_v"]


def test_r4_ra_p3b_an_expired_question_is_asked_again(env):
    from opdesk.outbox import AdmissionRefused
    p = env.proposal()
    first = env.ready(p)
    env.outbox.admit(p, NOW, approval_id=first)
    late = "2026-01-20T08:00:00+00:00"                       # past the 7-day expiry
    env.outbox.dispatch_one(late)
    assert state(env, "act:a1") == "held"
    second = env.outbox.request_approval(p, late, "s", "y", "n")
    assert second != first and second.endswith(".2") and second.rsplit(".", 1)[0] == first.rsplit(".", 1)[0]
    env.approve_id(second, late)
    assert env.outbox.reauthorize(p, late, approval_id=second) == "act:a1"
    assert env.outbox.dispatch_one(late) == "act:a1" and env.sent("p1") == 1


def test_r4_ra_a_refused_question_is_not_asked_again_unchanged(env):
    from opdesk import approvals
    from opdesk.db import tx
    p = env.proposal()
    aid = env.approve(p, decision="refused")
    with pytest.raises(approvals.ApprovalError, match="refused"), tx(env.c):
        approvals.create(env.c, env.reg(), p, NOW, "s", "y", "n")
    assert aid.endswith(".1")


# ---- RB: executor-owned evaluation of an existing action ---------------------------------------------------------
def test_r4_rb_p3a_a_queued_action_gets_its_replacement_approval(env):
    p = env.proposal()
    v1 = env.ready(p)
    env.outbox.admit(p, NOW, approval_id=v1)                 # queued under V1
    env.edit_rules(lambda r: r["params"].update(unanswered_gap_hours=50))     # V2, still WAIT
    env.check_pass(p)
    v2 = env.outbox.request_approval(p, NOW, "s", "y", "n")   # possible while queued (own reservation ignored)
    env.approve_id(v2)
    assert env.outbox.reauthorize(p, NOW, approval_id=v2) == "act:a1"
    assert env.outbox.dispatch_one(NOW) == "act:a1" and env.sent("p1") == 1


def test_r4_rb_admit_refuses_to_attach_an_approval_silently(env):
    from opdesk.outbox import AdmissionRefused
    env.edit_rules(lambda r: r["action_tiers"].update(owner_notice="ACT"))
    p = env.proposal("n1", kind="owner_notice")
    env.check_pass(p)
    env.outbox.admit(p, NOW)                                 # stored without approval
    with pytest.raises(AdmissionRefused, match="another approval"):
        env.outbox.admit(p, NOW, approval_id="apr:something")


# ---- RC: the dispatch decision owns the new-cycle marker ---------------------------------------------------------
def test_r4_rc_q1_an_old_new_cycle_marker_does_not_survive_reauthorization(env):
    def act_tier(r):
        r["action_tiers"]["send_message"] = "ACT"
        r["params"]["global_daily_send_cap"] = 10
    env.edit_rules(act_tier)
    for t in ("2025-12-20T08:00:00+00:00", "2025-12-22T09:00:00+00:00", "2025-12-24T10:00:00+00:00"):
        tx_exec(env, "INSERT INTO contact_events(run_id, person_id, direction, at_v, kind, ref, at) VALUES"
                     " (?, 'p1', 'out', ?, 'send_message', NULL, 0)", (env.run, t))
    a = env.proposal(body="A new published result.", new_cycle_reason="New published result")
    assert decide(env, a).new_cycle
    aid = env.ready(a)
    env.outbox.admit(a, NOW, approval_id=aid)
    env.edit_rules(lambda r: r["params"].update(max_unanswered_outreach=4))   # V2: not a new cycle any more
    env.check_pass(a)
    env.outbox.reauthorize(a, NOW)
    assert env.outbox.dispatch_one(NOW) == "act:a1"
    kinds = [r[0] for r in env.c.execute("SELECT kind FROM contact_events WHERE person_id='p1' AND direction='out'")]
    assert "new_cycle" not in kinds                          # four ordinary unanswered contacts
    d = decide(env, env.proposal("b1", body="Following up."), "2026-01-08T09:00:00+00:00")
    assert d.outcome == "HOLD" and "R07" in d.rule_ids, d     # quiet period after the fourth


# ---- RD: notices decided only when their action is final ---------------------------------------------------------
def test_r4_rd_q2_the_owner_notice_survives_a_recoverable_hold(env):
    from opdesk import checker
    from .conftest import ScriptedClient
    p = env.proposal("h1", kind="handoff_to_owner")
    env.check_pass(p)
    env.outbox.admit(p, NOW)                                 # act:h1 + tell:h1
    checker.check(env.c, env.reg(), p, [ScriptedClient(['{"verdict":"fail","reasons":["no"]}'])])
    env.outbox.dispatch_one(NOW)
    assert state(env, "act:h1") == "held"
    env.outbox.dispatch_one(NOW)
    assert state(env, "tell:h1") == "queued"                 # not cancelled while the action can still recover
    env.check_pass(p)
    env.outbox.reauthorize(p, NOW)
    while env.outbox.dispatch_one(NOW) is not None:
        pass
    assert state(env, "act:h1") == "sent" and state(env, "tell:h1") == "sent"
    assert env.outbox.adapters["sandbox-owner"].lookup("tell:h1") is not None


# ---- RE: whole-structure settings ------------------------------------------------------------------------------
@pytest.mark.parametrize("hours", [
    {"weekdays": {0: False}, "start": "09:00", "end": "17:00", "utc_offset_hours": 0},
    {"weekdays": [], "start": "09:00", "end": "17:00", "utc_offset_hours": 0},
    {"weekdays": [0, 0], "start": "09:00", "end": "17:00", "utc_offset_hours": 0},
    {"weekdays": [0], "start": "09:00", "end": "17:00", "utc_offset_hours": 0, "extra": 1},
    [("weekdays", [0])]])
def test_r4_re_m02_call_hours_structure_is_checked_whole(hours):
    from opdesk.policy import within_call_hours
    ok, why = within_call_hours(hours, "2026-12-28T10:00:00+00:00", 30)
    assert not ok and "malformed" in why


# ---- review 5, RF (evidence/m2/root-causes-review-5.md): only the newest asking of a question authorizes --------
def test_r5_rf_s1_an_older_yes_does_not_survive_a_later_refusal(env):
    from opdesk import approvals
    from opdesk.outbox import AdmissionRefused
    p = env.proposal()
    q1 = env.ready(p)
    env.outbox.admit(p, NOW, approval_id=q1)
    late = "2026-01-20T08:00:00+00:00"                          # after Q.1 expired
    q2 = env.outbox.request_approval(p, late, "s", "y", "n")
    env.approve_id(q2, late, decision="refused")                # the owner says no to the same question
    stale = "2026-01-05T12:00:00+00:00"                         # a worker with an older virtual time
    ok, why = approvals.authorized(env.c, q1, p.action_id, p.payload_hash, stale, decide(env, p, stale))
    assert ok is False and "later" in why
    with pytest.raises(AdmissionRefused):
        env.outbox.reauthorize(p, stale, approval_id=q1)
    env.outbox.dispatch_one(stale)
    assert env.sent("p1") == 0
