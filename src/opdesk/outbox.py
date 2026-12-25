"""Outbox: the ONE sender for every external effect (M2 step 4; rules R12, R13, R15, R16).

One execution identity (Codex M2 review H10/H14): an action is its Proposal envelope; approval, check, queue row and
provider call all use that envelope's digest, and the adapter input is DERIVED from the verified envelope (never from
a second stored copy). The destination is policy.recipient(p): one identity for checks, contact records and sending.

admit()     ONE transaction: the gate (policy against the CURRENT registry and contact records, exact approval with
            the rules it covered, a passing independent check of this envelope under the current policy) -> a queued
            row with key 'act:<action_id>'. A refusal commits its decision and trace, queues nothing, then raises.
dispatch()  claims the oldest queued row and runs the FULL gate again in the same transaction that marks it in flight
            (review H12), then calls the adapter with the key as the provider idempotency key. The only window left is
            between that commit and the provider receiving the call (a local check cannot fence a remote call; OI-24).
reconcile() for every row whose outcome is unknown (unclear result, a claim whose worker is gone, or a hold marked
            'uncertain:'), asks the provider by key. Found -> sent (a late success always wins, review H13). Not found
            -> held 'uncertain:' and looked up again next time; never resent blindly.
Owner notices that are fixed code templates (act-and-tell 'tell:<action_id>', approval reminders 'remind:<id>') are
separate rows with their own digest, so a failed notice never repeats a primary effect.
Adapters hold the credentials; agents never see them (R16). A non-sandbox adapter needs mode.require_live_write (R15)."""
import dataclasses, hashlib, json, os, secrets, sqlite3, threading, time

from . import approvals, faults, mode, paths, policy, redact, trace
from .db import canonical, tx

CLAIM_S = 60.0


class AdmissionRefused(RuntimeError):
    def __init__(self, outcome, reasons):
        super().__init__(f"{outcome}: {'; '.join(reasons)}")
        self.outcome, self.reasons = outcome, reasons


class SandboxMail:
    """Local test 'provider' with its own database file, like a real provider: it keeps its own record by
    idempotency key, so a crash between its success and our record can be reconciled by lookup (plan M2-07)."""
    name = "sandbox-mail"

    def __init__(self, data_dir):
        self.path = paths._data_path(data_dir / "sandbox" / "mail.db")
        c = self._c()
        c.execute("CREATE TABLE IF NOT EXISTS messages(idem_key TEXT PRIMARY KEY, to_person TEXT, subject TEXT, body TEXT,"
                  " at REAL NOT NULL)")
        c.close()
        self.fail_next = 0          # test control: number of next sends that fail with an unclear (timeout-like) error

    def _c(self):
        c = sqlite3.connect(self.path, isolation_level=None, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    def send(self, idem_key, payload):
        if self.fail_next:
            self.fail_next -= 1
            raise TimeoutError("sandbox: no answer (simulated)")
        c = self._c()
        try:
            c.execute("INSERT OR IGNORE INTO messages(idem_key, to_person, subject, body, at) VALUES (?,?,?,?,?)",
                      (idem_key, payload.get("to"), payload.get("subject"), payload.get("body"), time.time()))
            return {"provider_ref": f"sandbox:{idem_key}"}
        finally:
            c.close()

    def lookup(self, idem_key):
        c = self._c()
        try:
            r = c.execute("SELECT idem_key FROM messages WHERE idem_key=?", (idem_key,)).fetchone()
            return {"provider_ref": f"sandbox:{r['idem_key']}"} if r else None
        finally:
            c.close()

    def count(self, to_person=None):
        c = self._c()
        try:
            q = "SELECT COUNT(*) FROM messages" + (" WHERE to_person=?" if to_person else "")
            return c.execute(q, (to_person,) if to_person else ()).fetchone()[0]
        finally:
            c.close()


class SandboxOwnerInbox(SandboxMail):
    """Owner notices (approval requests, reminders, act-and-tell notices) in the local market."""
    name = "sandbox-owner"

    def __init__(self, data_dir):
        self.path = paths._data_path(data_dir / "sandbox" / "owner.db")
        c = self._c()
        c.execute("CREATE TABLE IF NOT EXISTS messages(idem_key TEXT PRIMARY KEY, to_person TEXT, subject TEXT, body TEXT,"
                  " at REAL NOT NULL)")
        c.close()
        self.fail_next = 0


ADAPTER_FOR_KIND = {"send_message": "sandbox-mail", "follow_up": "sandbox-mail", "quote_price": "sandbox-mail",
                    "offer_discount": "sandbox-mail", "pilot_scope_confirm": "sandbox-owner",
                    "owner_notice": "sandbox-owner", "handoff_to_owner": "sandbox-owner"}
LIVE_STATES = ("queued", "claimed", "sent", "unknown")


def digest(payload_json):
    return hashlib.sha256(payload_json.encode()).hexdigest()


def send_payload(p):
    """The adapter input, derived from the verified envelope only."""
    dest, _ = policy.recipient(p)
    return {**(p.payload or {}), "to": dest}


def template_row(c, key, run_id, parent_key, subject, body, now_v, approval_id=None):
    """Inside a transaction: a fixed-template owner notice (R13 exception) with its own digest. A reminder carries its
    approval id so it is sent only while that request is still pending (review N4)."""
    pj = canonical({"to": "owner", "subject": subject, "body": body})
    c.execute("INSERT OR IGNORE INTO outbox(action_key, action_id, run_id, kind, adapter, payload_json, payload_hash,"
              " approval_id, state, parent_key, person_id, admitted_at_v, created_at, updated_at) VALUES"
              " (?,?,?,?,?,?,?,?,'queued',?,'owner',?,?,?)",
              (key, key, run_id, "owner_notice", "sandbox-owner", pj, digest(pj), approval_id, parent_key,
               policy.utc_iso(now_v), time.time(), time.time()))


class Outbox:
    def __init__(self, op, reg_loader, adapters=None):
        self.op = op
        self.reg_loader = reg_loader                # called at EVERY gate: the current registry, never a cached one
        self.adapters = adapters or {"sandbox-mail": SandboxMail(op.dir), "sandbox-owner": SandboxOwnerInbox(op.dir)}

    # ---- the gate: the same checks at admission and again in the transaction that starts the call --------------
    def _gate(self, c, reg, p, now_v, approval_id, stage):
        """Inside the caller's transaction. Returns the Decision or raises AdmissionRefused."""
        d = policy.decide(c, reg, p, now_v)
        try:
            policy.record(c, p, d, stage)
        except policy.ActionConflict as e:
            trace.record(c, trigger=f"proposal:{p.agent}", agent="executor", action=f"{stage}_refused",
                         run_id=p.run_id, action_id=p.action_id, reason=str(e))
            raise AdmissionRefused("HOLD", [str(e)]) from None
        if d.outcome in ("NEVER", "HOLD"):
            self._trace(c, p, f"{stage}_refused", d)
            raise AdmissionRefused(d.outcome, d.reasons)
        if d.outcome == "WAIT":
            ok, why = approvals.authorized(c, approval_id, p.action_id, p.payload_hash, now_v, d) if approval_id \
                else (False, "no approval request")
            if not ok:
                self._trace(c, p, f"{stage}_refused", d, extra=why)
                raise AdmissionRefused("WAIT", [why])
        if p.kind in policy.MESSAGE_KINDS:
            # the NEWEST check generation decides, and it must be finished with a pass (review N3)
            chk = c.execute("SELECT verdict, reasons FROM checks WHERE action_id=? AND payload_hash=? AND"
                            " policy_version=? ORDER BY generation DESC LIMIT 1",
                            (p.action_id, p.payload_hash, reg.version)).fetchone()
            if chk is None or chk["verdict"] != "pass":
                why = "no passing independent check of this exact text under the current policy" if chk is None \
                    else f"checker said {chk['verdict']}: {chk['reasons'][:200]}"
                self._trace(c, p, f"{stage}_refused", d, extra=why)
                raise AdmissionRefused("HOLD", [why])
        if ADAPTER_FOR_KIND.get(p.kind) is None:
            self._trace(c, p, f"{stage}_refused", d, extra="no adapter for this action kind")
            raise AdmissionRefused("HOLD", [f"no adapter for {p.kind}"])
        return d

    def _ensure_tell(self, c, p, key, d, now_v):
        if d.outcome == "ACT_TELL":           # created when the tier needs it, at admission OR at dispatch (review M08)
            ref = hashlib.sha256(key.encode()).hexdigest()[:12]
            template_row(c, f"tell:{p.action_id}", p.run_id, key, f"Done: {p.kind}",
                         f"An act-and-tell action ({p.kind}, ref {ref}) was carried out. Details are in the trace.",
                         now_v)

    # ---- admission ----------------------------------------------------------------------------------------------
    def admit(self, p: policy.Proposal, now_v, approval_id=None):
        """Returns the action key. Raises AdmissionRefused (nothing queued) otherwise."""
        reg = self.reg_loader()
        c = self.op.conn
        key = f"act:{p.action_id}"
        refused = None
        if policy._EXCLUDE_REF.get() is not None:      # admission never ignores any reservation (review N1)
            raise AdmissionRefused("HOLD", ["admission inside a dispatch re-check is not allowed"])
        with tx(c):
            old = c.execute("SELECT payload_hash, state, hold_reason, approval_id FROM outbox WHERE action_key=?",
                            (key,)).fetchone()
            if old is not None:
                if old["payload_hash"] != p.payload_hash:          # same id, different action (review M07)
                    refused = AdmissionRefused("HOLD", [f"action id {p.action_id!r} was already used for a different action"])
                elif old["state"] not in LIVE_STATES:
                    # never an apparently successful answer for an action that will not go out (review 3, P3)
                    refused = AdmissionRefused("HOLD", [f"action {key} is {old['state']} ({old['hold_reason']}); "
                                                        "use reauthorize with a current approval"])
                elif approval_id is not None and old["approval_id"] != approval_id:
                    refused = AdmissionRefused("HOLD", [f"action {key} was admitted with another approval; use "
                                                        "reauthorize to attach a new one"])
                else:
                    return key                                     # the same action is admitted once (stable key)
            else:
                try:
                    d = self._gate(c, reg, p, now_v, approval_id, "final")
                except AdmissionRefused as e:
                    refused = e      # ONE transaction: the refusal's decision and trace commit, nothing is queued
                else:
                    dest, _ = policy.recipient(p)
                    now, at_v = time.time(), policy.utc_iso(now_v)
                    c.execute("INSERT INTO outbox(action_key, action_id, run_id, kind, adapter, payload_json, payload_hash,"
                              " approval_id, state, person_id, admitted_at_v, policy_version, proposal_json, created_at,"
                              " updated_at) VALUES (?,?,?,?,?,?,?,?,'queued',?,?,?,?,?,?)",
                              (key, p.action_id, p.run_id, p.kind, ADAPTER_FOR_KIND[p.kind], canonical(send_payload(p)),
                               p.payload_hash, approval_id, dest, at_v, reg.version, canonical(dataclasses.asdict(p)),
                               now, now))
                    _reserve_contact(c, p, dest, at_v, d, key)
                    self._ensure_tell(c, p, key, d, now_v)
                    self._trace(c, p, "admitted", d)
        if refused is not None:
            raise refused
        return key

    def reauthorize(self, p: policy.Proposal, now_v, approval_id=None):
        """Attach a CURRENT approval (and current check) to an action that never left (review 3, P3): queued, or held
        by a gate before any provider call. One transaction: the envelope must be the stored one, the full gate runs
        on the current records ignoring only this action's own reservation, then the approval reference and policy
        version are replaced and the action is queued again with its reservation. Uncertain, claimed or sent
        actions are never reactivated."""
        reg = self.reg_loader()
        c = self.op.conn
        key = f"act:{p.action_id}"
        refused = None
        with tx(c):
            row, why = _renewable(c, p)
            if why:
                refused = AdmissionRefused("HOLD", [why])
            else:
                tok = policy._EXCLUDE_REF.set(key)
                try:
                    d = self._gate(c, reg, p, now_v, approval_id, "reauthorize")
                except AdmissionRefused as e:
                    refused = e
                finally:
                    policy._EXCLUDE_REF.reset(tok)
                if refused is None:
                    at_v = policy.utc_iso(now_v)
                    c.execute("UPDATE outbox SET state='queued', hold_reason=NULL, approval_id=?, policy_version=?,"
                              " updated_at=? WHERE action_key=?", (approval_id, reg.version, time.time(), key))
                    _reserve_contact(c, p, row["person_id"], at_v, d, key)
                    self._ensure_tell(c, p, key, d, now_v)
                    self._trace(c, p, "reauthorized", d)
        if refused is not None:
            raise refused
        return key

    def request_approval(self, p: policy.Proposal, now_v, summary, if_yes, if_no, evidence=(), max_days=None):
        """Executor-owned: ask the owner (again) about an action that is ALREADY in the outbox and never left
        (review 4, RB). Same renewable test as reauthorize; the action's own reservation is ignored, only here."""
        c = self.op.conn
        with tx(c):
            _, why = _renewable(c, p)
            if why:
                raise approvals.ApprovalError(why)
            tok = policy._EXCLUDE_REF.set(f"act:{p.action_id}")
            try:
                return approvals.create(c, self.reg_loader(), p, now_v, summary, if_yes, if_no, evidence, max_days)
            finally:
                policy._EXCLUDE_REF.reset(tok)

    def _trace(self, c, p, action, d, extra=None):
        trace.record(c, trigger=f"proposal:{p.agent}", agent="executor", action=action, run_id=p.run_id,
                     workflow_id=p.workflow_id, action_id=p.action_id, prospect_id=p.prospect_id,
                     reason="; ".join(d.reasons + ([extra] if extra else []))[:1000],
                     policy_version=d.policy_version, source_ids=p.source_refs,
                     context={"kind": p.kind, "outcome": d.outcome, "rules": d.rule_ids, "payload_hash": p.payload_hash})

    # ---- dispatch -----------------------------------------------------------------------------------------------
    def _stopped(self, c, run_id):
        if run_id is None:
            return "no session"
        r = c.execute("SELECT state FROM sessions WHERE run_id=?", (run_id,)).fetchone()
        if r is None:
            return f"unknown run {run_id!r}"
        return None if r["state"] == "open" else f"run is {r['state']}"

    def _paused(self, c):
        r = c.execute("SELECT value FROM owner_controls WHERE key='paused'").fetchone()
        return r is not None and r["value"] == "1"

    def _verify(self, c, row, now_v):
        """The full gate for a row, inside the caller's transaction. Returns (payload_to_send, None) or (None, why)."""
        if row["proposal_json"] is None:            # a fixed-template owner notice
            if digest(row["payload_json"]) != row["payload_hash"]:
                return None, "stored notice does not match its digest"
            if row["adapter"] != "sandbox-owner" or row["kind"] != "owner_notice" or row["person_id"] != "owner":
                return None, "a template notice goes only to the owner"
            if row["parent_key"]:
                parent = c.execute("SELECT state FROM outbox WHERE action_key=?", (row["parent_key"],)).fetchone()
                if parent is None or parent["state"] != "sent":
                    return None, "its action was not carried out"
            if row["action_key"].startswith("remind:") and not (
                    row["approval_id"] and approvals.reminder_still_due(c, row["approval_id"], now_v)):
                return None, "the approval is no longer pending"
            return (json.loads(row["payload_json"]), None), None
        try:
            p = policy.Proposal(**json.loads(row["proposal_json"]))
        except (TypeError, ValueError) as e:
            return None, f"stored action is unreadable: {e}"
        if p.payload_hash != row["payload_hash"]:
            return None, "stored action does not match its digest"
        # Every routing and identity column must agree with the verified envelope (review H14)
        dest, _ = policy.recipient(p)
        for col, want in (("action_key", f"act:{p.action_id}"), ("action_id", p.action_id), ("kind", p.kind),
                          ("run_id", p.run_id), ("person_id", dest), ("adapter", ADAPTER_FOR_KIND.get(p.kind))):
            if row[col] != want:
                return None, f"stored {col} {row[col]!r} does not match the verified action ({want!r})"
        tok = policy._EXCLUDE_REF.set(row["action_key"])       # executor-owned: ignore only this row's reservation
        try:
            d = self._gate(c, self.reg_loader(), p, now_v, row["approval_id"], "dispatch")
        except AdmissionRefused as e:
            return None, f"{e.outcome} at dispatch: {'; '.join(e.reasons)}"
        finally:
            policy._EXCLUDE_REF.reset(tok)
        self._ensure_tell(c, p, row["action_key"], d, now_v)
        return (send_payload(p), d), None

    def dispatch_one(self, now_v):
        """Send the oldest queued effect if it still passes the gate. Returns its key, or None when nothing to do."""
        c = self.op.conn
        tok = f"pid:{os.getpid()}:{threading.get_ident()}:{secrets.token_hex(4)}"
        now = time.time()
        with tx(c):
            if self._paused(c):
                return None                     # nothing changes until the owner resumes (R12); queue kept as it is
            # a tell-notice waits until its action has an end state; it never goes out before the action
            # A notice is decided only when its action is FINAL: sent, cancelled or failed. A held action can still
            # be looked up (uncertain) or reauthorized, so its notice waits (reviews H13, 4-RD).
            row = c.execute("SELECT * FROM outbox o WHERE state='queued' AND (parent_key IS NULL OR EXISTS (SELECT 1 FROM"
                            " outbox q WHERE q.action_key=o.parent_key AND q.state IN ('sent','cancelled','failed')))"
                            " ORDER BY created_at, action_key LIMIT 1").fetchone()
            if row is None:
                return None
            why = self._stopped(c, row["run_id"])
            if why:                             # stop between admission and dispatch: never sent (R12)
                _cancel(c, row["action_key"], why)
                return row["action_key"]
            verified, why = self._verify(c, row, now_v)
            if why:     # the world changed since admission (price, rule, opt-out, approval, check): not sent
                (_cancel if row["proposal_json"] is None else _hold)(c, row["action_key"], why)
                return row["action_key"]
            payload, d = verified
            at_v = policy.utc_iso(now_v)
            c.execute("UPDATE outbox SET state='claimed', claim_owner=?, claim_until=?, attempts=attempts+1,"
                      " dispatched_at_v=?, updated_at=? WHERE action_key=? AND state='queued'",
                      (tok, now + CLAIM_S, at_v, now, row["action_key"]))
            # The contact OCCURS now (review 3, P1): the reservation is replaced by a new row, so its order among
            # same-instant events is the order in which things happened, not the order of admission.
            # Its kind ('new_cycle' or not) comes from the decision that authorizes THIS send (review 4, RC).
            res = c.execute("SELECT run_id, person_id FROM contact_events WHERE ref=? AND direction='out'",
                            (row["action_key"],)).fetchone()
            if res is not None:
                c.execute("DELETE FROM contact_events WHERE ref=? AND direction='out'", (row["action_key"],))
                c.execute("INSERT INTO contact_events(run_id, person_id, direction, at_v, kind, ref, at) VALUES"
                          " (?,?,'out',?,?,?,?)", (res["run_id"], res["person_id"], at_v,
                                                  "new_cycle" if d is not None and d.new_cycle else row["kind"],
                                                  row["action_key"], now))
            att = c.execute("INSERT INTO outbox_attempts(action_key, attempt, started_at) VALUES (?,?,?)",
                            (row["action_key"], row["attempts"] + 1, now)).lastrowid
        self._call(row, tok, payload, att)
        return row["action_key"]

    def _call(self, row, tok, payload, att):
        c = self.op.conn
        ad = self.adapters[row["adapter"]]
        with tx(c):         # last look: a stop or pause that committed after the claim still wins before the call
            if c.execute("SELECT 1 FROM outbox WHERE action_key=? AND claim_owner=?", (row["action_key"], tok)).fetchone() \
                    is None:
                return
            why = self._stopped(c, row["run_id"]) or ("paused" if self._paused(c) else None)
            if why == "paused":
                c.execute("UPDATE outbox SET state='queued', claim_owner=NULL, claim_until=NULL, updated_at=? WHERE"
                          " action_key=?", (time.time(), row["action_key"]))
            elif why:
                _cancel(c, row["action_key"], why)
            if why:
                _close_attempt(c, row["action_key"], "not_sent", why, att)
                return
        if not row["adapter"].startswith("sandbox-"):
            try:
                mode.require_live_write(f"{row['kind']} {row['action_key']}")       # R15: live only with approval
            except mode.LiveWriteForbidden as e:
                with tx(c):
                    _hold(c, row["action_key"], str(e))
                    _close_attempt(c, row["action_key"], "not_sent", str(e), att)
                return
        try:
            faults.point("outbox:before_provider")
            res = ad.send(row["action_key"], payload)
            faults.point("outbox:after_provider_before_record")
            self._finish(row["action_key"], tok, "sent", res, None, att)
        except Exception as e:      # noqa: BLE001 - an unclear result: we do not know if it happened
            self._finish(row["action_key"], tok, "unknown", None, redact.text(f"{type(e).__name__}: {e}")[:500], att)

    def _finish(self, key, tok, state, res, err, att=None):
        """A provider-confirmed success is recorded whatever happened to the claim meanwhile (review H13); an unclear
        result only if the claim is still ours."""
        c = self.op.conn
        with tx(c):
            if state == "sent":
                n = c.execute("UPDATE outbox SET state='sent', provider_ref=?, result_json=?, hold_reason=NULL,"
                              " claim_owner=NULL, claim_until=NULL, updated_at=? WHERE action_key=? AND state!='sent'",
                              ((res or {}).get("provider_ref"), canonical(res or {}), time.time(), key)).rowcount
            else:
                n = c.execute("UPDATE outbox SET state='unknown', hold_reason=?, claim_owner=NULL, claim_until=NULL,"
                              " updated_at=? WHERE action_key=? AND claim_owner=?", (err, time.time(), key, tok)).rowcount
            _close_attempt(c, key, state if n else f"{state}_after_claim_lost", err, att)     # THIS attempt (RI03)
            row = c.execute("SELECT * FROM outbox WHERE action_key=?", (key,)).fetchone()
            trace.record(c, trigger=f"outbox:{row['kind']}", agent="executor",
                         action=f"effect_{state}" if n else f"effect_{state}_not_recorded",
                         run_id=row["run_id"], action_id=row["action_id"], reason=err or "provider accepted",
                         result=(res or {}).get("provider_ref"),
                         context={"action_key": key, "adapter": row["adapter"], "row_updated": bool(n)})

    # ---- reconciliation -------------------------------------------------------------------------------------------
    def reconcile(self):
        """Ask the provider by key about every row whose outcome is unknown. Returns how many rows changed."""
        c = self.op.conn
        n = 0
        rows = c.execute("SELECT * FROM outbox WHERE state='unknown' OR (state='claimed' AND claim_until < ?) OR"
                         " (state='held' AND hold_reason LIKE 'uncertain:%')", (time.time(),)).fetchall()
        for row in rows:
            found = self.adapters[row["adapter"]].lookup(row["action_key"])
            with tx(c):
                if found:
                    k = c.execute("UPDATE outbox SET state='sent', provider_ref=?, claim_owner=NULL, claim_until=NULL,"
                                  " hold_reason=NULL, updated_at=? WHERE action_key=? AND state IN ('unknown','claimed','held')",
                                  (found["provider_ref"], time.time(), row["action_key"])).rowcount
                    outcome = "reconciled_sent"
                elif row["state"] == "held":
                    continue                                       # still not there: stays held, looked up again later
                else:
                    k = c.execute("UPDATE outbox SET state='held', claim_owner=NULL, claim_until=NULL, hold_reason=?,"
                                  " updated_at=? WHERE action_key=? AND state=? AND (state!='claimed' OR claim_until < ?)",
                                  ("uncertain: the provider has no record yet; held for the owner, never resent blindly",
                                   time.time(), row["action_key"], row["state"], time.time())).rowcount
                    outcome = "reconciled_held"
                if not k:
                    continue                                       # another reconciler or a late finish got there first
                _close_attempt(c, row["action_key"], outcome, "authoritative lookup by idempotency key")
                trace.record(c, trigger="outbox:reconcile", agent="executor", action=outcome, run_id=row["run_id"],
                             action_id=row["action_id"], reason="authoritative lookup by idempotency key",
                             context={"action_key": row["action_key"]})
            n += 1
        return n


def _renewable(c, p):
    """(row, None) if the stored action can take new authority: the proposal IS the stored action, it is queued or
    held for a definite reason (not 'uncertain:'), and no attempt reached a provider. Otherwise (row, why)."""
    key = f"act:{p.action_id}"
    row = c.execute("SELECT * FROM outbox WHERE action_key=?", (key,)).fetchone()
    if row is None:
        return None, f"no action {key} in the outbox"
    if row["payload_hash"] != p.payload_hash:
        return row, "the proposal is not the stored action"
    if not (row["state"] == "queued" or (row["state"] == "held" and not (row["hold_reason"] or "").startswith("uncertain:"))):
        return row, f"action {key} is {row['state']}; only a queued or definitely unsent held action can be reauthorized"
    if c.execute("SELECT 1 FROM outbox_attempts WHERE action_key=? AND (ended_at IS NULL OR outcome IS NOT 'not_sent')",
                 (key,)).fetchone() is not None:
        return row, f"action {key} reached a provider; it is never reactivated"
    return row, None


def _reserve_contact(c, p, dest, at_v, d, key):
    """Inside the admission (or reauthorization) transaction: the ONE place a contact reservation is made. Two
    messages admitted before either is sent cannot both pass the cadence rules. At dispatch it is replaced by the
    real contact at the send time (reviews H08, 3-P1); removed only if the message never leaves. It marks a new
    contact cycle only when policy itself required an approved new cycle (review N2). At most one per action."""
    if p.kind not in policy.PROSPECT_KINDS:
        return
    kind = "new_cycle" if d.new_cycle else p.kind          # from THIS decision, never kept from an older one (RC)
    if c.execute("UPDATE contact_events SET kind=? WHERE ref=? AND direction='out'", (kind, key)).rowcount == 0:
        c.execute("INSERT INTO contact_events(run_id, person_id, direction, at_v, kind, ref, at) VALUES (?,?,'out',?,?,?,?)",
                  (p.run_id, dest, at_v, kind, key, time.time()))


def cancel_for_run(c, run_id):
    """Inside the stop transaction: queued intents of the run never leave."""
    keys = [r[0] for r in c.execute("SELECT action_key FROM outbox WHERE run_id=? AND state='queued'", (run_id,))]
    for k in keys:
        _cancel(c, k, "stopped")
    return len(keys)


def _close_attempt(c, key, outcome, detail, attempt_id=None):
    """Closes the given attempt; without an id (reconciliation) the open attempts of the key."""
    if attempt_id is not None:
        c.execute("UPDATE outbox_attempts SET ended_at=?, outcome=?, detail=? WHERE id=? AND action_key=? AND"
                  " ended_at IS NULL", (time.time(), outcome, (detail or "")[:300], attempt_id, key))
    else:
        c.execute("UPDATE outbox_attempts SET ended_at=?, outcome=?, detail=? WHERE action_key=? AND ended_at IS NULL",
                  (time.time(), outcome, (detail or "")[:300], key))


def _hold(c, key, why):
    """Inside a transaction. Held for the owner; it did not leave, so it is not a contact."""
    c.execute("UPDATE outbox SET state='held', claim_owner=NULL, claim_until=NULL, hold_reason=?, updated_at=?"
              " WHERE action_key=? AND state IN ('queued','claimed')", (why[:1000], time.time(), key))
    c.execute("DELETE FROM contact_events WHERE ref=? AND direction='out'", (key,))


def _cancel(c, key, why):
    """Inside a transaction. A message that never left is not a contact."""
    c.execute("UPDATE outbox SET state='cancelled', claim_owner=NULL, claim_until=NULL, hold_reason=?, updated_at=?"
              " WHERE action_key=? AND state IN ('queued','claimed')", (why, time.time(), key))
    c.execute("DELETE FROM contact_events WHERE ref=? AND direction='out'", (key,))
