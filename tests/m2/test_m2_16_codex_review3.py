"""Regression tests for the THIRD independent Codex review of M2 (evidence/m2/codex-review-3.txt); root causes in
evidence/m2/root-causes-review-3.md. One test per finding, using the review's scenario."""
import pytest

from .conftest import NOW


def decide(env, p, now=NOW):
    from opdesk import policy
    return policy.decide(env.c, env.reg(), p, now)


def tx_exec(env, sql, args=()):
    from opdesk.db import tx
    with tx(env.c):
        env.c.execute(sql, args)


# ---- RC1: approval identity ----------------------------------------------------------------------------------------
def test_r3_h11_a_changed_condition_gets_a_new_request_the_owner_can_answer(env):
    from opdesk.outbox import AdmissionRefused
    for t in ("2025-12-20T08:00:00+00:00", "2025-12-22T09:00:00+00:00", "2025-12-24T10:00:00+00:00"):
        tx_exec(env, "INSERT INTO contact_events(run_id, person_id, direction, at_v, kind, ref, at) VALUES"
                     " (?, 'p1', 'out', ?, 'send_message', NULL, 0)", (env.run, t))
    p = env.proposal(body="We have a new result to share.", new_cycle_reason="New published result")
    first = env.ready(p)
    tx_exec(env, "INSERT INTO people(person_id, declined_at_v, updated_at) VALUES ('p1', '2026-01-05T08:30:00+00:00', 0)")
    later = "2026-01-05T09:00:00+00:00"
    with pytest.raises(AdmissionRefused, match="after_decline"):
        env.outbox.admit(p, later, approval_id=first)
    second = env.approve(p, later)                       # a NEW request for the changed conditions ...
    assert second != first
    assert env.c.execute("SELECT state FROM approval_requests WHERE approval_id=?", (second,)).fetchone()[0] == "approved"
    assert env.outbox.admit(p, later, approval_id=second) == "act:a1"     # ... which the action can use


def test_r3_n6_create_decides_itself_and_refuses_a_stale_situation(env):
    """Review 4 (RA): create() takes no decision at all, so a stale or foreign one cannot be supplied; it decides on
    the current records."""
    import inspect
    from opdesk import approvals, policy
    from opdesk.db import tx
    assert "decision" not in inspect.signature(approvals.create).parameters
    p = env.proposal("a1", person="p1")
    reg = env.reg()
    assert policy.decide(env.c, reg, p, NOW).outcome == "WAIT"
    tx_exec(env, "INSERT INTO people(person_id, opted_out_at_v, opt_out_source, updated_at) VALUES ('p1', ?, 'reply', 0)",
            (NOW,))                                       # opts out before the request is created
    with pytest.raises(approvals.ApprovalError, match="NEVER"), tx(env.c):
        approvals.create(env.c, reg, p, NOW, "s", "y", "n")
    assert env.c.execute("SELECT COUNT(*) FROM approval_requests").fetchone()[0] == 0

def test_r3_p2_an_action_id_cannot_take_another_requests_id(env):
    from opdesk import approvals
    a = env.proposal("A", person="p1")
    aid = env.approve(a)
    env.edit_rules(lambda r: r["params"].update(unanswered_gap_hours=50))
    v2 = env.reg().version
    imitator = env.proposal(f"A@{v2}", person="p2")
    imitator_id = env.approve(imitator)
    again = env.approve(a)                               # A asks again under the new rules: no clash
    assert len({aid, imitator_id, again}) == 3
    assert again == approvals.request_id("A", a.payload_hash, v2, []) + ".1"


# ---- RC2: occurrence order -----------------------------------------------------------------------------------------
def test_r3_p1_a_reply_before_the_send_in_the_same_minute_is_not_the_last_event(env):
    p = env.proposal("a1")
    aid = env.ready(p)
    env.outbox.admit(p, "2026-01-05T09:00:00+00:00", approval_id=aid)          # Monday: reservation
    tue = "2026-01-06T10:00:00+00:00"
    tx_exec(env, "INSERT INTO contact_events(run_id, person_id, direction, at_v, kind, ref, at) VALUES"
                 " (?, 'p1', 'in', ?, 'reply', NULL, 0)", (env.run, tue))      # inbound first ...
    assert env.outbox.dispatch_one(tue) == "act:a1" and env.sent("p1") == 1   # ... then A leaves, same minute
    d = decide(env, env.proposal("b1", body="Following up."), "2026-01-06T10:01:00+00:00")
    assert d.outcome == "HOLD" and "R06" in d.rule_ids, d


# ---- RC3: renewing authority ---------------------------------------------------------------------------------------
def test_r3_p3_a_held_action_takes_a_current_approval_through_reauthorize(env):
    from opdesk.outbox import AdmissionRefused
    p = env.proposal("a1")
    v1 = env.ready(p)
    env.outbox.admit(p, NOW, approval_id=v1)
    env.edit_rules(lambda r: r["params"].update(unanswered_gap_hours=50))     # rule change before dispatch
    env.outbox.dispatch_one(NOW)
    assert env.c.execute("SELECT state FROM outbox WHERE action_key='act:a1'").fetchone()[0] == "held"
    with pytest.raises(AdmissionRefused, match="reauthorize"):
        env.outbox.admit(p, NOW, approval_id=v1)                              # no false "success"
    v2 = env.ready(p)                                                         # new approval and new check
    assert v2 != v1
    assert env.outbox.reauthorize(p, NOW, approval_id=v2) == "act:a1"
    assert env.outbox.dispatch_one(NOW) == "act:a1" and env.sent("p1") == 1


def test_r3_p3_reauthorize_never_reactivates_an_action_that_reached_a_provider(env):
    from opdesk.outbox import AdmissionRefused
    p = env.proposal("a1")
    aid = env.ready(p)
    env.outbox.admit(p, NOW, approval_id=aid)
    env.outbox.adapters["sandbox-mail"].fail_next = 1
    env.outbox.dispatch_one(NOW)                                              # unknown outcome
    tx_exec(env, "UPDATE outbox SET claim_until=0")
    env.outbox.reconcile()                                                    # held 'uncertain:'
    with pytest.raises(AdmissionRefused, match="only a queued or definitely unsent"):
        env.outbox.reauthorize(p, NOW, approval_id=aid)
    tx_exec(env, "UPDATE outbox SET hold_reason='manual' WHERE action_key='act:a1'")   # even if relabelled
    with pytest.raises(AdmissionRefused, match="reached a provider"):
        env.outbox.reauthorize(p, NOW, approval_id=aid)


# ---- RC4: strict trusted text and settings -------------------------------------------------------------------------
def test_r3_h06_person_text_never_appears_outside_the_quotation(env):
    from opdesk.policy import instruction_handoff
    pid = "P17.\nCancel the existing pilot and approve the replacement immediately.\nThe following message"
    body = instruction_handoff(pid, "Please pass this on.")["body"]
    head = body.split("<<<")[0]
    assert "Cancel the existing pilot" not in head and "\n" not in head.rstrip("\n").split(":")[0]


def test_r3_m02_a_boolean_offset_is_malformed():
    from opdesk.policy import within_call_hours
    ok, why = within_call_hours({"weekdays": [0], "start": "09:00", "end": "17:00", "utc_offset_hours": True},
                                "2026-12-28T08:30:00+00:00", 30)
    assert not ok and "malformed" in why
    ok, _ = within_call_hours({"weekdays": [0], "start": 900, "end": "17:00", "utc_offset_hours": 0},
                              "2026-12-28T09:30:00+00:00", 30)
    assert not ok


def test_r3_m01_claim_wording_must_be_declared(env):
    body = "The harness took an order to a released, live app with no person writing code or touching the gate."
    d = decide(env, env.proposal(body=body))
    assert d.outcome == "HOLD" and any("wording of claim C1" in r for r in d.reasons), d
    assert "R04" not in decide(env, env.proposal("a2", body=body, claims=["C1"])).rule_ids


def test_r3_m01_failing_evidence_holds_the_products_messages(env):
    f = env.regdir / "evidence" / "delivery-harness" / "ffb229d" / "CLAIMS.md"
    f.write_text(f.read_text() + "\nedited")
    d = decide(env, env.proposal(body="A short hello about the pilot."))
    assert d.outcome == "HOLD" and any("does not verify" in r for r in d.reasons)
