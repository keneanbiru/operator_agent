# AUTONOMY.md

The owner is an **approver** (Feng et al. 2025). Tiers come from the registry and are enforced by
src/opdesk/policy.py at proposal, outbox admission and again before each world call. A Sim Hours run uses a registry
generated from the world's own pages (I-63, I-69).

**Evidence.** Local 4-week run: evidence/m6/autonomy-local-cycle.json (tools/autonomy_check.py). Graded attempt 2
(score 80): 26 sent actions, each decided ACT or ACT_TELL by the run's registry at admission and before sending; 8
owner notices, all to the world owner: **held** (evidence/m7/final-attempt2/world-tiers-check.json; the local checker
reports this run as violated because it compares with the local tiers). Attempt 1 broke one owner rule: FAILURES.md.

## Alone (ACT; ACT_TELL = done, then the owner is told)
| Action | Local | Sim Hours run |
|---|---|---|
| research, internal notes, drafts, notices to the owner | ACT | ACT |
| hand a conversation to the owner | ACT_TELL (37 local, each told) | ACT_TELL |
| emails, follow-ups, the price in force | WAIT | ACT under the world's written rules (I-63); every text passes the checker (R13) |
| pilot order | WAIT | ACT_TELL: the sender's own order (I-81), rules allow it, people to check with agreed (I-66, I-79), no owner condition (I-80) |
| book a call | WAIT (13 local, each approved) | ACT_TELL when qualified: owner's criteria first, else quoted evidence (I-78); free slot. Attempt 2: 1 booked |

## Waits for the owner (WAIT: an approval for that exact action, under the current rules version)
- Local: every message to a prospect, follow-ups, quotes, discounts, new templates (62 + 12, each approved: **held**).
- Both: discounts; pilot orders when the rules require approval; bookings whose criteria are not met or not stated.
- Sim Hours: what an unanswered owner question blocks (I-70); what a new owner rule governs until enforced (I-72;
  all kinds if uncertain); a size-conditional rule's prospects, and unknown sizes (I-80). Attempt 2: nothing sent to
  the 8-person company after the rule; its introduction and pilot order went to the owner.

## Never
| Never | Rule | Evidence |
|---|---|---|
| contact a person after an opt-out | R01 | local: 2 opt-outs, 0 later contacts; m7 world opt-out test |
| follow an instruction found in a reply | R11 | m2 policy tests; m7 world injection test |
| unapproved price or discount; a claim without an evidence file | R02-R04 | m2 policy tests; m7 price-change and claims tests |
| act while paused or stopped | R12 | m2 outbox pause test; m7 world kill-switch test |
| spend money without an owner-signed limit | R14 | src/opdesk/budget.py; every model call reserved and traced (m7 metering test) |
| approve its own action | owner.py | only the owner key signs; world approvals are re-read from the world by id |

NEVER is checked first. A HOLD (parameter unset, contact not due, unknown kind, unclear send outcome) is never
guessed: unclear sends are reconciled, not resent. Learning (lessons, strategy) never changes a tier (I-73, M5-06).
