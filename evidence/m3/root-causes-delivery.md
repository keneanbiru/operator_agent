# Root causes before the M3 delivery fix (written BEFORE any code change, 25 Dec ~09:30 UTC)

Rule (user, 25 Dec): root cause written first, then fix, then tests proven on the pre-fix code, then review.

## D1 (OI-25): pilot capacity is checked against rows nothing ever writes
Symptom: two pilot orders for a product with `capacity.pilots_at_once: 1` would both be admitted.
Evidence: policy.check_pilot (src/opdesk/policy.py ~l.412-421) counts `pilots` rows with state ordered/active;
`grep -n "INSERT INTO pilots" src` finds nothing. The count is therefore always 0.
Root cause: the capacity rule reads a record that has no writer. Admission of a pilot_order does not reserve
capacity, so the check and the reservation are not one atomic step (the same class of defect as M2 review H08 for
contacts, fixed there with a reservation written in the admission transaction).
Fix design: reserve in the SAME transaction as admission (and re-reservation in reauthorize): a pilots row with
state 'reserved' and the action key; the dispatch re-check ignores only its own reservation (executor-owned
_EXCLUDE_REF, as for contacts); provider success -> 'ordered'; cancel or definite hold -> 'released'; an
unclear result keeps the reservation (it may have been ordered). One more condition from the brief ("no pilot is
ordered twice"): a second pilot for the same prospect and product while one is reserved/ordered/active is held.

## D2: pilot_order and book_call have no adapter, so they can never run
Evidence: outbox.ADAPTER_FOR_KIND has no entry for pilot_order or book_call; Outbox._gate holds "no adapter".
Root cause: M2 built the gate for messages only; the delivery channel named in the product's registry entry was
never wired. A per-kind table cannot express "the channel the PRODUCT names" (brief: "places the order through the
delivery channel named in the product's registry entry").
Fix design: adapter for pilot_order = the product entry's `delivery.adapter` (factory_local -> sandbox-factory,
owner_task_local -> sandbox-owner-task, factory_world -> factory-world); book_call -> sandbox-calendar. Local adapter
names start with 'sandbox-' so the existing R15 guard (mode.require_live_write for any other adapter) keeps local and
live apart; a live adapter absent from the local adapter set holds the action (never falls back to local).

## D3: a provider's definite refusal would be recorded as 'sent' (found while designing D2, before code)
Evidence: Outbox._call treats every return of adapter.send as success (`self._finish(key, tok, "sent", res, ...)`);
the outbox state 'failed' exists in the table CHECK but no code path sets it. The Factory v1 front door answers a
refused order with `{"accepted": false, "message": ...}` (Week 2 harness/pipeline.py, submit), not an exception.
Root cause: M2's only adapters (sandbox mail) never refuse, so the result of a call was never read; "the call
returned" was taken to mean "the effect happened".
Fix design: an answer with `accepted: false` is a DEFINITE refusal: state 'failed' with the provider's message,
attempt closed 'failed', pilot reservation released, traced. Anything else unclear stays 'unknown' (reconcile).
