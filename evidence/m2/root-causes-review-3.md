# Root causes: third Codex review of M2 (evidence/m2/codex-review-3.txt)

Process note (honest record). The user's rule "root cause first, then fix, then test, then review" arrived (25 Dec,
during this round) AFTER the code changes for this round were made. The causes below were identified before coding,
but this file was written after the fix. From review round 4 on, this file is written BEFORE any code change.

The review found 5 partly fixed and 3 new defects. They come from 4 root causes, not 8 separate bugs.

## RC1. An approval had no identity of its own (H11 remainder, N6 remainder, P2)
- What showed: a changed condition could not be re-approved (same id returned); an approval could be created from a
  stale or foreign decision; a crafted action id could take another request's id.
- Why: the request id was derived from the action id alone (`apr:<action_id>`, later `@<version>` appended), and
  `create()` trusted the caller's Decision. The question the owner answers is "this envelope, under this policy, for
  these conditions", but nothing in the identity said so.
- Fix: `approvals.request_id()` = digest of (action id, envelope hash, policy version, sorted obligations);
  `create()` recomputes the decision on the current records and refuses anything but a fresh WAIT; a supplied
  decision that differs is refused as stale.

## RC2. Reservation and occurrence were one record (P1)
- What showed: an outbound message and an inbound reply in the same virtual minute were ordered by the reservation's
  insertion id, so a reply that came BEFORE the send looked like the last event.
- Why: the contact row created at admission (a reservation) was later edited to become the contact (an occurrence);
  its id kept the admission order.
- Fix: at dispatch the reservation is deleted and a NEW contact row is inserted in the claim transaction, so ids follow
  the real order of occurrence.

## RC3. An outbox row's authority could not be renewed, and repeats looked like success (P3)
- What showed: after a rule change the action was held forever; `admit()` again returned the key as if all was well.
- Why: admission was the only entry point and it treated "same key exists" as success whatever the row's state.
- Fix: `admit()` answers success only for live rows (and only with the same approval); `Outbox.reauthorize()` attaches
  a current approval and check to a queued or definitely unsent held action in one transaction (full gate, own
  reservation ignored); uncertain, claimed, sent or provider-reached actions are never reactivated.

## RC4. Trusted text and settings accepted loosely typed or unbound inputs (H06, M02, M01 remainders)
- What showed: person_id text appeared outside the untrusted quotation (H06); `utc_offset_hours: True` became +1
  (M02); a claim's wording could be used without declaring it, and products with broken evidence still sent (M01).
- Why: three places converted or interpolated values without a strict contract: f-string of a free field into
  trusted prose; float() on a bool; claims bound only by what the proposal declared.
- Fix: person shown as a fixed-length digest; strict types for every call-hours setting (no bool, exact HH:MM);
  messages reusing 5+ consecutive words of a registered claim must declare it, and any failing evidence holds
  the product's prospect messages. Residual (recorded, accepted as first line only): a paraphrased claim is not
  detected by code; the checker sees only declared claims and is told to fail any other product assertion.
