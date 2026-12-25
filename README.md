# Operator Desk (TRP2 Week 3): a persistent multi-agent sales operator

Operator Desk runs a small business's sales week in the Sim Hours market. It finds and researches prospects, writes
the first messages from approved templates, answers replies, books calls, asks the owner what the brief leaves open,
and orders pilots. Every outgoing action passes one policy gate and, where the owner's rules say so, waits for the
owner's approval. Design: ARCHITECTURE.md. Context and memory: CONTEXT.md. Limits of the work: CLAIMS.md.

Status (25 Dec 2026): milestones M0 to M5 pass their local gates (docs/milestones.md). The live Sim Hours connection
(M7) has started: discovery mode reads the world only. The world adapters, practice runs and the graded run are
still to come, and nothing here reports a live result yet.

## Setup (reproducible)
```
micromamba create -y -n operator -c conda-forge python=3.12
micromamba run -n operator python -m pip install -r requirements.lock
micromamba run -n operator python -I tools/fixtures.py verify
```

## Run the tests (offline, inside the network jail)
```
micromamba run -n operator python -I tools/run_suite.py m0 tests/m0 -m "not install"     # likewise m1, m2
micromamba run -n operator python -I tools/run_suite.py --runtime-jail m3 tests/m3        # likewise m4, m5, m7
micromamba run -n operator python -I tools/break_check.py m5 /tmp/break-m5.json          # deliberate breaks must be caught
```
Each suite writes machine-readable evidence to evidence/<milestone>/.

## Run the sales week locally (scripted market, no network, $0)
```
OPDESK_DATA_DIR=/tmp/week micromamba run -n operator python -I tools/sales_cycle.py /tmp/week --days 28
```

## Run it in Sim Hours (the user starts runs)
1. Register an endpoint with the operator contract (relay transport). Save its relay key in
   `~/.config/copperline/operator-relay.env` as `OPERATOR_RELAY_KEY=...` with mode 600.
2. Start the front door. `discovery` reads the world only; `writes` is for a run the user approved:
   ```
   tools/run_live.sh <data_dir> discovery
   ```
3. Start the practice or graded run in Sim Hours. Owner actions (approve, correct, pause, forget) use the
   authenticated owner CLI `python -m opdesk.cli` (docs/runbook.md).

## Framework and models
- LangGraph 1.3.6 (StateGraph, interrupts, SQLite checkpointer) runs the persistent workflows. There is no prebuilt
  agent: every model call goes through our own budget, context and trace code.
- httpx, PyYAML and jsonschema are used at run time; pytest and the MCP Python SDK (contract test client) are used
  only in tests (requirements.lock).
- Models (src/opdesk/agents/interpreter.py, src/opdesk/checker.py):
  - conversation and inquiry interpretation use `nvidia/nemotron-3.5-super-vl:free` (OpenRouter, $0);
  - the message checker uses the Codex CLI first (the user's existing subscription allowance, counted as calls,
    never dollars), then the same free model.
  A call that reports a cost above $0 is refused (src/opdesk/budget.py). If no checker answers, the message is
  held, never sent (fail closed). The free route's rate limit is open issue OI-31.

## Reused work and credits
- **Week 2 delivery harness** (`~/trp2-week2-lab/delivery-harness` @ ffb229d, my own earlier work): the relay
  transport is an adapted copy (src/opdesk/transport/relay.py; its header lists every change).
- **Libraries:** LangGraph, langgraph-checkpoint-sqlite, httpx, PyYAML, jsonschema; pytest and the MCP Python SDK
  in tests.
- **Ideas:** Appendix A of the brief (agents and products as schema records); Feng et al. 2025 levels of autonomy
  (AUTONOMY.md); the LangGraph persistence and interrupt documentation.
- **Everything else is written for this project:** the policy gate, outbox, approvals, owner proof, memory and
  forget, the context budgets, the campaign planner, forecasts, dreaming, discovery and the tests.

## Documents
docs/decisions.md · docs/open-issues.md · docs/runbook.md · docs/milestones.md · docs/traceability.yaml ·
docs/product-claims.yaml · OFFER.md · RULES.md (both generated from registries/)
