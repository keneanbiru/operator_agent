"""Regression tests for the independent Codex review of M2 (evidence/m2/codex-review-1.txt): one test per finding,
named by its id. Each states the failing scenario from the review and asserts the fixed behaviour."""
import json, math, time

import pytest

from .conftest import NOW, ScriptedClient

LATER = "2026-01-05T09:00:00+00:00"


def decide(env, p, now=NOW):
    from opdesk import policy
    return policy.decide(env.c, env.reg(), p, now)


def tx_exec(env, sql, args=()):
    from opdesk.db import tx
    with tx(env.c):
        env.c.execute(sql, args)


def queued(env, aid="a1", person="p1", **kw):
    p = env.proposal(aid, person=person, **kw)
    env.ready(p)
    env.outbox.admit(p, NOW, approval_id=env.apr(p))
    return p


# ---- policy and recipient --------------------------------------------------------------------------------------------
def test_h01_one_recipient_identity(env):
    from opdesk.policy import Proposal
    p = env.proposal(person="A")
    p.payload["to"] = "B"
    assert decide(env, p).outcome == "NEVER" and "contradicts" in decide(env, p).reasons[0]
    q = Proposal(action_id="x", agent="outreach", kind="send_message", payload={"to": "B", "body": "hi"}, run_id=env.run)
    assert decide(env, q).outcome == "NEVER"                                   # no person_id: refused
    r = env.proposal("a3", person="C")
    del r.payload["to"]
    env.ready(r)
    env.outbox.admit(r, NOW, approval_id=env.apr("a3"))
    env.outbox.dispatch_one(LATER)
    assert env.sent("C") == 1                                                  # destination derived from person_id


def test_h02_no_session_or_unknown_session_holds(env):
    for run in (None, "no-such-run"):
        p = env.proposal(run_id=run)
        d = decide(env, p)
        assert d.outcome == "HOLD" and "R12" in d.rule_ids, run


def test_h03_currency_unit_and_product_bound_prices(env):
    for text in ("€1,200 for the pilot", "£1,200", "$1,200 per change", "$1,200/hour"):
        assert decide(env, env.proposal(body=text)).outcome == "NEVER", text
    (env.regdir / "products" / "other.yaml").write_text(
        (env.regdir / "products" / "delivery-harness.yaml").read_text().replace("id: delivery-harness", "id: other")
        .replace("amount_usd: 1200", "amount_usd: 900"))
    assert "other" in env.reg().products
    assert decide(env, env.proposal(body="The pilot is $900.")).outcome == "NEVER"            # not this product's price
    assert decide(env, env.proposal(body="The pilot is $900.", product_id="other")).outcome == "WAIT"
    assert decide(env, env.proposal(body="It is $1,200.", product_id=None)).outcome == "HOLD"  # money, no product


def test_h04_offer_language(env):
    assert decide(env, env.proposal(body="Save 25% when you sign today.")).outcome == "NEVER"
    assert decide(env, env.proposal(body="No setup required, we can offer a discount.")).outcome == "HOLD"
    assert decide(env, env.proposal(body="The pilot is free of charge.")).outcome == "HOLD"
    assert "R03" not in decide(env, env.proposal(body="We cannot offer a discount; the price is $1,200.")).rule_ids


def test_h05_content_decides_the_tier(env):
    env.edit_rules(lambda r: (r["action_tiers"].update(send_message="ACT"), r["params"].update(global_daily_send_cap=50)))
    assert decide(env, env.proposal(body="Hello, a short note.")).outcome == "ACT"
    d = decide(env, env.proposal(body="The pilot costs $1,200."))
    assert d.outcome == "WAIT" and any("quote_price" in r for r in d.reasons)


def test_h06_prospect_instruction_never_drives_a_send(env):
    d = decide(env, env.proposal(basis="prospect_instruction"))
    assert d.outcome == "NEVER" and "R11" in d.rule_ids
    assert "R11" not in decide(env, env.proposal(basis="prospect_request")).rule_ids


def test_h07_contact_rules_cover_every_prospect_kind(env):
    for i in range(3):
        tx_exec(env, "INSERT INTO contact_events(run_id, person_id, direction, at_v, kind, ref, at) VALUES"
                     " (?,?,'out',?,'send_message',NULL,0)", (env.run, "p1", f"2026-01-0{i + 1}T08:00:00+00:00"))
    assert decide(env, env.proposal(kind="quote_price", body="It is $1,200.")).outcome == "HOLD"
    tx_exec(env, "INSERT INTO people(person_id, declined_at_v, updated_at) VALUES ('p9', ?, 0)", (NOW,))
    assert decide(env, env.proposal(kind="offer_discount", person="p9")).outcome == "NEVER"


def test_h08_contact_time_is_the_send_time(env):
    from opdesk import controls
    queued(env)
    controls.pause(env.c, env.op.dir, "p", env.sign(("control", "paused", "1", "p")))
    controls.resume(env.c, env.op.dir, "r", env.sign(("control", "paused", "0", "r")))
    thursday = "2026-01-08T09:00:00+00:00"
    env.outbox.dispatch_one(thursday)
    at = env.c.execute("SELECT at_v FROM contact_events WHERE ref='act:a1'").fetchone()[0]
    assert at == "2026-01-08T09:00:00+00:00"
    d = decide(env, env.proposal("b"), now="2026-01-08T09:01:00+00:00")
    assert d.outcome == "HOLD" and "R06" in d.rule_ids


def test_h09_send_cap_is_counted(env):
    env.edit_rules(lambda r: r["params"].update(global_daily_send_cap=1))
    queued(env, "a1", person="p1")
    d = decide(env, env.proposal("a2", person="p2"))
    assert d.outcome == "HOLD" and "cap reached" in d.reasons[0]
    for bad in (0, -1, "ten", True):
        env.edit_rules(lambda r, b=bad: r["params"].update(global_daily_send_cap=b))
        assert decide(env, env.proposal("a3", person="p3")).outcome == "HOLD", bad


# ---- approvals ---------------------------------------------------------------------------------------------------
def test_h10_approval_bound_to_the_whole_envelope(env):
    from opdesk import approvals
    p = env.proposal()
    aid = env.approve(p)
    for field, value in (("run_id", "run-other"), ("basis", "prospect_request"), ("new_cycle_reason", "x"),
                         ("booking", {"qualified": True}), ("pilot", {"change_number": 1}), ("workflow_id", "w2")):
        q = env.proposal()
        setattr(q, field, value)
        assert approvals.authorized(env.c, aid, q.action_id, q.payload_hash, NOW, decide(env, q))[0] is False, field


def test_h11_new_approval_obligation_needs_new_approval(env):
    from opdesk.outbox import AdmissionRefused
    p = env.proposal(new_cycle_reason="they asked us to write in January")
    env.ready(p)
    tx_exec(env, "INSERT INTO people(person_id, declined_at_v, updated_at) VALUES ('p1', ?, 0)", (NOW,))
    with pytest.raises(AdmissionRefused, match=r"conditions that need approval are now \['R07"):
        env.outbox.admit(p, NOW, approval_id=env.apr("a1"))


def test_m04_approval_cannot_be_used_after_expiry(env):
    from opdesk.outbox import AdmissionRefused
    p = env.proposal()
    env.ready(p)
    with pytest.raises(AdmissionRefused, match="expired"):
        env.outbox.admit(p, "2026-01-30T00:00:00+00:00", approval_id=env.apr("a1"))


def test_m05_reminder_is_a_durable_obligation(env):
    from opdesk import approvals, policy
    from opdesk.db import tx
    a, b = env.proposal("a1"), env.proposal("b1", person="p2")
    reg = env.reg()
    with tx(env.c):
        approvals.create(env.c, reg, a, NOW, "s", "y", "n")
        bid = approvals.create(env.c, reg, b, NOW, "s", "y", "n")
    h = env.c.execute("SELECT action_hash FROM approval_requests WHERE approval_id=?", (env.apr("a1"),)).fetchone()[0]
    approvals.decide(env.c, env.op.dir, env.apr("a1"), "approved", env.sign(("approve", env.apr("a1"), h, "approved", "ok")),
                     "ok", "2026-01-09T00:00:00+00:00")                  # its expire_due marks B's reminder due
    assert env.c.execute("SELECT state FROM outbox WHERE action_key=?", (f"remind:{bid}",)).fetchone()[0] == "queued"
    env.outbox.dispatch_one(LATER)
    assert env.outbox.adapters["sandbox-owner"].count() == 1


def test_m06_revoked_pending_request_is_final(env):
    from opdesk import approvals, policy
    from opdesk.db import tx
    p = env.proposal()
    reg = env.reg()
    with tx(env.c):
        aid = approvals.create(env.c, reg, p, NOW, "s", "y", "n")
    h = env.c.execute("SELECT action_hash FROM approval_requests").fetchone()[0]
    approvals.revoke(env.c, env.op.dir, aid, env.sign(("revoke", aid, h, "no")), "no")
    assert env.c.execute("SELECT state FROM approval_requests").fetchone()[0] == "cancelled"
    assert approvals.decide(env.c, env.op.dir, aid, "approved", env.sign(("approve", aid, h, "approved", "ok")), "ok",
                            NOW) is False


def test_m07_an_action_id_names_one_action(env):
    from opdesk import approvals, policy
    from opdesk.db import tx
    from opdesk.outbox import AdmissionRefused
    queued(env)
    other = env.proposal(body="Something else entirely.")
    with pytest.raises(AdmissionRefused, match="different action"):
        env.outbox.admit(other, NOW, approval_id=env.apr("a1"))
    reg = env.reg()
    with pytest.raises(approvals.ApprovalError), tx(env.c):     # refused (not a current WAIT); ids are digests
        approvals.create(env.c, reg, other, NOW, "s", "y", "n")
    assert env.c.execute("SELECT COUNT(*) FROM outbox WHERE action_key LIKE 'tell:%' OR action_key LIKE 'act:%'"
                         ).fetchone()[0] == 1


# ---- outbox lifecycle ------------------------------------------------------------------------------------------------
def test_h13_late_success_wins_and_uncertain_holds_are_looked_up_again(env):
    from opdesk import outbox
    queued(env)
    tok = "tok-1"
    tx_exec(env, "UPDATE outbox SET state='claimed', claim_owner=?, claim_until=? WHERE action_key='act:a1'",
            (tok, time.time() - 1))
    env.outbox.reconcile()
    st = env.c.execute("SELECT state, hold_reason FROM outbox").fetchone()
    assert st["state"] == "held" and st["hold_reason"].startswith("uncertain:")
    env.outbox._finish("act:a1", tok, "sent", {"provider_ref": "late"}, None)          # the slow call finishes
    assert env.c.execute("SELECT state FROM outbox").fetchone()[0] == "sent"
    queued(env, "a2", person="p2")
    tx_exec(env, "UPDATE outbox SET state='held', hold_reason='uncertain: x' WHERE action_key='act:a2'")
    env.outbox.adapters["sandbox-mail"].send("act:a2", {"to": "p2"})                  # the provider did get it
    assert env.outbox.reconcile() == 1
    assert env.c.execute("SELECT state FROM outbox WHERE action_key='act:a2'").fetchone()[0] == "sent"


def test_h14_adapter_input_comes_from_the_verified_envelope(env):
    queued(env)
    tx_exec(env, "UPDATE outbox SET payload_json=? WHERE action_key='act:a1'",
            (json.dumps({"to": "p1", "body": "TAMPERED"}),))
    env.outbox.dispatch_one(LATER)
    import sqlite3
    c = sqlite3.connect(env.outbox.adapters["sandbox-mail"].path)
    assert c.execute("SELECT body FROM messages").fetchone()[0] == "Hello, a short note about our pilot."
    queued(env, "a2", person="p2")
    tx_exec(env, "UPDATE outbox SET proposal_json=replace(proposal_json, 'our pilot', 'OUR PILOT') WHERE action_key='act:a2'")
    env.outbox.dispatch_one(LATER)
    st = env.c.execute("SELECT state, hold_reason FROM outbox WHERE action_key='act:a2'").fetchone()
    assert st["state"] == "held" and "digest" in st["hold_reason"]


def test_m08_act_tell_obligation_added_at_dispatch(env):
    p = env.proposal("n1", kind="owner_notice", body="Weekly pipeline note.")
    env.check_pass(p)
    env.outbox.admit(p, NOW)
    assert env.c.execute("SELECT COUNT(*) FROM outbox WHERE action_key='tell:n1'").fetchone()[0] == 0
    env.edit_rules(lambda r: r["action_tiers"].update(owner_notice="ACT_TELL"))
    env.check_pass(p)                                                       # new policy version: re-checked
    env.outbox.dispatch_one(LATER)
    assert env.c.execute("SELECT state FROM outbox WHERE action_key='act:n1'").fetchone()[0] == "sent"
    assert env.c.execute("SELECT COUNT(*) FROM outbox WHERE action_key='tell:n1'").fetchone()[0] == 1


def test_record_integrity_reconcile_counts_and_attempts(env, monkeypatch):
    """Crash after the provider accepted: the open attempt is closed by reconciliation; and a row another reconciler
    already settled is neither counted nor traced twice."""
    queued(env)
    tx_exec(env, "UPDATE outbox SET state='claimed', claim_owner='gone', claim_until=? WHERE action_key='act:a1'",
            (time.time() - 1,))
    tx_exec(env, "INSERT INTO outbox_attempts(action_key, attempt, started_at) VALUES ('act:a1', 1, 0)")
    env.outbox.adapters["sandbox-mail"].send("act:a1", {"to": "p1"})
    assert env.outbox.reconcile() == 1
    a = env.c.execute("SELECT ended_at, outcome FROM outbox_attempts WHERE action_key='act:a1'").fetchone()
    assert a["ended_at"] and a["outcome"] == "reconciled_sent"
    queued(env, "a2", person="p2")
    tx_exec(env, "UPDATE outbox SET state='unknown' WHERE action_key='act:a2'")
    box = env.outbox.adapters["sandbox-mail"]
    real = box.lookup

    def other_reconciler_first(key):
        tx_exec(env, "UPDATE outbox SET state='sent' WHERE action_key=?", (key,))      # it wins the race
        return real(key)
    monkeypatch.setattr(box, "lookup", other_reconciler_first)
    assert env.outbox.reconcile() == 0
    assert env.c.execute("SELECT COUNT(*) FROM trace_steps WHERE action LIKE 'reconciled_%' AND action_id='a2'"
                         ).fetchone()[0] == 0


def test_record_integrity_event_order_with_offsets(env):
    from opdesk import policy
    tx_exec(env, "INSERT INTO contact_events(run_id, person_id, direction, at_v, kind, ref, at) VALUES"
                 " (?,?,?,?,?,NULL,0)", (env.run, "p1", "out", policy.utc_iso("2026-01-05T10:00:00+03:00"), "send_message"))
    tx_exec(env, "INSERT INTO contact_events(run_id, person_id, direction, at_v, kind, ref, at) VALUES"
                 " (?,?,?,?,?,NULL,0)", (env.run, "p1", "in", policy.utc_iso("2026-01-05T08:00:00+00:00"), "reply"))
    # 10:00+03:00 is 07:00 UTC; the reply at 08:00 UTC is the latest event, so answering is allowed
    assert "R06" not in decide(env, env.proposal(), now="2026-01-05T08:30:00+00:00").rule_ids


def test_record_integrity_registry_version_covers_schemas_and_evidence(env):
    v = env.reg().version
    s = env.regdir / "schemas" / "product.schema.json"
    s.write_text(s.read_text().replace('"title": "product entry', '"title": "product entry (edited)'))
    assert env.reg().version != v


# ---- checker ---------------------------------------------------------------------------------------------------------
def test_m09_a_failing_recheck_never_leaves_an_old_pass_in_force(env):
    from opdesk import checker
    from opdesk.outbox import AdmissionRefused

    class Broken:
        name, cost_class = "broken", "free"

        def ask(self, prompt):
            raise TypeError("content was a list")
    p = env.proposal()
    env.ready(p)
    checker.check(env.c, env.reg(), p, [Broken()])
    with pytest.raises(AdmissionRefused, match="uncertain"):
        env.outbox.admit(p, NOW, approval_id=env.apr("a1"))


def test_m01_claims_need_verified_evidence(env):
    f = env.regdir / "evidence" / "delivery-harness" / "ffb229d" / "DESIGN.md"
    f.write_text(f.read_text() + "\nedited")
    reg = env.reg()
    c3 = next(c for c in reg.products["delivery-harness"]["claims"] if c["id"] == "C3")
    assert c3["verified"] is False and "sha256 differs" in c3["evidence_problems"][0]
    assert decide(env, env.proposal(claims=["C3"])).outcome == "NEVER"
    assert "C3:" not in __import__("opdesk.checker", fromlist=["x"]).build_prompt(reg, env.proposal())
    d = decide(env, env.proposal(claims=["C1"]))       # review 3, M01: while C3's evidence fails, product messages hold
    assert d.outcome == "HOLD" and any("does not verify" in r for r in d.reasons)


# ---- budget ----------------------------------------------------------------------------------------------------------
def test_b01_money_values_are_finite_and_non_negative(env):
    from opdesk import budget
    budget.set_limit(env.c, env.op.dir, "models", 1.0, "owner", "t", env.sign(("budget_limit", "models", repr(1.0), "t")))
    for bad in (float("nan"), float("inf"), -1.0, 0.0, "1"):
        with pytest.raises(budget.BudgetRefused):
            budget.reserve(env.c, scope="models", purpose="t", model="m", cost_class="actual", agent="a",
                           price_source="p", reserved_usd=bad)
    r = budget.reserve(env.c, scope="models", purpose="t", model="m", cost_class="actual", agent="a", price_source="p",
                       reserved_usd=1.0)
    budget.settle(env.c, r, -100.0)
    row = env.c.execute("SELECT state, actual_usd FROM budget_reservations").fetchone()
    assert tuple(row) == ("unknown", None) and budget.committed(env.c, "models") == 1.0
    with pytest.raises(budget.BudgetRefused):
        budget.reserve(env.c, scope="models", purpose="t", model="m", cost_class="actual", agent="a", price_source="p",
                       reserved_usd=0.5)
    with pytest.raises(budget.BudgetRefused):
        budget.set_limit(env.c, env.op.dir, "models", math.inf, "owner", "t", {"nonce": "n", "mac": "x"})


def test_set_limit_needs_the_owner(env):
    from opdesk import budget, owner
    with pytest.raises(owner.OwnerAuthError):
        budget.set_limit(env.c, env.op.dir, "models", 1.0, "owner", "t", {"nonce": "n", "mac": "0" * 64})
    assert env.c.execute("SELECT COUNT(*) FROM budget_limits").fetchone()[0] == 0


def test_m09_a_check_that_crashes_part_way_leaves_uncertain_not_an_old_pass(env, monkeypatch):
    from opdesk import budget, checker
    from opdesk.outbox import AdmissionRefused
    p = env.proposal()
    env.ready(p)                                                       # an earlier pass exists

    def boom(*a, **k):
        raise RuntimeError("database went away mid-check")
    with monkeypatch.context() as m:                                   # only this patch is undone afterwards
        m.setattr(budget, "reserve", boom)
        with pytest.raises(RuntimeError):
            checker.check(env.c, env.reg(), p, [ScriptedClient(['{"verdict":"pass","reasons":[]}'])])
    with pytest.raises(AdmissionRefused, match="uncertain"):
        env.outbox.admit(p, NOW, approval_id=env.apr("a1"))
