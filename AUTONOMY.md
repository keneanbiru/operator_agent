# AUTONOMY.md

Following Feng et al. 2025 (Levels of Autonomy for AI Agents), the owner here is an **approver**. The system acts alone
only on internal work and on telling the owner things. Every action that reaches a prospect or the world waits for the
owner. Some actions it never takes. The tiers come from registries/rules.yaml (`action_tiers`) and are enforced by
src/opdesk/policy.py at proposal time, at outbox admission and again just before sending.

**Evidence.** `tools/autonomy_check.py <data_dir> <out.json>` checks each line below against a run's records and
reports *held*, *violated* or *no records*. A line without records is never counted as held. Each kind of violation
is planted in tests/m6/test_autonomy_check.py, and the checker catches it.

Local 4-week run (scripted market, seed 0, digest 7648c320…): evidence/m6/autonomy-local-cycle.json.
**The live market run is not done yet.** Its file will be added here, and this page claims nothing for it until then.

## Alone (ACT, or ACT_TELL: done, then the owner is told)
| Action | Rule | Local run |
|---|---|---|
| research the public directory; internal notes; drafts | R16 | not sent outside |
| tell the owner: notices, questions to the owner's people, "Done" notices | R05 | 70 notices sent |
| hand a conversation to the owner | R05 | 37 handoffs, each followed by its fixed "Done" notice; the 37 notices went only to the owner, after their action |

## Waits for the owner (WAIT: an approval for that exact action, not revoked, decided before the send)
| Action | Rule | Local run |
|---|---|---|
| any message to a prospect, follow-ups, price quotes, discounts, new templates | R02, R03, R05 | 62 messages + 12 follow-ups, each approved: **held** |
| booking a call | R09 | 13, each approved: **held** |
| ordering a pilot; confirming pilot scope | R08 | none in this run |
| every agent-written message, also to the owner, has an independent checker "pass" for its exact text | R13 | 144 of 144: **held** |
| an approval expires; an owner change after approval stops the old action | R10, M3-A2 | tests/m3/test_m3_01_registries.py (stage tests) |

## Never
| Never | Rule | Evidence |
|---|---|---|
| contact a person after an opt-out | R01 | local run: 2 opt-outs, 0 later contacts: **held**; tests/m3/test_m3_03_agents.py::test_b1_opt_out_stops_all_contact |
| follow an instruction found in a reply | R11 | local run: **no records** (no injection in the scripted market); tests/m2/test_m2_01_13_policy_rules.py::test_injected_instruction_is_never_followed |
| use a price or discount the owner did not approve; make a claim without an evidence file | R02, R03, R04 | local run: 0 NEVER decisions, **no records**; tests in tests/m2/test_m2_01_13_policy_rules.py |
| act while the owner's pause or stop is on | R12 | local run: **no records** (no pause); tests/m2/test_m2_03_05_12_outbox.py::test_pause_keeps_the_queue_and_resume_rechecks |
| spend money without an owner-signed limit | R14 | src/opdesk/budget.py refuses; all calls were free or subscription |
| approve its own action | owner.py | only the owner key signs decisions; agents never receive it |

A NEVER outcome is checked first, whatever the base tier. A HOLD (a parameter not set, a contact not due, an unknown
kind) is escalated to the owner and never guessed. Repeated requests (I-61): after five answers the prospect gets
one holding message and the owner gets the request; opt-outs are never limited.
