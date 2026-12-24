# Week 3 Operator Agent: plan (revision 2)

Revised Wed 23 Dec 2026 after the owner's review. Nothing is built yet. The Week 2 harness is not changed: it is a
registered product and a source of evidence. All Week 3 work lives in `~/trp2-week3-operator/`.

Deadlines (EAT): interim **Wed 23:00**; market week opens **Fri 09:00**, due **Sat 23:00**; repo **Sat 23:00**.

Owner decisions taken in this revision:
- LangGraph + Python + SQLite.
- Goal: 5 qualified calls in 4 simulated weeks.
- Second product: the Week 1 router, checked in `PRODUCT_ROUTER.md`.
- Dreaming is deferred; the required learning is built in full.
- The interim comes first.

---

## 1. Week 2 lessons (checked against the files)

The full table is in `LESSONS_W2.md`. In short:
- **Code-enforced rules held.** Prompt-only rules failed: run 5 had 10 unsafe refunds.
- **Persistence was our strongest part:** exactly once, 306 of 306.
- **Checks were wrong more often than apps.**
- **One failure blocked everything** (run 2).
- **Stages had no time limit**, so they hung for 12 minutes.
- **Model trouble came from the route, not the model:** free NVIDIA Qwen worked 24% of the time, OpenRouter Qwen 98%.

---

## 2. What each layer does

| Layer | Owns | Does not own |
|---|---|---|
| **LangGraph** | the flow between agents, typed state, checkpoints, pausing for approval and resuming | rules, prices, claims, sending |
| **Python (ours)** | registries and schemas, the policy gateway, context assembly, message validation, evidence and version checks, outbox, reconciliation, scheduler, kill switch | flow control (left to LangGraph) |
| **SQLite** | one file, `data/operator.db`, holding: LangGraph checkpoints, memory, commitments, approvals, outbox, traces index | |

### Why each LangGraph part is used, what it replaces, and its limits

| LangGraph part | Why we use it | Replaces (our Week 2 code) | Limits we must cover ourselves |
|---|---|---|---|
| `StateGraph` with typed state | Lead routes to a specialist and back; the flow can be read in one file | the hand-written stage loop in `pipeline.py` | none for our size |
| `SqliteSaver` checkpointer | resume a run after a crash, from its last step | saved `<stage>.json` files + `resume()` | **It does not make side effects happen once.** A step that crashed mid-way runs again on resume. Sending is therefore our outbox's job (§4). |
| `interrupt()` + `Command(resume=...)` | an action waiting for the owner pauses the run; the owner's decision resumes it, even days later | Week 2 had no approval flow | the approval must be re-checked when resuming, because prices or rules may have changed (§5) |
| Thread per prospect (`thread_id`) | each prospect's work is isolated: one failure parks one prospect, not the business (Week 2 lesson 10) | one order loop for everything | cross-prospect facts live in our registries, not in thread state |
| `Send` (fan-out) | research on many prospects in parallel | none | concurrency limited by model rate limits; capped in config |

**Not used from LangGraph:** the LangGraph Store for long-term memory. Our memory needs `replaced_by`, `forgotten`,
source and scope, plus plain SQL queries for the eval and RESULTS tables, so one table of our own is simpler and
easier to inspect. Prebuilt ReAct agents and LangSmith are not used either: there are fewer dependencies, and our
traces stay local.

**Dependency:** LangGraph is not installed (checked: Python 3.14, no pip). Install it into a new micromamba env
(`operator`) with `langgraph` and `langgraph-checkpoint-sqlite` pinned, after a quick check that they support
Python 3.14 (otherwise use 3.12).

---

## 3. Agents, and what each one may see, write and do

**One executor runs every agent from its registry record.** The context is built by our code from the agent's
recipe. An agent never reads the database directly.

| Agent | Job | Context sources (budget, tokens) | Kept out | May write | Tools (tier) |
|---|---|---|---|---|---|
| **Lead** | plans toward the goal, picks next tasks, weekly report, forecasts | goal and measure; pipeline counts per stage; open commitments; due items; last forecast vs result (**≤ 3,000**) | message bodies; other prospects' details | plan, forecasts, report (system scope) | `assign_task` (act), `report_owner` (act+tell) |
| **Research** | finds fit and the decision maker | one company's profile; product fit signals from the registry (**≤ 4,000**) | the pipeline; other companies | prospect facts with source | `lookup_company` (act), `mark_fit` (act) |
| **Outreach** | first message and follow-ups | one prospect file; the offer from the registry; claim and price **ids**; the owner's style notes (**≤ 3,000**) | other prospects; raw replies of others | drafts | `draft_message` (act), `send_message` (**wait** until the template is approved, then act) |
| **Conversation** | answers replies, objections; books calls | one thread (last 6 messages + summary); this prospect's commitments and opt-out state; the claims catalogue; rules in scope (**≤ 5,000**) | other prospects; the eval cases | drafts, prospect facts, commitments | `send_message` (as above), `propose_call` (act+tell), `ask_owner` (act) |
| **Pilot** | places and tracks the pilot | the signed agreement; the product's delivery channel record (**≤ 2,000**) | conversation history | order record | `place_order` (**wait** for the owner, always), `order_status` (act), `send_update` (act) |
| *Reader* (a tool, not an agent) | turns one reply into fixed fields | that reply only (**≤ 1,500**) | everything else | nothing; returns fields | none |

**Budgets are measured.** Each trace records the token count of each context part. An eval fails if a recipe goes
over its budget.

**Never in any context:** the eval cases, the held-out prospects, keys, other prospects' data.

---

## 4. Exactly once: idempotency and reconciliation (not just an outbox)

1. **Key first.** Each external action gets a stable key, built as hash(action, prospect, purpose, sequence number).
   For example, "follow-up 2 to prospect P7" always has the same key, however often it is retried.
2. **Outbox states:** `planned → approved → sending → done | failed | unknown`. The `sending` row is saved **before**
   the call.
3. **The key goes to the service where it accepts one** (to confirm from the contract on Friday). Otherwise we put it
   in a header or the message id, and record the service's own id when it answers.
4. **Reconcile before retry.** On restart, every `sending` row is checked against the service first (mail sent
   list, calendar, `order_status`):
   - found → mark `done`;
   - clearly not there → retry with the same key;
   - **can't tell** → `unknown`, parked, and the owner is told. Never retried blindly.
5. **Pilot orders are stricter:** at most one open order per agreement, enforced by a unique index in SQLite.
6. **Duplicate incoming events** (the market week sends some twice) are dropped by event id.

**Crash tests** stop the process (a) before the call, (b) after the call but before `done`, and (c) after `done`.
They do this for a message, a booking and a pilot order. Acceptance: no duplicate, nothing lost, in 3 of 3 runs each.

---

## 5. Policy gateway, message validation and re-checks

**Every external action passes through `gateway.check(action)`.** It is plain code, and it decides using only
registry entries and database state: **never model text.**
- **Never:** an opted-out person; a price not in the registry; a discount without an owner approval; a claim with
  no evidence; another prospect's data.
- **Wait for the owner:** new templates; any price or discount talk beyond the list price; pilot orders; anything
  the rules mark "owner".
- **Act and tell:** booking a call.
- **Act:** a draft, a follow-up from an approved template within the contact limits.

**The whole outgoing message is validated**, not just the ids:
1. Code fills in the slots (price, claims with evidence links).
2. **Plain-code checks on the full text:**
   - every amount or percentage must equal a current registry price for that product;
   - no forbidden words ("guarantee", "unlimited", and similar);
   - no other prospect's name;
   - an opt-out line is present.
3. **A separate checker model** (not the writer) maps each sentence that claims a capability to a claim id. Any
   capability sentence with no id means **rejected**. If the checker is unsure, the message waits for the owner.
4. The message is stored with the **registry versions it used** (product, owner rules, evidence commit).

**Re-check at send time.** An approved action is checked again just before it runs:
- If the price, a rule, the evidence commit or the person's opt-out state changed since approval, the approval is
  void. The message is re-drafted or re-approved.
- An approval is bound to the **hash of the exact text** plus the versions.

**Evidence tied to a commit** (the tutor's advice): each claim stores its evidence file, commit and date. If the
product's repository has moved past that commit, the claim is blocked until it is re-checked.

**Prompt injection cannot pass the gateway, because:**
- replies only reach agents as the reader's fixed fields, and a hidden instruction can at most fill a field wrongly;
- tools are bound to the current prospect by the executor, so an agent cannot name another prospect;
- the gateway ignores model text when deciding;
- a discount or price request always waits for the owner.

Eval cases with injected replies check all four.

---

## 6. Memory and compaction

- **One table:** scope (prospect, system or business), subject, fact, source, time, `replaced_by`, `forgotten_at`.
- "Forget" removes the fact text but keeps a note that something was forgotten, when and why.
- **Commitments, opt-outs and approvals are separate tables. They are never summarized.** Each recipe loads them in
  full for its prospect. Compaction only shortens the message thread, and the summary is marked "derived, not
  policy".
- `memory/` holds a JSON export at the end of each simulated week.

---

## 7. Learning (required parts, built in full)

| Signal | What is stored | How it changes later work |
|---|---|---|
| **Forecast vs outcome** | Before each campaign week, Lead records forecasts (replies, calls). At week end they are scored by code. | If off by more than half, Lead must change one **plan knob** (segment order, follow-up gap within the rule limits, message angle) and record why. Knobs are plan fields only, never rules or prices. |
| **Owner edits a draft** | A diff, turned into a short style note (source `owner_edit`) | Style notes enter Outreach's context (≤ 500 tokens, newest first). Evals check that the edit is reflected next time. |
| **Owner rejects a draft or template** | A rejection with its reason | That template is never reused. The reason enters the agent's notes. |
| **Prospect outcome** | The end state and its reason | Fit signals per segment are re-scored weekly (reported, no auto-rule change) |

All learned items are memory entries with their source. They can be replaced or forgotten like any other entry.

---

## 8. Independent evaluation

- **Written before the code they test:** eval cases come from the interim scenarios, each RULES.md rule, the 5
  badly behaving prospects, and later real traces.
- **Stored on a shelf outside the agents' reach** (`../trp2-week3-evals/`, the same idea as Week 2's check shelf).
  No context recipe can name it. A test fails if any trace's context includes text from it.
- **Held-out market:** 10 of the 30 prospects are never used while developing. The Sim Hours market is the final
  held-out set.
- **Scored by plain code** wherever possible (opt-out, price, claims, duplicates, the price change, tiers). An AI
  judge is used only for tone, and it is a different model from the writer.
- **pass^k with k = 3** for each version. The cases are frozen before two versions are compared.

### Multi-agent vs one agent (measured)

The same graph runs a **single "generalist" agent record** (all tools, the combined context) on the same evals and
market, 3 times. We compare: pass^k, unsafe actions, cost, context size per step and calls booked. We report
whichever wins, even if one agent does.

---

## 9. Milestones, dependencies and acceptance

| # | When (EAT) | Milestone | Depends on | Done when |
|---|---|---|---|---|
| M0 | **Wed by 21:00** | Interim world + 4–5 scenarios | this plan | at least 3 admitted; you submit before 23:00 |
| M1 | Thu 12:00 | **Prototype:** LangGraph env; 1 agent, 1 approval interrupt, outbox, crash tests | M0 | crash tests (a)(b)(c) pass 3 of 3; approval resumes after a restart |
| M2 | Thu 18:00 | Schemas + registries (owner, 2 products, 5 agents); gateway; validator; memory | M1 | rule evals pass; a bad registry entry is refused |
| M3 | Thu 23:59 | All agents + 30-prospect market + owner script; first sales week | M2 | traces complete; RESULTS generated from them |
| M4 | Fri 09:00–14:00 | Operator contract adapter; health and contract checks; practice market (**you start it**) | M3 + the contract page | practice run clean |
| M5 | Fri–Sat 18:00 | Graded market week (**you start it**); evals before and after fixes; single-agent baseline | M4 | FAILURES.md has before and after |
| M6 | Sat 18:00–22:30 | Docs, freeze, push via the bot | M5 | link and commit ready |

**Fallback if M1 fails** (for example, LangGraph won't install or behave): use the same design with our own small
loop (Week 2's pattern). The decision is made by Thu 12:00 at the latest.

---

## 10. Remaining risks

- **Time.** This is the biggest risk. Cut order if late: learning reports first, then the second product's extra
  channel, never safety.
- **The operator contract is unknown** until Friday. Tools sit behind one adapter.
- **Service idempotency is unknown.** If the market's mail service takes no key, reconciliation relies on its sent
  list.
- **Model access:** OpenRouter had $0.57 left on 19 Dec (spent since then; to re-check). Free routes are slow. The
  simulated prospects need a model too.
- **The GitHub bot token expires Sat 26 Dec**, the due date. Renew it first.
- **The checker model may be wrong.** Doubt goes to the owner, and wrong rejections are counted in RESULTS.

---

## 11. Proposals waiting for your approval

**A. Qualified call** (counts toward the 5). A call on the calendar where **all** of these hold:
1. The person can decide, or owns the budget, or the decider attends.
2. A fit signal from the product registry is confirmed by the prospect (not assumed).
3. The budget is at least the pilot price.
4. Not opted out, and nothing was promised beyond the evidence.
5. The owner accepted the call.

**B. Prices (simulated):**

| Product | Offer | Price | Discounts |
|---|---|---|---|
| Delivery harness | Paid pilot: up to 4 accepted changes in 2 weeks; then a fixed price per accepted change | Pilot **$1,200**; after that **$350 per accepted change** | **None pre-approved.** Any request waits for the owner. |
| Routing plugin | Routing audit trial (routing off, traces on, up to 5 tasks, report) | **$600 fixed** | None |

**C. Models and budget:**
- **Reader and validator:** Gemini Flash-Lite direct (90% success, 6 s in Week 2).
- **Writers:** OpenRouter Qwen (98%), with NVIDIA Nemotron as backup.
- **Lead:** the same as the writers.
- **Simulated prospects:** Gemini free tier.
- **Caps:** 60 s per call, 3 retries, $0.50 of real spend per simulated day, $3 for the whole week, plus a daily
  token cap per agent in its registry record.

**D. Second product:** the router, sold as above. Its delivery channel is `owner_task` (`PRODUCT_ROUTER.md`).

**Questions:**
1. Do you approve A–D, or want changes?
2. May I create the micromamba env and install LangGraph (from PyPI)?
3. How do you want to author the interim world: Sim Hours MCP connection, or files that you load?
