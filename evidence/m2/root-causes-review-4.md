# Root causes: fourth Codex review of M2 (evidence/m2/codex-review-4.txt)

Written 25 Dec BEFORE any code change for this round (user rule 25 Dec: root cause first, then fix, then test, then
review). Pre-fix code snapshot: scratchpad round3 (taken before the fourth review was sent).

Review result: fixed H06, M01 (within the accepted boundary), P1, P2; partly fixed H11, M02, N6, P3; new Q1 (HIGH)
and Q2 (MEDIUM). They come from five root causes.

## RA. Approval creation and approval checking use two different definitions of "the approval" (H11, N6, P3-B)
- Symptoms: an approval for {after_decline} is accepted when the current question has no obligations (subset test);
  a foreign Decision with equal attributes is accepted by create(); an expired approval for an unchanged question
  can never be issued again (same id, INSERT OR IGNORE returns the dead request).
- Cause: create() defines an approval by its QUESTION (request_id = digest of action, envelope, policy version,
  obligations), but authorized() still checks "current obligations are a subset of stored rule ids", and create()
  still accepts a caller Decision that carries no action identity. And one record is used both for the question and
  for one asking of it (an issuance), so a question can be asked only once.
- Fix plan:
  1. authorized() requires the request's QUESTION id to equal request_id(current action, envelope, current policy
     version, current obligations): exact equality, the same function create() uses.
  2. create() takes no Decision: the fresh decision is its only source (the stale/foreign case cannot be expressed).
  3. Split question and issuance: approval_requests gets question_id; approval_id = "<question_id>.<n>". create()
     returns the current live issuance (pending, or approved and unexpired and unrevoked). After EXPIRED or CANCELLED
     (run ended) it issues n+1. After REFUSED or REVOKED it does not re-ask on its own (the owner said no; a new
     question needs a changed action, policy or condition) and raises.

## RB. "Evaluate an existing queued action" exists only inside the outbox (P3-A)
- Symptom: a queued action that needs a new approval cannot get one: create() evaluates without ignoring the action's
  own reservation, sees it as an unresolved earlier message, and gets HOLD.
- Cause: the executor-owned exclusion (_EXCLUDE_REF) is set only in _verify/reauthorize; approval creation for an
  existing action has no executor-owned entry point, and the "renewable row" test lives inline in reauthorize().
- Fix plan: one predicate _renewable(c, row) (stored envelope matches, state queued or definitely-unsent held, no
  provider-reached attempt); Outbox.request_approval(p, now_v, ...) uses it, sets the exclusion and creates the
  request in one transaction; reauthorize() uses the same predicate. admit() refuses any approval id that differs
  from the stored one (also when the stored one is NULL) and points to reauthorize.

## RC. A policy-derived classification is stored on the reservation and copied to the occurrence (Q1)
- Symptom: a 'new_cycle' marker set under V1 survives reauthorization under V2 and resets the unanswered count.
- Cause: the cycle marker is a property of the decision that authorizes THE SEND, but it is written at admission and
  copied at dispatch; no later decision owns it.
- Fix plan: _verify returns the dispatch decision; the occurrence row's kind is derived from THAT decision
  ("new_cycle" only if the dispatch decision says new_cycle); reauthorize refreshes the reservation's kind from its
  own decision (_reserve_contact updates as well as inserts).

## RD. "held" is treated as terminal for dependent notices, but a held action can now be recovered (Q2)
- Symptom: tell:A is cancelled while A is held; A is reauthorized and sent; the owner never hears about it.
- Cause: the notice scheduler decides a notice when its parent is held (not 'uncertain:'), assuming held = final.
  reauthorize() made held a recoverable state, and template rows are insert-once.
- Fix plan: a notice is decided only on a FINAL parent state: sent -> send, cancelled/failed -> cancel. While the
  parent is held (any reason) the notice waits. Then no notice is ever cancelled under a recoverable parent.

## RE. Settings are validated element by element, not as a whole structure (M02)
- Symptom: weekdays {0: False} (a mapping) passes because iterating it yields its keys.
- Cause: validation checks scalars inside call_hours but not the container types and the exact key set.
- Fix plan: call_hours must be a dict with exactly {weekdays, start, end, utc_offset_hours}; weekdays a non-empty
  list of distinct ints 0..6 (no bool); start/end "HH:MM" strings; offset a non-bool number. Anything else ->
  malformed -> WAIT.
