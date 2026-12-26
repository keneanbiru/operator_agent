# Cost note for the owner (graded runs 2 and 3, 26 Dec 2026)

Files: ledger-attempt2.csv, ledger-attempt3.csv (one row per model call, reserved before it ran),
reconcile-attempt2.json, reconcile-attempt3.json (totals by virtual day, agent, prospect and route; each equals the
ledger total). Produced by export_ledger.py from each run's database, read-only.

| | Attempt 2 | Attempt 3 |
|---|---|---|
| Model calls | 89 | 99 |
| Money spent | $0.00 | $0.00 |
| By route | 76 subscription (Codex CLI), 13 free (NVIDIA) | 86 subscription, 13 free |
| By agent | checker 37, lead 19, outreach 16, conversation 17 | checker 43, lead 19, outreach 20, conversation 17 |
| Calls with a prospect | 61 (c1 9, c2 12, c3 13, c4 3, c5 15, c6 9); 28 run-level | 69 (c1 15, c2 11, c3 13, c4 5, c5 17, c6 8); 30 run-level |
| Calls with a virtual day | 13 of 89 | 13 of 99 |

**What this means for you.** The sales week cost nothing beyond the existing Codex subscription; no paid model was
used, and a paid call would have been refused without your signed limit. The subscription calls carry no per-call
price (actual_usd empty), so their true marginal cost is not measured.

**Gaps, stated plainly.** 76 of 89 (attempt 2) and 86 of 99 (attempt 3) calls carry no virtual day, so cost per
simulated day cannot be reported; only the 13 attributed calls per run can be placed on a day. Run-level calls
(owner and rule readers, setup) have no prospect by design.

**Decision for you.** Nothing to approve today: spend is $0. Before any paid model is allowed, (1) every call must
record its virtual day, so you can see cost per day, and (2) set a written spending limit per day; until then the
system keeps refusing paid calls.
