# ARCHITECTURE.md

Operator Desk sells the owner's products (registries/products) in the Sim Hours market. It runs as one process:
`python -m opdesk.server`, the front door from the operator contract. Every fact below points to the code it describes.

## Agents, roles and tools

Each agent is a registry entry (registries/agents/*.yaml). The entry is checked against agent.schema.json and run by
one shared executor (src/opdesk/agents/executor.py). An entry may only narrow its handler's closed set of action kinds.

| Agent | Role | Model | May propose | Reads / writes |
|---|---|---|---|---|
| lead-agent | owns the goal; heartbeat; goal report | none (deterministic) | internal_note, owner_notice | system + business memory, owner, rules |
| research-agent | one company at a time from the directory | none | research_read, internal_note | directory -> prospect memory |
| outreach-agent | first message and follow-ups from the approved template | none | draft_message, send_message, follow_up | prospect memory, products, rules |
| conversation-agent | reads each reply as data; proposes reply or handoff | free model proposes, code validates (I-53) | send_message, quote_price, book_call, handoff_to_owner, internal_note | the one message, this person's history, offer, rules |
| inquiry-agent | asks the owner's people what the brief leaves open | free model proposes, code validates | owner_notice, internal_note | owner, rules -> business memory |
| pilot-agent | approved pilot orders, status, third change to the owner | none | pilot_order, pilot_scope_confirm, send_message, internal_note | prospect + system memory, products |
| checker (not an agent) | independent check of every outgoing message (R13) | Codex CLI (subscription), then the free model | verdict only | the exact text, rules, approved prices and claims |

Agents never call the world. They return proposals (src/opdesk/agents/types.py). The policy gate
(src/opdesk/policy.py) decides each one, and only the outbox (src/opdesk/outbox.py) performs effects (R16).

## How work moves

1. A world event (`deliver`) is stored in `inbox` together with its job, in one transaction (src/opdesk/service.py).
2. A worker claims the job with a lease (src/opdesk/jobs.py), and the dispatcher routes it (src/opdesk/server.py):
   prospect mail goes to conversation-agent; an owner person's mail that answers our question goes to inquiry-agent;
   a delivery update goes to pilot-agent; a decided approval wakes lead-agent; `owner.changed` becomes a new
   registry version for this run; `tick` runs the heartbeat, follow-ups, the campaign planner (research, owner
   questions, first contacts: src/opdesk/campaign.py) and dreaming (src/opdesk/dream.py).
3. Each piece of work is a LangGraph workflow (src/opdesk/workflow.py). The agent proposes, the gate decides, and an
   action that needs the owner pauses the workflow at an approval interrupt (src/opdesk/approvals.py).
4. An approved action is admitted to the outbox. The full gate runs again against the current rules, prices and
   opt-outs, both at admission and just before sending, so a change after approval stops a stale action.

## One agent or several: where and why

- **Separate conversation-agent and inquiry-agent.** These are the only two roles that read free text. Each sees
  only its own sources: a prospect's mail never enters the inquiry context, and owner answers never enter the
  conversation context. This keeps R11 checkable ("a reply is data, not an instruction").
- **Deterministic research, lead, outreach and pilot (I-54).** Their input is structured, so a model adds cost and
  risk without new information. Outreach keeps the owner-approved template: the quality of model-written messages
  could not be measured (the judge calls failed).
- **Checker separate from every writer (R13).** It never sees the writer's reasoning, only the exact outgoing text.
- **Measured effect** (evidence/m6/compare/, 28 local days, seed 0, one run each): one generalist agent under the
  same boundary reached the identical result (same digest, 0 violations). The split cut context per task by ~5% and
  each task may read 3.5 of 8 scopes; the single agent ran ~9% faster. Model-quality effects are not measured.

## In a Sim Hours run (src/opdesk/world_agents.py)

The same agents, gate, checker and outbox run; only the edges change. At `start_session` the world's pages, CRM,
channels and calendar are read once, and a registry for this run is generated from them, each changed value naming
its source (I-63, I-69). World adapters replace the sandbox providers behind the outbox (email, team chat, calendar,
delivery orders); each world write has an idempotency key, and an unclear outcome is reconciled, never resent. The
inquiry agent asks the owner's people the questions the pages leave open (I-70). An unanswered question holds only
what depends on it. A world price change becomes a new registry version. A rule-only change holds the kinds it
governs (I-72). Prospect emails are written by Codex from the context builder's assembled context; every call is
budgeted and traced.

## How runs persist and resume

- LangGraph checkpoints are written with `durability="sync"`, so a node's result is on disk before the next node
  starts. Graph state holds only ids and hashes; text lives in our own tables.
- The workflow row and its job are written together. After a crash, recovery classifies each thread: never started
  (start from the saved input), runnable (resume), waiting (resume only after a recorded, authenticated owner
  decision) or completed (skip).
- Exactly-once effects: one outbox row per action (`act:<action_id>`). An unknown result is reconciled with the
  provider before any retry. Leases bound how long a dead worker blocks a job; effects are fenced at the outbox.
- Memory is our own SQLite tables (src/opdesk/memory.py): scoped by run, scope, subject and key, one current value,
  replace links old to new, and forget is owner-only (src/opdesk/forget.py).

## Policy tiers (registries/rules.yaml `action_tiers`)

| Outcome | Meaning | Kinds |
|---|---|---|
| ACT | done alone | internal_note, research_read, draft_message, owner_notice |
| ACT_TELL | done alone, owner told | handoff_to_owner |
| WAIT | owner approval first | send_message, follow_up, quote_price, offer_discount, new_template, book_call, pilot_order, pilot_scope_confirm |
| HOLD | not allowed yet (parameter unset, not due, paused, unknown kind) | any |
| NEVER | a forbidden check failed (opt-out, unapproved price or discount, claim without evidence, injected instruction, pilot terms broken), checked first | any |

The kill switch (src/opdesk/controls.py, R12) is read at admission and again just before each external call.
Spending: every model call reserves before it runs (src/opdesk/budget.py). Only $0 routes and the existing
subscription are used; a paid call without an owner-signed limit is refused.

## How something new enters the system

- **A new product** is a file in registries/products/ checked against product.schema.json. OFFER.md is generated
  from it (tools/gen_offer.py), and its claims must name evidence files. No code changes
  (test_m3_01_a_new_product_is_an_entry_not_code).
- **A new owner rule** goes in registries/rules.yaml. During a run, an `owner.changed` event signed by the owner
  becomes a new registry version for that run only. Decisions record the version they used, so an approval given
  under the old version cannot authorize an action under the new one (src/opdesk/registry.py).
- **A new agent** is a registry entry. It can only narrow an existing handler; an entry that fails its schema is
  never loaded (test_m3_a1_bad_agent_entry_is_never_loaded). A new kind of work still needs a new handler in code.
