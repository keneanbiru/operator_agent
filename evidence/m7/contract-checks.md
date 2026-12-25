# Contract checks, endpoint kenan-operator-desk (a83fcb45-85e7-463d-bc3f-3623813a212c), 26 Dec 2026 (UTC 22:02-22:20 on 25 Dec)

Registered by Claude with the user's approval (relay transport, operator@1.0.0). Key stored only in
~/.config/copperline/operator-relay.env (mode 600). The Week 2 factory endpoint (588fbacd...) was not touched.
The user's own earlier operator endpoint (627aa17c..., health failing on 25 Dec, its key not on this machine) was not touched.

| # | Server | Result | Failing rules | What it showed |
|---|---|---|---|---|
| health | 143597d | ok, 224 ms | - | relay transport works |
| 1 | 143597d | fail | start_session answers (tool_error); status output_schema | our refusal: "world{mcp_url,operator_token,expires_at}" |
| 2 | experiment A (scratch copy): status = {state} | fail | start_session only | status passes with the required field alone; refused world shape: {expires_at: str, mcp_url: str} (no operator_token) |
| 3 | B: start_session fix + status {state, memory_version: int} | fail | status output_schema | an integer memory_version fails the schema |
| 4 | C: status {state, memory_version: str} | **pass** (10/10) | - | memory_version is a string |
| 5 | repo code (this commit) | **pass** (10/10) | - | same as C, in the repository |

Decisions from the evidence: a start_session without operator_token gets accepted:false (no session, idempotent);
status answers {state, memory_version (string)}; in_flight is left out because its item format is not documented
and the check never sends work in flight. Experiments ran from a scratch copy; only the result went into src/.
