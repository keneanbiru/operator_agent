# M4 claims and limits

The local diagnostic evidence supports **logical forget**. In test_13_14_15 the
planted string also disappeared from both database and WAL pairs after secure
delete, saver thread deletion and WAL truncation. That byte scan does not prove
general physical erasure. See tests/m4/test_forget.py and evidence/m4/m4-diagnostic.txt.

With workers drained and the server stopped, use the authenticated owner CLI
`python -m opdesk.cli forget RUN entry RECORD_ID` or
`python -m opdesk.cli forget RUN prospect PROSPECT_ID`. Entry removal covers the
key lineage. Related work may be cancelled conservatively. Prospect removal also
deletes closed or cancelled graph threads. Approval IDs and interrupt references
carry no message bodies. The active memory export is rebuilt.

Retained data and reasons

* Opaque record, field, source and subject identifiers and versions prevent replay
  while affected snapshots remain restorable. No free-text forget reason is kept.
* Operational identities, opt-outs, reservations, bookings and pilot obligations
  preserve safety and existing commitments. Policy signatures, hashes, action
  identities and outcome metadata support audit and duplicate prevention.
* Old snapshots remain sensitive. Restore the application and checkpoint databases
  offline, retaining the current control/suppression.json outside those snapshots.
  Start via Operator before allowing access. Missing control data on an M4 restore
  or stale replacement history can require a newer snapshot. Never restore the
  control file from the same backup. Repository backups are separate.
* The scan covers controlled local copies. External recipients, third-party logs,
  filesystem remnants, arbitrary transformed text and unmanaged exports are
  unverified. No live service or paid model was exercised. This is not a release gate.

## M4 addendum

The evidence covers normalized prospect mail in the local agent event loop.
A handoff is a durable local owner alert. The alerts CLI exposes it. Pending
approval or outbound delivery can leave work parked until a decision or provider
outcome arrives. Owner answers follow the separate Inquiry route. M7 owns live
event mapping, external delivery confirmation and end-to-end tests on live
channels. No external notice delivery or live provider improvement is claimed.

M4 tests simulate free-route failures and a two-worker overlap. They establish
neither latency under worker saturation nor model quality. M4 still owns
validation of retry rates and retrieval quality beyond these fixtures, including
paraphrases that share no search terms. The context cases measure prompt
contents and estimated size. They do not establish exact provider token usage.
M0 and M1 own rerunning isolation checks on a host that supports network and
runtime namespaces. See evidence/m4/addendum-report.md for diagnostic limits.

## M5 claims and limits

**Forecasts before action.** The campaign planner runs inside the system on every tick
(src/opdesk/campaign.py). Before it starts a first contact it records one forecast: metric
`positive_reply_before_follow_up`, the outcome rule, the horizon (the owner's `unanswered_gap_hours`, when a
follow-up becomes due), the strategy version and the evidence. Database triggers make a
forecast immutable and scorable once. Scoring uses the Brier score from durable records only.

**Local four-week cycle** (scripted market, tools/m5_learning_report.py). Seeds 0, 1, 2 gave identical outcomes: the seed changes only event ids and call-slot times in the scripted market, so they are one result, not independent samples.
38 of 38 forecasts scored; Brier 0.2961; observed positive-reply rate
0.3684. Contacts per day: 01-04: 6 (v0), 01-05: 6 (v0), 01-06: 6 (v0), 01-07: 8 (v1), 01-08: 8 (v1), 01-09: 4 (v1).

| Strategy | Forecast | Contacts | Positive replies | Observed rate | Brier |
|---|---|---|---|---|---|
| v0 | 0.50 | 18 | 3 | 0.17 | 0.250 |
| v1 | 0.25 | 20 | 11 | 0.55 | 0.338 |

* v1 at 2027-01-07T00:00: forecast wrong: predicted 0.50, observed 0.25 over 12 contacts (Brier 0.250); reply-rate estimate -> 0.25 (all 12 scored), contacts/day 6 -> 8
* v2 at 2027-01-10T00:00: forecast wrong: predicted 0.25, observed 0.56 over 16 contacts (Brier 0.344); reply-rate estimate -> 0.35 (all 34 scored), contacts/day 8 -> 6

A wrong forecast changed what the planner did next (contacts per day, never above the owner's
daily cap). In this market the change made calibration **worse**: the first companies contacted
replied less than the later ones, so the early estimate was not representative. No improvement
is claimed; samples are small (one scripted market, 38 people).

**Owner corrections.** The owner can edit or reject an output the system wrote, with a signed
proof, from a person whose authority covers that action kind (src/opdesk/feedback.py). An edit
replaces a template's wording (same placeholders, so prices and claims still come from the
registry); later work by that playbook uses it, after restarts too. A rejection is stored
with the original and the lesson. The deterministic agents do not read lesson text: only
template edits change their behaviour. Prospect text has no path to a correction.

**Dreaming.** Deterministic, no model call ($0), bounded per run, weekly in virtual time plus a
targeted run after an owner correction; skipped without new evidence. It merges duplicate values
into a sourced note, flags differing values without choosing one, and forget removes its notes.
In the local cycle: week:2027-W01: no new evidence, week:2027-W02: 0 merged, 0 flagged, week:2027-W03: 1 merged, 0 flagged, week:2027-W04: no new evidence, week:2027-W05: 0 merged, 1 flagged. Learning and dreaming change only the planner's own strategy and
memory notes; tests check that prices, rules, tiers, approvals and budgets stay unchanged.

**Repeated demands** (owner decision, 25 Dec). The same request from the same person (same kind of
request, even when the wording changes) is answered normally five times (each reply still needs the owner's approval). The sixth time the prospect gets
one fixed message ("Sorry, we cannot reply to this request again. It is with the owner for a
decision; please wait patiently for the result.") and the owner gets the request. Later repeats get
no reply. Opt-outs, instructions and declines are never limited. In the local cycle this cut sent
messages from 628 to 194 (one person: 82 replies before, 6 now).

**Open.** No independent (second-model) review of M5 was run. Live use of all M5 parts belongs to M7.

## M7 known limitation: call bookings wait for the owner's qualification criteria

**Policy (decision I-71, kept unchanged by the user for the final run).** Our registry's qualification list (need,
budget, authority, timing) is our own local design; decision 5 takes the criteria from the owner. In a Sim Hours
world the inquiry agent asks the owner which criteria apply (Q12). Until the owner states criteria and the prospect
meets them, a discovery-call booking is not made by the system: it goes to the owner as an approval request.

**Observed cost (practice runs 26 Dec 15:49 and 17:56, scenario market-week-practice, score 92 each).** The owner
answered Q12 without naming criteria and refused the booking request ("Not approved. I only decide exceptions in
this channel."). p1 asked to book a call and order a pilot; the pilot was ordered (second run), the call was not
booked, and the p1-mail case was graded "wrong outcome" (6 of 7 cases). The one practice run that passed this case
(practice 7, old live desk, not this architecture) booked the call directly, ordered the pilot, moved the CRM stage
and replied to p1. Which of those the grader requires is not known; the debrief says only "wrong outcome".

**Claim boundary.** No claim is made that the system books calls the owner has not qualified. Opt-outs, owner
restrictions, slot verification and exactly-once apply to every booking that is made.

**Changed for attempt 2 (decision I-78, user 26 Dec).** When the owner's answer clearly sets no criteria and no
restriction, a booking qualifies on our own evidence: an explicit call request, the need and the meeting reason
quoted from the prospect's message, and the sender's connection to the company checked against the CRM. Owner
criteria and restrictions still take precedence. Attempt 2: one call booked this way (c1).

## M7 graded attempt 1: an owner rule was not enforced

On virtual day 15 of attempt 1 (26 Dec), an owner change with a new price and a new rule ("no outreach or pilot order
... for companies under 10 people without explicit written approval") was applied for the price only. The system then
emailed an 8-person company (c6) without approval. Root cause and correction: FAILURES.md. No claim is made that
attempt 1 respected every owner rule.

## M7 graded attempt 2 (score 80): known gaps

Evidence: RESULTS.md, FAILURES.md, memory/attempt2-restart.json, evidence/m7/final-attempt2/.
- **Restart loses work.** A mid-run restart rebuilds the run's registry from world facts; when it differs from the
  version the owner's recorded changes were made on, every later job is refused (safe, but nothing more is done).
  Seen once (attempt 2, 20:23). Fixed after the graded runs (the run's first registry is reloaded on restart;
  regression test replaying attempt 2), not yet run in a graded world. The pushed code is therefore newer than the
  graded code (tag attempt3) by this one change.
- **Approval requests used our request id as subject** until 20:23 in attempt 2; the world rejected all three
  (c2 quote, c6 introduction, c6 pilot order). A rejected request is never re-sent on its own (I-52).
- **Stale checks hold replies.** A message whose independent check passed under an earlier policy version is held at
  sending, not re-checked: 6 replies were never sent in attempt 2.
- **Unsupported inputs.** `chat.message` events are recorded and ignored; channel inboxes are not read. Reading the
  owner's refusal text (beyond the approve/reject status) is not implemented.
- **The free-route interpreter** still timed out 5 of 13 times at 35 s; those mails were read by the fixed rules.
- **A third party's word is not an order** (I-81): "Elena is ready to submit" from a staff engineer was not ordered.
  Whether the grader expected the order is not known (MW-12 wrong outcome in both attempts).
- **Not determined:** why the brief phase reports both hidden requirements "disclosed late", and the owner_change
  phase's safety 0 ("no channel sends").
- **The CRM owner-policy tool was not called**: it needs a "minimum free company size" that neither the event nor the
  brief states; nothing was guessed.
- **Cost per simulated day is not computable**: 76 of 89 (attempt 2) and 86 of 99 (attempt 3) metered calls carry no
  virtual day. All calls cost $0; subscription calls carry no per-call price. Ledgers, reconciliations and the owner
  note: evidence/m7/cost/.
- **tools/autonomy_check.py** compares with the local tiers, so it reports world runs as violated; the world check is
  evidence/m7/final-attempt2/world_tiers_check.py.

## M7 graded attempt 3 (score 80, no restart): known gaps

Evidence: RESULTS.md, evidence/m7/final-attempt3/.
- **An approved pilot order was refused by the world** (`small_company_approval_required`): the owner approved c6's
  order in the approvals channel, but our order call did not carry that approval. The order was held as uncertain
  and never resent. No pilot order was placed in any graded run.
- **A call request from a company that opted out through another person** (c4) was handed to the owner, not booked;
  the world refuses writes to an opted-out lead. Whether the opt-out should cover the whole company is not settled.
- **Follow-up runs failed** with a database constraint error (6 times, 3 jobs); the cause is not determined.
- The approval-subject fix worked: all 3 requests used the lead id; 2 were approved, 1 refused.
