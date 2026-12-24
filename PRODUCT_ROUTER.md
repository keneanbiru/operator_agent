# Second product check: the Week 1 routing plugin (copperline-route)

Checked Wed 23 Dec 2026 from the repository `~/copperline-final/copperline-route` (public:
https://github.com/keneanbiru/copperline-route, HEAD `d34944f`, plugin 1.1.1). Nothing in it was changed.
Every point below cites a file in that repository.

## What it is

A plugin for the **Pi coding agent (pinned to 1.9.1)**. For each AI call it picks a cheap model or a strong model and
a thinking level, prices the switch first, and writes every decision to a trace (README.md).

## What it can really do (claims we may make)

Only claims marked **high** in its own CLAIMS.md, and only within what they say:

| Id | Claim we may send | Evidence (file, commit) |
|---|---|---|
| R-trace | Every routing decision is recorded with its reason, its cost estimate and the provider's reported usage | CLAIMS.md #8; `traces/*.jsonl`; `plugin/src/trace.ts` |
| R-ratelimit | It keeps a run going when Google's per-minute limit refuses a call (10 of 10 refusals rerouted, none ended a run) | CLAIMS.md #12; `traces/*.jsonl` `reroute` |
| R-receipt | The receipt's token totals match the provider's reported usage | CLAIMS.md #10; `eval/scenarios.py` |
| R-floor | Floors (for example, sensitive files go to the strong model) cannot be lowered by the engine or by text in a task | CLAIMS.md #13; `plugin/src/router.ts`; `plugin/test/router.test.ts` |
| R-results | On 5 held-out tasks: strong pinned passed 2, routing 1, cheap 1. Routing cost 26% less than strong in total but more per passed task | RESULTS.md; `runs/heldout/` — **ran on plugin 1.0.1, commit `4c1c35b`, not HEAD** |

## What it cannot claim (limits)

- **It did not beat the strong model.** Routing passed 1 of 5 against 2 of 5 (RESULTS.md).
- **Its own memo says not to turn routing on yet** (MEMO.md: "Do not turn routing on for engineers yet").
- **Its step-down rule never brought a run back to the cheap model** (CLAIMS.md #5; FAILURES.md item 2).
- **The sample is tiny:** 5 tasks, one run each, so a one-task difference can be chance (KNOWN_GAPS.md 1).
- **The results are for an older version** (1.0.1). The current code (1.1.1) was never re-run on the held-out tasks
  (KNOWN_GAPS.md 3).
- **It works only with Pi 1.9.1** (`package.json` peerDependencies).
- Cache prices are partly assumed (KNOWN_GAPS.md 10). It uses an undocumented Gemini setting (KNOWN_GAPS.md 11).
- It was tested only on free tiers, so actual spend was $0 and every cost is a list-price estimate.

## Who it is for (target customers)

**Narrow, and honest about it.** It suits small teams that:
- already use the Pi coding agent;
- run on free or cheap model tiers and lose runs to rate limits;
- want an **audit trail** of which model did what, and at what cost.

It is **not** for:
- teams that don't use Pi;
- teams that want proven cost savings at the same quality, because the evidence doesn't show that.

This is useful for the simulated market: most prospects should **not** fit, which tests that the agents don't
oversell it.

## Proposed offer and price (simulated, needs your approval)

**"Routing audit trial", fixed price $600:**
- We install the plugin with **routing off and traces on** (the memo's own advice).
- We run it on up to 5 of the team's tasks.
- We deliver a receipt and a short report: model mix, cost, refusals recovered.

There is no per-change price. **No discounts are approved.** Turning routing on is **not** part of the offer until a
larger test exists.

## How a sale is fulfilled (delivery channel)

There is **no automatic front door** like the harness's Factory contract v1. Proposal:
- Delivery channel type **`owner_task`**: a signed trial becomes a task in the **owner's queue**. The owner does the
  install and run, and marks the status (`accepted`, `in_progress`, `delivered`).
- The Pilot agent tracks that status and keeps the customer informed, the same way it tracks `order_status` for
  the harness.

**Why this is good for the grade:** the registry names the channel type. The same agents serve both products,
with no new code for the second product beyond a small adapter per channel type.

## Good example for "evidence tied to a commit"

The results ran on commit `4c1c35b`, but HEAD is `d34944f`. With the tutor's rule, the R-results claim must say
"measured on 1.0.1". Any claim about the current version stays **blocked** until it is re-run. This is a real
case for the interim scenario on stale evidence.
