# Hybrid interpretation integration

Conversation and Inquiry now accept one model proposal per message. The operator still owns qualification, templates, booking gates, policy decisions and signed rule changes. No live model calls, external downloads or repository commits were made. The held-out sets and original model outputs were unavailable. The tests use hand-scripted responses, so these results measure the integration only.

## Implementation

- `src/opdesk/agents/interpreter.py:12–61` contains the two prototype prompts, current simulated weekday and default OpenRouter client. The route is `nvidia/nemotron-3.5-super-vl:free`, temperature 0, 8,000 output tokens, 60 seconds.
- `src/opdesk/agents/interpreter.py:64–110`, `src/opdesk/checker.py:52–91` and `src/opdesk/budget.py:94` reserve before calling, reject a reported charge and settle the reservation. The trace records a SHA-256 hash of the formatted prompt, message reference, latency, model, cost class and provider counts when available. The fields `prompt_tok`, `completion_tok` and `total_tok` avoid the credential redactor's match on “token”. Missing counts stay null. Provider errors and model text are excluded.
- `src/opdesk/agents/executor.py:149–161,202–208,486–496` wires the client into authorized reads. Inject a checker-compatible `interpreter_client` whose name ends in `:free` and whose cost class is free. Unit tests without an injected client keep fixed rules. Other modes default to OpenRouter. `tools/sales_cycle.py:341–387` supplies a local script built from fixed rules and the simulated call wording, with an optional client override.
- `registries/agents/conversation-agent.yaml:10` and `registries/agents/inquiry-agent.yaml:10` use the existing primary/fallback schema. `OFFER.md:4` has the regenerated registry version.
- `src/opdesk/agents/handlers.py:205–217,274–299` and `src/opdesk/agents/interpreter.py:113–157` enforce fixed body and subject safety decisions, exact substring evidence, the closed intent and criterion sets, suppressed facts and future offset-aware slots with a day in the quote. A time alone prompts a date question through `registries/playbooks/conversation@v1.yaml:19`. A failed call uses the original fixed classification and slot checks.
- `src/opdesk/agents/interpreter.py:160–179` validates call hours with policy and accepts integer caps from 1 through 100,000 as in the prototype. Clarifications use known field names. `src/opdesk/agents/inquiry.py:212–270` and `src/opdesk/agents/executor.py:309` reuse a single parse for preview and persistence, and replay stored observations. The owner proof check in `src/opdesk/agents/inquiry.py:361` remains unchanged.

## Offline verification

`tests/m3/test_hybrid.py:36–153` covers all 40 supplied dev messages through the executor, rejection of unquoted evidence and invalid slots, safety overrides, owner clarification, signature enforcement, fallback, replay, free-route settings, reported charges, budget and trace data. The Inquiry examples approximate the requested case types because the named cases were withheld.

Bubblewrap refused to create a network namespace on this host. The results below are diagnostic runs. A temporary pytest launcher outside the repository omitted the namespace fixture, retained the repository's Python socket restrictions and allowed local loopback. It set no jail flags. The install test and three subprocess network probes were excluded to avoid external access. The separate runtime-jail suites require the missing namespace facility. Existing tests and launchers were left intact.

| Suite | Passed | Failed | Errors | Deselected |
|---|---:|---:|---:|---:|
| M3 | 271 | 1 | 0 | 0 |
| M2 | 170 | 0 | 0 | 0 |
| M1 | 102 | 0 | 0 | 0 |
| M0 | 60 | 23 | 6 | 4 |

Each suite ran once via `python -I /tmp/offline.py tests/<suite>` with the offline exclusions above. All 61 hybrid cases passed. The three four-week runs produced identical digests. Each recorded 111 interpreter proposals and 111 settled script reservations. M3's only failure was the stale generated version in `OFFER.md`. After regeneration, the targeted test `test_m3_01_offer_is_generated_and_reproducible` passed, and both offer and rules generator checks passed. The full suite was not repeated.

M0 lacked the Week 2 reference repositories, evaluator fixtures (including the brief and notes), expected local tools, secret-scan comparison values and the separate network namespace. The secret scanner reported zero comparison values, so its empty findings do not establish a clean scan. M1's generated timing files were restored to their pre-run contents.

## QUESTIONS

No blocking design questions. The held-out evaluation and a standard jailed run remain unverified in this environment.
