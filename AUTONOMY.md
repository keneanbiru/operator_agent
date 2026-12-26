# AUTONOMY.md

Following Feng et al. 2025 (Levels of Autonomy for AI Agents), the owner is an **approver**. Tiers come from the
registry (`action_tiers`) and are enforced by src/opdesk/policy.py at proposal, at outbox admission and again just
before each world call. Two registries exist: the local one (registries/rules.yaml) and the one generated per Sim Hours
run from the world's own pages (src/opdesk/world_agents.py build_registry; decisions I-63, I-66, I-69 to I-72).

**Evidence.** `tools/autonomy_check.py <data_dir> <out.json>` checks each line against a run's records: *held*,
*violated* or *no records* (never counted as held). Local 4-week run: evidence/m6/autonomy-local-cycle.json.
World path: tests/m7/test_world_agents.py and real-model runs evidence/m7/integration-real-model/. **No graded Sim
Hours run of this build yet;** nothing here is claimed for it.

## Alone (ACT; ACT_TELL = done, then the owner is told)
| Action | Local | Sim Hours run |
|---|---|---|
| research, internal notes, drafts, notices to the owner | ACT | ACT |
| hand a conversation to the owner | ACT_TELL (37 local, each told) | ACT_TELL |
| emails and follow-ups to prospects, quoting the price in force | WAIT | ACT: the world owner's written rules are the policy (I-63); each text passes the code checks and the independent checker (R13) |
| pilot order at the price in force | WAIT | ACT_TELL only when the world's rules allow it and every person to check with clearly said yes (I-66, I-70) |
| book a call | WAIT (13 local, each approved) | ACT_TELL only if qualified by our criteria AND the owner's stated criteria (I-71), slot open in the owner's calendar |

## Waits for the owner (WAIT: an approval for that exact action, under the current rules version)
- Local: every message to a prospect, follow-ups, quotes, discounts, new templates (62 + 12, each approved: **held**).
- Both: discounts; pilot orders when the rules require approval; bookings whose criteria are not met or not stated.
- Sim Hours: whatever an unanswered owner question blocks (only those kinds, I-70); whatever a new owner rule
  governs, until the rule is enforced (I-72: only named kinds; all kinds if the scope is uncertain or no model).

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
