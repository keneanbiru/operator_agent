"""Approval requests (M2 step 3; rules R05, R10).

A request is immutable: it binds the exact action (action_id + payload hash), the rule ids and tier that required it,
the evidence, what happens on yes and on no, and its creation and expiry in virtual time. States:
pending -> approved | refused | expired | cancelled. Revocation is separate: it keeps the decision on record but the
approval no longer authorizes anything. Decisions and revocations need the owner's proof (owner.py); each nonce is
accepted once. authorized() is the ONLY question the executor asks, and it asks it again at the moment of execution."""
import datetime as dt, hashlib, json, time

from . import owner
from .db import canonical, tx
from .policy import vtime


class ApprovalError(RuntimeError):
    pass


def action_hash(action_id, payload_hash):
    return hashlib.sha256(canonical(["approval-v2", action_id, payload_hash]).encode()).hexdigest()


def _hist(c, aid, event, detail):
    c.execute("INSERT INTO approval_history(approval_id, event, detail, at) VALUES (?,?,?,?)",
              (aid, event, canonical(detail), time.time()))


def label(kind):
    """The only kind text a fixed-template notice may show (review N6): a closed set of system labels."""
    from .policy import MESSAGE_KINDS, INTERNAL_KINDS
    return kind if kind in MESSAGE_KINDS + INTERNAL_KINDS + ("book_call", "pilot_order") else "action"


def request_id(action_id, payload_hash, policy_version, obligations):
    """The identity of ONE approval question (review 3, H11/P2): this action envelope, under this policy version, for
    exactly these conditions. A digest of the canonical tuple, so no action id can imitate another request's id."""
    return "apr:" + hashlib.sha256(canonical(["approval-request-v3", action_id, payload_hash, policy_version,
                                              sorted(obligations)]).encode()).hexdigest()[:32]


def create(c, reg, proposal, now_v, summary, if_yes, if_no, evidence=(), max_days=None):
    """Inside the caller's transaction. Returns the approval id of the CURRENT asking of this action's question.

    The decision is computed HERE on the current records, never taken from the caller (review 4, N6): only an
    action of a registered kind that needs the owner now (WAIT) can be put to the owner. The question is
    request_id(action, envelope, policy version, obligations); each asking of it is an issuance "<question>.<n>"
    (review 4, RA). An existing live issuance (pending, or approved, unexpired and unrevoked) is returned
    (idempotent). After an issuance EXPIRED or was CANCELLED (run ended) the question is asked again (n+1). After the
    owner REFUSED or REVOKED it, the same question is not asked again by the system: a new question needs a changed
    action, policy or condition."""
    from . import policy
    if proposal.kind not in reg.tiers:
        raise ApprovalError(f"unknown action kind {proposal.kind!r}: nothing to approve")
    decision = policy.decide(c, reg, proposal, now_v)
    if decision.outcome != "WAIT":
        raise ApprovalError(f"only an action that needs the owner now (WAIT) can be put to the owner; it is "
                            f"{decision.outcome}: {'; '.join(decision.reasons)[:300]}")
    expire_due(c, now_v)
    qid = request_id(proposal.action_id, proposal.payload_hash, decision.policy_version, decision.wait_rules)
    last = c.execute("SELECT * FROM approval_requests WHERE question_id=? ORDER BY issuance DESC LIMIT 1",
                     (qid,)).fetchone()
    if last is not None:
        live = last["revoked_at"] is None and vtime(now_v) < vtime(last["expires_at_v"])
        if live and last["state"] in ("pending", "approved"):
            return last["approval_id"]
        if last["state"] == "refused" or last["revoked_at"] is not None:
            raise ApprovalError(f"the owner {'revoked' if last['revoked_at'] else 'refused'} this exact question "
                                f"({last['approval_id']}); it is not asked again unchanged")
    issuance = (last["issuance"] + 1) if last is not None else 1
    aid = f"{qid}.{issuance}"
    days = float(max_days if max_days is not None else reg.params["approval_max_days"])
    days = min(days, float(reg.params["approval_max_days"]))         # never longer than the owner's maximum (R10)
    start = vtime(now_v)
    expires = start + dt.timedelta(days=days)
    remind = start + dt.timedelta(days=days * float(reg.params["approval_reminder_fraction"]))
    n = c.execute("INSERT INTO approval_requests(approval_id, question_id, issuance, action_id, action_hash, run_id,"
                  " workflow_id, kind, summary, evidence_json, rule_ids_json, if_yes, if_no, policy_version, created_at_v,"
                  " expires_at_v, remind_at_v, state, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'pending',?)",
                  (aid, qid, issuance, proposal.action_id, action_hash(proposal.action_id, proposal.payload_hash), proposal.run_id,
                   proposal.workflow_id, proposal.kind, summary[:2000], canonical(list(evidence)),
                   json.dumps(sorted(set(decision.rule_ids) | set(decision.wait_rules))), if_yes[:1000], if_no[:1000], decision.policy_version,
                   start.isoformat(), expires.isoformat(), remind.isoformat(), time.time())).rowcount
    _hist(c, aid, "created", {"tier": decision.outcome, "rules": decision.rule_ids, "issuance": issuance,
                              "obligations": decision.wait_rules, "expires_at_v": expires.isoformat()})
    return aid


def decide(c, data_dir, approval_id, decision, proof, reason, now_v):
    """Owner only. Returns True if this call recorded the decision."""
    if decision not in ("approved", "refused"):
        raise ApprovalError("decision must be approved or refused")
    row = c.execute("SELECT * FROM approval_requests WHERE approval_id=?", (approval_id,)).fetchone()
    if row is None:
        raise ApprovalError(f"no approval request {approval_id}")
    nonce = owner.verify(data_dir, ("approve", approval_id, row["action_hash"], decision, reason), proof)
    with tx(c):
        try:
            owner.consume(c, nonce, f"approve {approval_id}")
        except owner.OwnerAuthError as e:
            raise ApprovalError(str(e)) from None
        expire_due(c, now_v)                       # a decision after expiry does not revive the request (R10)
        try:
            n = c.execute("UPDATE approval_requests SET state=?, decided_by='owner', decided_at=?, decided_at_v=?,"
                          " decision_reason=?, decision_nonce=? WHERE approval_id=? AND state='pending'"
                          " AND revoked_at IS NULL",
                          (decision, time.time(), str(now_v), reason[:1000], nonce, approval_id)).rowcount
        except Exception as e:      # UNIQUE nonce: a replayed proof
            raise ApprovalError("this owner proof was already used") from e
        _hist(c, approval_id, decision if n else f"late_{decision}_ignored", {"reason": reason[:300]})
        _drop_reminder(c, approval_id)
    return n == 1


def revoke(c, data_dir, approval_id, proof, reason):
    row = c.execute("SELECT action_hash FROM approval_requests WHERE approval_id=?", (approval_id,)).fetchone()
    if row is None:
        raise ApprovalError(f"no approval request {approval_id}")
    nonce = owner.verify(data_dir, ("revoke", approval_id, row["action_hash"], reason), proof)
    with tx(c):
        try:
            owner.consume(c, nonce, f"revoke {approval_id}")
        except owner.OwnerAuthError as e:
            raise ApprovalError(str(e)) from None
        try:
            n = c.execute("UPDATE approval_requests SET revoked_at=?, revoke_reason=?, revoke_nonce=?,"
                          " state=CASE WHEN state='pending' THEN 'cancelled' ELSE state END WHERE approval_id=?"
                          " AND revoked_at IS NULL", (time.time(), reason[:1000], nonce, approval_id)).rowcount
        except Exception as e:
            raise ApprovalError("this owner proof was already used") from e
        _hist(c, approval_id, "revoked", {"reason": reason[:300]})
        _drop_reminder(c, approval_id)
    return n == 1


def _drop_reminder(c, approval_id):
    """A reminder about a request that is no longer pending is never sent (review N4)."""
    c.execute("UPDATE outbox SET state='cancelled', hold_reason='approval no longer pending', updated_at=? WHERE"
              " action_key=? AND state='queued'", (time.time(), f"remind:{approval_id}"))


def expire_due(c, now_v):
    """Inside a transaction. Pending requests past expiry -> expired (never approved). Reminders due -> marked; the
    caller sends ONE reminder notice per request through the outbox (key 'remind:<approval_id>')."""
    now = vtime(now_v)
    expired, remind = [], []
    for r in c.execute("SELECT approval_id, expires_at_v, remind_at_v, reminded FROM approval_requests WHERE state='pending'"
                       " AND revoked_at IS NULL").fetchall():
        if vtime(r["expires_at_v"]) <= now:
            c.execute("UPDATE approval_requests SET state='expired' WHERE approval_id=? AND state='pending'", (r["approval_id"],))
            _hist(c, r["approval_id"], "expired", {"at_v": now.isoformat()})
            _drop_reminder(c, r["approval_id"])
            expired.append(r["approval_id"])
        elif not r["reminded"] and vtime(r["remind_at_v"]) <= now:
            # The reminder is a durable queued notice in THIS transaction (review M05): marking it due and owing it
            # cannot come apart, and a re-run finds the same key.
            from .outbox import template_row
            full = c.execute("SELECT run_id, kind, expires_at_v FROM approval_requests WHERE approval_id=?",
                             (r["approval_id"],)).fetchone()
            c.execute("UPDATE approval_requests SET reminded=1 WHERE approval_id=?", (r["approval_id"],))
            template_row(c, f"remind:{r['approval_id']}", full["run_id"], None, "Reminder: approval still needed",
                         f"An approval request ({label(full['kind'])}) is still waiting and expires "
                         f"{vtime(full['expires_at_v']).isoformat()}. Details are in the approval queue.", now_v,
                         approval_id=r["approval_id"])
            _hist(c, r["approval_id"], "reminder_due", {"at_v": now.isoformat()})
            remind.append(r["approval_id"])
    return expired, remind


def notice_proposal(c, approval_id, now_v):
    """The owner's notice for a request, as an ordinary outbox action with a stable id: re-running the step that sends
    it (restart, or a parent graph re-executing a subgraph after an interrupt, N39) admits the same key once."""
    from .policy import Proposal
    r = c.execute("SELECT * FROM approval_requests WHERE approval_id=?", (approval_id,)).fetchone()
    body = (f"Approval needed ({r['kind']}): {r['summary']}\nIf yes: {r['if_yes']}\nIf no: {r['if_no']}\n"
            f"Rules: {', '.join(json.loads(r['rule_ids_json']))}. Expires {r['expires_at_v']}.")
    return Proposal(action_id=f"notice:{approval_id}", agent="lead", kind="owner_notice", run_id=r["run_id"],
                    workflow_id=r["workflow_id"], payload={"to": "owner", "subject": f"Approval needed: {r['kind']}",
                                                          "body": body}, source_refs=[approval_id], basis="owner")


def cancel_for_run(c, run_id):
    for (aid,) in c.execute("SELECT approval_id FROM approval_requests WHERE run_id=? AND state='pending'",
                            (run_id,)).fetchall():
        c.execute("UPDATE approval_requests SET state='cancelled' WHERE approval_id=? AND state='pending'", (aid,))
        _drop_reminder(c, aid)


def reminder_still_due(c, approval_id, now_v):
    """At dispatch of a reminder: the request must still be pending, unrevoked and unexpired (review N4)."""
    r = c.execute("SELECT state, revoked_at, expires_at_v FROM approval_requests WHERE approval_id=?",
                  (approval_id,)).fetchone()
    return r is not None and r["state"] == "pending" and r["revoked_at"] is None and vtime(now_v) < vtime(r["expires_at_v"])


def authorized(c, approval_id, action_id, payload_hash, now_v, decision):
    """(ok, why). True only for an approved, unrevoked request bound to THIS exact action envelope, used before its
    expiry (review M04), whose rules cover every rule that requires approval NOW (review H11)."""
    r = c.execute("SELECT * FROM approval_requests WHERE approval_id=?", (approval_id,)).fetchone()
    if r is None:
        return False, "no such approval request"
    if r["action_id"] != action_id or r["action_hash"] != action_hash(action_id, payload_hash):
        return False, "the approval was for a different action or a different text"
    if r["revoked_at"] is not None:
        return False, f"approval revoked: {r['revoke_reason']}"
    # Only the NEWEST asking of a question can authorize (review 5, RF): once the same question was asked again,
    # whatever the owner answered later (yes, no, nothing yet) replaces this earlier answer.
    later = c.execute("SELECT approval_id, state FROM approval_requests WHERE question_id=? AND issuance>? ORDER BY"
                      " issuance DESC LIMIT 1", (r["question_id"], r["issuance"])).fetchone()
    if later is not None:
        return False, f"this approval was replaced by a later asking of the same question ({later['state']})"
    if r["state"] != "approved":
        return False, f"approval is {r['state']}"
    if r["decided_by"] != "owner" or not r["decision_nonce"] or c.execute(
            "SELECT 1 FROM owner_nonces WHERE nonce=?", (r["decision_nonce"],)).fetchone() is None:
        return False, "approved state without a verified owner decision (a record cannot invent an approval)"
    if not r["decided_at_v"] or vtime(r["decided_at_v"]) > vtime(r["expires_at_v"]):
        return False, "decided after expiry"
    if vtime(now_v) >= vtime(r["expires_at_v"]):
        return False, f"approval expired at {r['expires_at_v']}; a new request is needed"
    # The owner answered ONE question (review 4, RA): this envelope, under this policy version, for exactly these
    # conditions. The current decision must ask the SAME question, computed by the same function create() uses.
    if r["policy_version"] != decision.policy_version:
        return False, "the rules changed since the owner approved; a new approval is needed"
    if r["question_id"] != request_id(action_id, payload_hash, decision.policy_version, decision.wait_rules):
        return False, (f"the conditions that need approval are now {sorted(decision.wait_rules)}, not those the owner "
                       f"approved ({json.loads(r['rule_ids_json'])}); a new approval is needed")
    return True, "approved by the owner for this exact action"
