# Root cause: fifth Codex review of M2 (evidence/m2/codex-review-5.txt)

Written 25 Dec ~08:00 UTC BEFORE any code change (user rule: root cause first, then fix, then test, then review).
Pre-fix snapshot: scratchpad round4. User decision 25 Dec: fix S1, pin migration 004, close M2 without another full
review round.

Result of review 5: all seven fourth-review items FIXED (H11, M02, N6, P3-A, P3-B, Q1, Q2); root causes RA-RE judged
real and removed. One new defect S1 (HIGH); one migration note (not a defect number).

## RF. Authorization reads one issuance in isolation; issuance order is known only to create() (S1)
- Symptom: Q.1 approved, later expired; Q.2 of the SAME question asked and REFUSED by the owner; a worker with an
  older virtual time passes Q.1 to reauthorize/dispatch and every check on Q.1 alone passes, so the action runs
  after the owner said no.
- Why: RA split one question into issuances (Q.1, Q.2, ...). create() reads the LATEST issuance; authorized() reads
  only the issuance it is given. The rule "a later asking replaces an earlier one" exists in one function and not in
  the other, so an older answer stays usable whatever the owner said later. A virtual time earlier than one already
  seen makes it reachable, because expiry of an approved issuance is judged from the time passed in.
- Fix plan: authorized() refuses an issuance when the same question has any LATER issuance (pending, approved,
  refused, revoked, expired or cancelled): only the newest asking can authorize. Records stay as history.
- Not in scope (recorded, OI-26): a global monotonic virtual clock at every entry point. The fix above removes this
  defect without it; whether time can move backwards across the contract is checked in M3 with the event loop.

## Migration note (review 5 §4)
Migration 004 was edited in place during M2. Verified 25 Dec: no persistent database applied it (only test databases
created fresh per test). It is pinned now by sha256 in tests/m1/test_m1_15 (test_n1); every later change goes into a
new numbered migration, as for 001-003.
