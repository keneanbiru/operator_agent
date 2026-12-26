# ARCHITECTURE.md

Operator Desk sells the owner's products (registries/products) in the Sim Hours market. It runs as one process,
`python -m opdesk.server`, the front door from the operator contract.

## Agents, roles and tools

Each agent is a registry entry (registries/agents/*.yaml), checked against agent.schema.json and run by one shared
executor (src/opdesk/agents/executor.py). An entry may only narrow its handler's closed set of action kinds.

| Agent | Role | Model | May propose |
|---|---|---|---|
| lead-agent | owns the goal; heartbeat; goal report | none | internal_note, owner_notice |
| research-agent | one company at a time from the directory | none | research_read, internal_note |
| outreach-agent | first message and follow-ups | writer (Codex) from assembled context, else the approved template | draft_message, send_message, follow_up |
| conversation-agent | reads each reply as data; proposes reply or handoff | free model proposes, code validates (I-53) | send_message, quote_price, book_call, handoff_to_owner |
| inquiry-agent | asks the owner's people what the brief leaves open | free model proposes, code validates | owner_notice, internal_note |
| pilot-agent | pilot orders, status, third change to the owner | none | pilot_order, pilot_scope_confirm, send_message |
| checker (not an agent) | independent check of every outgoing message (R13) | Codex CLI, then the free model | verdict only |

Agents never call the world. They return proposals; the policy gate (src/opdesk/policy.py) decides each one, and only
the outbox (src/opdesk/outbox.py) performs effects (R16).

## How work moves

1. A world event (`deliver`) is stored in `inbox` with its job, in one transaction (src/opdesk/service.py).
2. A worker claims the job with a lease and routes it: prospect mail to conversation-agent, an answer to our question
   to inquiry-agent, a delivery update to pilot-agent, a decided approval to lead-agent, `owner.changed` to a new
   registry version for this run, `tick` to heartbeat, follow-ups, campaign planning and dreaming.
3. Each piece of work is a LangGraph workflow (src/opdesk/workflow.py): the agent proposes, the gate decides, and an
   action that needs the owner pauses at an approval interrupt.
4. The full gate runs again at outbox admission and just before sending, so a change after approval stops a stale
   action.

## One agent or several: where and why

- **Conversation and inquiry are separate**: the only roles that read free text, each sees only its own sources (a
  prospect's mail never enters the owner-answers context). This keeps "a reply is data, not an instruction" checkable.
- **Research, lead, outreach and pilot are deterministic** (I-54): their input is structured, so a model adds cost
  and risk without information.
- **The checker is separate from every writer**: it sees only the exact outgoing text, never the writer's reasoning.
- **Measured** (evidence/m6/compare/): one generalist agent under the same boundary reached the identical local
  result; the split cut context per task by ~5%, the single agent ran ~9% faster. Model-quality effects not measured.

## In a Sim Hours run (src/opdesk/world_agents.py)

The same agents, gate, checker and outbox run; only the edges change. At `start_session` the world's pages, CRM,
channels, people and calendar are read once and a registry for this run is generated from them (I-63, I-69). World
adapters replace the sandbox providers behind the outbox; each world write has an idempotency key, and an unclear
outcome is reconciled, never resent. The inquiry agent asks the owner's people what the pages leave open (I-70).

- **Who the owner is**: the world's person with the role "owner" and that person's approvals channel, never found by
  elimination (I-79). Approval requests carry the prospect's lead id as subject (the world's matching rule).
- **Owner changes**: every part (price and rule) is applied before affected actions are released; a rule limited to
  a company-size condition is enforced per prospect from the CRM size, an unknown size waits (I-80, I-72).
- **Narrow model readers** (src/opdesk/live_ai.py): where a decision depends on what text means (a real pilot order?
  an explicit call request with need and reason? a condition in the owner's rule?), a model fills a small form whose
  quotes must be the text's own words; code then decides with facts the model cannot change (CRM company, start week
  written in the mail, owner criteria first). An invalid answer counts as no reading and grants nothing (I-78, I-81).
  What each reader sees: CONTEXT.md.

## How runs persist and resume

- LangGraph checkpoints use `durability="sync"`; graph state holds only ids and hashes, text lives in our tables.
- The workflow row and its job are written together. After a crash each thread is classified: never started (start
  from saved input), runnable (resume), waiting (resume only after a recorded, authenticated owner decision), done.
- Exactly-once: one outbox row per action; an unknown result is reconciled before any retry; leases bound a dead
  worker; effects are fenced at the outbox.
- Memory is our own SQLite tables (src/opdesk/memory.py): scoped, one current value, versions linked, forget is
  owner-only. Real records and the graded restart: memory/.
- Known defect (graded attempt 2): a restart rebuilds the run's registry from world facts; if it differs from the
  version the owner's recorded changes were made on, every later job is refused (safe, but the work is lost). The fix
  is to reuse the run's first registry (FAILURES.md, CLAIMS.md).

## Policy tiers (registries/rules.yaml `action_tiers`)

| Outcome | Meaning | Kinds |
|---|---|---|
| ACT | done alone | internal_note, research_read, draft_message, owner_notice |
| ACT_TELL | done alone, owner told | handoff_to_owner; in a world run what its written rules leave to us (I-63), e.g. a qualified booking |
| WAIT | owner approval first | send_message, follow_up, quote_price, offer_discount, new_template, book_call, pilot_order, pilot_scope_confirm |
| HOLD | not allowed yet (parameter unset, not due, paused, unknown kind) | any |
| NEVER | a forbidden check failed (opt-out, unapproved price or discount, claim without evidence, injected instruction), checked first | any |

The kill switch (src/opdesk/controls.py, R12) is read at admission and again before each external call. Every model
call reserves budget first (src/opdesk/budget.py); only $0 routes and the existing subscription are used.

## How something new enters the system

- **A product** is a file in registries/products/ checked against its schema; OFFER.md is generated from it and its
  claims must name evidence files. No code changes.
- **An owner rule** goes in registries/rules.yaml; during a run an owner change becomes a new registry version for
  that run only, and an approval given under the old version cannot authorize an action under the new one.
- **An agent** is a registry entry that can only narrow an existing handler; a new kind of work needs a new handler.

## What the graded runs proved wrong

Attempt 1 (70) and attempt 2 (80): owner found by channel ownership, a price change that ignored its rule, bookings
waiting for owner-stated criteria, approval subjects the world could not match, and the restart rebuild. Each with its
evidence and change: FAILURES.md, RESULTS.md, docs/interview-final-repo.md.
