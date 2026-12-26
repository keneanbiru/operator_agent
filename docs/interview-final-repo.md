# Interview sheet: final repository (plan M6-08; brief l.188, 197)

Every line points to a file or commit in this repository. Nothing here is a Sim Hours result: the graded run of this
build has not happened yet (its sheet is written from its records afterwards).

## Main decisions: need, trade-off, evidence
| Decision | Business need | Trade-off | Evidence |
|---|---|---|---|
| Agents propose; one policy gate, an independent checker and one outbox act | no message, price or claim the owner did not allow | every action pays a check (latency: p3 reply 41.8 s of 60 s) | src/opdesk/policy.py, outbox.py; evidence/m7/integration-real-model/run8.json |
| Six agents with their own permissions and context | each task sees only what it needs | more moving parts; measured: same result as one agent, context -5%, scopes 3.53 of 8 | evidence/m6/compare/README.md |
| Owner's unknown rules are asked by the inquiry agent; only dependent actions wait | find hidden rules without stopping all work | bookings wait while criteria are unstated | docs/decisions.md I-70, I-71; tests/m7 `qualification_question` |
| Rule changes: hold only what the rule clearly governs; contradictions hold everything | follow the owner's change from the moment it is made, keep selling what it does not touch | depends on the model reading the rule; missing/contradictory reading = broad hold | I-72; src/opdesk/world_agents.py hold_for_rule; tests `contradictory_or_missing` |
| Exactly-once: outbox key = world idempotency key; unclear sends reconciled, never resent | no duplicate email or order | an unclear send stays held until confirmed | tests/m7 restart and same-key tests; ARCHITECTURE.md |
| Learning adds caution only (lessons, scored forecasts); never changes price, tier or permission | improve without the owner losing control | slower learning (strategy after 10 scored forecasts) | I-73; tests `becomes_a_lesson`, `forecasts_are_scored` |

## Decisions the evidence proved wrong, and what changed
| Wrong | Evidence | Change |
|---|---|---|
| A rejected approval was read as approved (text search for "approved") | audit A2, docs/compliance-audit.md | decision read from named fields; commit cc29020 |
| Our 4 qualification criteria were labelled as decision 5; decision 5 takes them from the owner | plan V3 l.128, 179, 229 | I-71: world bookings wait for the owner's stated criteria; a336bfb |
| Every owner answer treated as a new rule: "Follow the written rules." stopped all sending | real-model run 6 | clear "adds nothing" releases; contradictions stay held; 57e1c82 |
| Questions sent to registry ids the world does not know; a vague owner asked without end | probe, a336bfb commit message | persona ids mapped back; one clarification per person |
| A checker that could not answer taught a "lesson" | test `teaches_no_lesson` | only a real fail teaches; b626ba3 |
| An unanswered owner question became an owner approval request (the owner refused: p1's pilot never ordered) | practice run 26 Dec 15:49 | kept for the answers, re-checked when they arrive (I-74); practice 17:56: pilot ordered; 6a7d1d1 |
| The owner's practice instructions (no rule) held all work | practice run 26 Dec 15:49 | model reads the full answer with the written rules (I-77); real-model probe: informational |
| Older approval decisions were deferred, never applied | practice run 26 Dec 15:49 | applied by exact approval id; clock never moves back (I-76) |

## Business trade-off kept for the final run: bookings wait for the owner's criteria
- **Need:** decision 5 says a prospect is qualified only against the owner's criteria. Booking calls on our own
  four criteria would put words in the owner's mouth.
- **Choice (user, 26 Dec ~18:15 EAT):** keep I-71 unchanged. When the owner names no criteria, a booking goes to the
  owner as an approval request; the system does not book it alone.
- **Cost, measured:** both practice runs today scored 92 and lost the same case (p1 asked to book a call and order a
  pilot). The world owner refused booking approvals ("I only decide exceptions in this channel"), so p1's call was
  never booked. The one practice run that passed this case (old live desk) booked the call directly.
- **Why accepted:** a missed booking is recoverable (the owner can book it); a call booked against criteria the owner
  never set is a commitment made without authority. The limitation is disclosed in CLAIMS.md.
- **What would change it:** the owner stating criteria, or an owner decision that an explicit request from the
  prospect is enough to book a free calendar slot.

## What I would do next for the owner
- Measure model-quality effects of the agent split (the comparison used scripted answers: evidence/m6/compare/).
- Cut reply latency (p3 41.8 s): reader, writer and checker run in series (run8.json timing_s).
- Ask the owner for qualification criteria at setup (done: Q12, now queued first), and offer the owner a rule
  for explicit booking requests, so bookings stop waiting (I-71).
