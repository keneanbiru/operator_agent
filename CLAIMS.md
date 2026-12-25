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
