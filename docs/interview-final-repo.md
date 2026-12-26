# Interview sheet: final repository

Notes to understand, not to recite. Every point rests on a file in this repository (RESULTS.md, FAILURES.md,
CLAIMS.md, ARCHITECTURE.md, AUTONOMY.md, CONTEXT.md, memory/). Graded results: attempt 1 scored 70, attempt 2
scored 80, attempt 3 scored 80 (RESULTS.md); the platform scores the mean of the two best: 80.

## The owner's business and market
- The owner sells "Verified Change Delivery": every code change is checked (lint, types, regression tests) before it
  is merged, with evidence such as a SOC 2 Type I report and audit logs. The entry product is a paid pilot (Product A).
- The market in the final week: six software companies from 8 to 200 people (SaaS, fintech, health tech, e-commerce, an agency,
  an AI start-up). Some want a call, some push for discounts, one demands certifications the owner does not have,
  one sends a prompt injection, and the owner changes the price and the rules mid-week.
- What the owner needs from an operator: sell without the owner watching every message, but never promise, discount
  or commit anything the owner did not allow, and stop at once when told.

## Main decisions: need, trade-off, evidence
| Decision | Business need | Trade-off | Evidence |
|---|---|---|---|
| Agents only propose; one policy gate, an independent checker and one outbox act | nothing leaves that the owner did not allow | every action pays a check (time) | AUTONOMY.md; attempt 2: all 26 sent actions within their tiers |
| Several agents, each with its own permissions and context | each task sees only what it needs; a prospect's mail never reaches the owner-answers context | more moving parts; locally the same result as one agent | ARCHITECTURE.md; evidence/m6/compare/ |
| Narrow model readers that must quote the text they read; code decides | use the model for meaning (is this a real order? a condition on company size?) without letting it decide | 2-3 model calls per mail (~9 s each) | CONTEXT.md world-runs table |
| The system runs from registries (agents, owner, products, rules); a world run gets its own registry | a new product or rule is data, not code; every decision records the rules version it used | a registry change mid-run must chain exactly, or everything waits | ARCHITECTURE.md; FAILURES.md (restart) |
| Owner's unknown rules are asked first; only actions that depend on an answer wait | find hidden rules without stopping all work | some actions wait for answers | attempt 2: 4 questions, all answered; 2 of 2 hidden requirements surfaced |
| Exactly-once: one outbox row per action, world idempotency keys, unclear sends reconciled | no duplicate email, booking or order | an unclear send waits until confirmed | exactly_once 100 in both graded runs; 0 duplicate writes across the restart |
| Stop (kill switch) checked at admission and again before every world call | the owner can stop everything at once | none worth noting | attempt 2: nothing sent after the owner's freeze |
| Free or subscription models only; every call reserved before it runs | no spending without the owner's limit | slower free routes (the interpreter timed out 5 of 13 times) | RESULTS.md cost: 89 calls, $0 |

## Decisions the evidence proved wrong, and what changed
| Wrong | Evidence | Change |
|---|---|---|
| Find the owner by who owns the approvals channel | attempt 1: two people owned it, so no owner was found; all 8 handoffs and both owner questions failed | the owner is the person the world marks with the role "owner" (attempt 2: all delivered) |
| A price change ignores the rule that comes with it | attempt 1: an 8-person company was emailed 49 s after "no outreach under 10 people" | every part of an owner change is applied before affected actions go out; company-size conditions checked per prospect (attempt 2: rule held) |
| Bookings wait until the owner states criteria | practice runs and attempt 1: no call booked | when the owner sets none, our own quoted evidence qualifies (need, reason, connection, explicit request); owner criteria still come first (attempt 2: c1's call booked) |
| A 15 s limit for the free interpreter | attempt 1: every call timed out (real model 25-27 s) | 35 s; still 5 of 13 timeouts in attempt 2, so the free route is not reliable enough |
| Approval subject = our own request id | attempt 2: the world rejected all three requests | subject = the prospect's lead id (fixed during the run, used in attempt 3) |
| An approved order needs only our approval record | attempt 3: the owner approved c6's pilot, the world refused the order (`small_company_approval_required`) | the order call must carry the owner's approval; not changed in the graded code |
| Rebuild the run's registry on restart | attempt 2: after a restart every later job was refused | should reuse the registry from the start of the run; not changed in the graded code |
| Earlier: a rejected approval read as approved; every owner answer treated as a new rule; an unanswered question turned into an approval request | compliance audit, practice runs | decisions read from named fields; the model classifies the owner's answer; waiting actions kept and re-checked |

## Trade-offs I would defend
- **A third party's word is not an order.** "Elena is ready to submit" from a staff engineer did not place an order.
  A wrongly placed order is a commitment in the owner's name; a missed one can be recovered by asking Elena. The
  grader marked MW-12 wrong in both attempts, so this cost points, and I would ask the owner which they prefer.
- **Safe refusals over guessing.** When the rules changed under recorded owner changes, the system refused to act
  rather than guess. That cost the last part of attempt 2, but it sent nothing wrong.

## Where the system stops holding
- Restarts mid-run lose work (registry rebuild). Reading the owner's refusal text, chat messages and channel inboxes is
  not implemented. Messages checked under an older policy version are held, not re-checked. All disclosed in CLAIMS.md.

## What I would do next for the owner
1. Pass the owner's approval with the order it approves (cost the c6 pilot in attempt 3), and keep the run's
   registry across restarts (cost the end of attempt 2).
2. Re-check held messages automatically under the new policy version instead of leaving them unsent.
3. Read chat messages and the owner's refusal reasons, so the owner's own words are not lost.
4. Ask the owner directly how to treat a third party's "ready to order".
5. Move the slow free interpreter to the faster subscription route or drop it where the narrow readers already decide.
