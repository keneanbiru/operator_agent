# WEEK3_MAIN_NOTES.md → plan V3.1 + conditions C1–C8 coverage

Source: WEEK3_MAIN_NOTES.md (24 Dec 2026, 126 lines; kept outside the repo as fixture `sources/main-notes.md`,
sha256 b6be707d…f455a0). Each row quotes an exact phrase from the notes; tests/m0/test_m0_09_notes_and_brief.py checks
every quote against the hash-pinned file, every test ID against plan V3.1, and that every notes section 1–14 has rows.

Status values:
- **DONE-M0**: verified by an M0 test that passed.
- **PLANNED**: mapped to a later test. That test is NOT RUN, so this is not evidence.
- **SUPERSEDED**: replaced by a later user decision; the deciding row is named.
- **RESOLVED-DEFAULT**: the user approved a default; the real owner rule overrides it.
- **UNRESOLVED**: still open; names the open issue.
- **MISSING**: in the notes but not in V3.1 and not superseded; needs a plan addition (proposal given).
- **BLOCKED**: needs access or information we lack.

| ID | § | Quote from notes | V3.1 / C ref | Milestone | Tests | Status | Note |
|---|---|---|---|---|---|---|---|
| N01 | 1 | persistent, proactive, policy-controlled sales operator | D01, §2 | M1–M5 | M3-03, M4-10 | PLANNED | |
| N02 | 1 | Preserve the Week 1 router and Week 2 harness repositories | C1, D07 | M0 | M0-02, M6-06 | DONE-M0 | digests equal M0 baseline |
| N03 | 1 | The approved harness offer is a $1,200 supervised pilot | D06 | M2 | M2-11 | PLANNED | |
| N04 | 1 | do not promise rate-limit recovery while routing is disabled | D07 | M0/M3 | M0-05, M3-06 | DONE-M0 | R-ratelimit disabled; router audit test BLOCKED (OI-11) |
| N05 | 1 | Estimated costs are not actual expenditure | §0, D08 | M2/M6 | M2-09, M6-05 | PLANNED | |
| N06 | 1 | Initial operating budget: $3 | D08, C4 | — | — | SUPERSEDED | by D08 (no fixed $3 cap) + C4 (spend only within authorised amounts); real external limit: OpenRouter key $3/week (§0A) |
| N07 | 1 | 30 components across four groups (16/5/3/6) | D16 | — | — | SUPERSEDED | by D16 (no 30-component target); interim already submitted with 34 |
| N08 | 1 | at least 30 prospect teams, five difficult behaviors | R17 | M3 | M3-02 | PLANNED | five behaviours named B1–B5 |
| N09 | 1 | confirm current assignment requirements before submission | R01–R55 | M0 | M0-03 | RESOLVED-USER | 25 Dec: the user supplied the full brief; reconciled in docs/brief-reconciliation.md; re-confirm against the Sim Hours pages at M7-09 before submission |
| N10 | 2 | Retain LangGraph in an isolated environment | D01, I-02 | M0 | M0-04 | DONE-M0 | env `operator`, langgraph 1.3.6 |
| N11 | 2 | no managed-cloud migration or Deep Agents replacement | D01 | — | — | RESOLVED-USER | The user's overnight instruction of 25 Dec states it directly: "Do not replace the approved architecture with managed-cloud services or Deep Agents." Recorded as decision I-25; static check tests/m1/test_m1_13_trace_context.py::test_no_managed_cloud_or_deep_agents |
| N12 | 2 | Five agents: Lead (discover/classify) | D01 | M3 | M3-03 | PLANNED | |
| N13 | 2 | Shared executor is the only external action path | D01, §2 | M2 | M2-03 | PLANNED | |
| N14 | 2 | Agents cannot grant approvals or bypass policy | D13, decision 14 | M2 | M2-03, M2-04 | PLANNED | |
| N15 | 2 | is a proposed organization, not a fixed implementation requirement | §2 | M1 | — | UNRESOLVED | graph organisation is an engineer decision at M1 (plan §12); record in docs/decisions.md |
| N16 | 2 | MCP front door → authentication → persistent inbox | §2 | M1–M2 | M1-01, M1-03, M2-08 | PLANNED | |
| N17 | 2 | Owner controls and kill switch govern all writes | §2 | M2 | M2-10 | PLANNED | |
| N18 | 3 | Memory never overrides operational truth | D02, M4 step 1 | M4/M5 | M4-03, M5-06 | PLANNED | |
| N19 | 3 | Compile with checkpointer and store | D02 | — | M1-07 | SUPERSEDED | by D02: own SQLite memory tables, no mandatory LangGraph store |
| N20 | 3 | Verify concurrency and transaction behavior | M1 step 3 | M1 | M1-06 | PLANNED | |
| N21 | 3 | `prospect:<permanent_prospect_id>:workflow:<permanent_workflow_id>` | M1 step 3 | M0/M1 | M0-04, M1-04 | PLANNED | ID format used in M0-04 smoke test; full behaviour at M1 |
| N22 | 3 | Do not use a random new thread ID on retry | M1 step 3 | M1 | M1-03 | PLANNED | |
| N23 | 3 | `graph.invoke(None, config, durability="sync")` | D03 | M0/M1 | M0-04, M1-03 | PLANNED | API presence + sync resume behaviour DONE in M0-04; crash recovery at M1 |
| N24 | 3 | Use synchronous durability for ALL persistent workflows | D03 | M1 | M1-04 | PLANNED | |
| N25 | 3 | Sync checkpointing is neither global synchronization nor exactly-once execution | §5 outbox | M2 | M2-07 | PLANNED | |
| N26 | 3 | Recovery manager inspects `get_state` and `get_state_history` | M1 step 3 | M1 | M1-03, M1-04, M1-05, M1-11 | PLANNED | |
| N27 | 3 | Persistent inbox closes the gap before the first checkpoint | M1 step 3 | M1 | M1-03 | PLANNED | |
| N28 | 3 | Prevent concurrent execution of the same thread | M1 step 3, M4 | M1/M4 | M1-06, M4-11 | PLANNED | |
| N29 | 3 | Replay/debug checkpoint history only in isolated tests | §0, I-08 | M0 | M0-06 | DONE-M0 | all tests in the bwrap network jail; external effects impossible from tests |
| N30 | 4 | Four policy tiers: Act; Act and tell owner; Wait for approval; Never | M2 step 1 | M2 | M2-01 | PLANNED | |
| N31 | 4 | Check forbidden actions first | M2 step 1 | M2 | M2-01 | PLANNED | |
| N32 | 4 | Enforce pricing, discount, opt-out, outreach, follow-up, bookings | M2 step 1 | M2 | M2-01, M2-06 | PLANNED | |
| N33 | 4 | Use selective bounded semantic verification | D04 | — | M2-02 | SUPERSEDED | by D04: checker on EVERY outgoing message |
| N34 | 4 | Evidence-linked claims must distinguish record from inference | M3 step 3, M4 step 4 | M3/M4 | M3-03, M4-05 | PLANNED | |
| N35 | 4 | Mandatory lifecycle hooks | M2 steps 2–4 | M2 | M2-03, M2-07, M2-08 | PLANNED | |
| N36 | 4 | Approval is for the exact action, not blanket authority | M2 step 3, decision 4 | M2 | M2-04, M2-06 | PLANNED | |
| N37 | 4 | Use JSON-serializable interrupt payload with approval_id | M2 step 3 | M0/M2 | M0-04, M2-05 | PLANNED | M0-04 already uses an IDs-only payload |
| N38 | 4 | Do not swallow interrupt exceptions | M2 step 3 | M2 | M2-05 | PLANNED | |
| N39 | 4 | including relevant parent nodes when subgraphs interrupt | — | M2 | — | MISSING | V3.1 has no subgraph wording; proposal: add to M2-05 a case where a subgraph node interrupts and the parent node's code before the call must be side-effect free |
| N40 | 4 | Other prospects continue independently | M2-05, M4-11 | M2/M4 | M2-05, M4-11 | PLANNED | |
| N41 | 5 | Stable action ID per intended action | M2 step 4 | M2 | M2-07, M2-08 | PLANNED | |
| N42 | 5 | never blindly resend | M2 step 4 | M2 | M2-07 | PLANNED | |
| N43 | 5 | Do not claim exactly-once external guarantees until provider behavior is verified | M7 step 3 | M7 | M7-06 | UNRESOLVED | external semantics open (OI-14) |
| N44 | 6 | Early eligibility gate before expensive research | M2 step 1 | M2 | M2-01 | PLANNED | |
| N45 | 6 | newly discovered, cold, interested, qualified, negotiating, pilot, customer, opted-out | M3 step 3, decision 5 | M3 | M3-05 | PLANNED | V3.1 omits "newly discovered"; treat as the initial stage (no conflict) |
| N46 | 6 | Persistent goals: ID, prospect, desired outcome | M4 step 5 | M4 | M4-10 | PLANNED | |
| N47 | 6 | Heartbeat: DB-first checks | M4 step 5 | M4 | M4-10 | PLANNED | |
| N48 | 6 | cooldown, maximum attempts, quiet periods | decision 3 | M2 | M2-01 | RESOLVED-DEFAULT | 48 h / 3 / 7 days (docs/decisions.md) |
| N49 | 6 | rejection/contact history and global cap | — | M2 | — | MISSING | decision 3 sets per-prospect limits only; V3.1 has no global send cap and no rule for using rejection history. Proposal: owner question (a cap is a business rule; must not be invented) and, until then, hold bulk sends above the owner's stated limit |
| N50 | 6 | Feedback events: original/corrected output | M5 step 2 | M5 | M5-03 | PLANNED | |
| N51 | 6 | Dreaming: lightweight scheduled workflow | D05, decision 8 | M5 | M5-04, M5-05, M5-07 | PLANNED | |
| N52 | 6 | No self-editing acceptance tests | M5 step 3 | M5 | M5-06 | PLANNED | |
| N53 | 6 | Version-controlled shared skills/playbooks | M3 step 3 | M3 | M3-03 | PLANNED | |
| N54 | 6 | Async workers do not imply async checkpoint durability | D03, D10 | M1 | M1-09 | PLANNED | |
| N55 | 6 | Pilot builder must not access approval DB | §2, M2 step 6 | M0/M2 | M2-03 | PLANNED | the M0 runtime jail (tools/runtime_jail.sh) is the OS mechanism to reuse |
| N56 | 6 | Dashboard from actual records | §11 cut order | — | — | SUPERSEDED | dashboard optional and first to cut; audit records mandatory (V3.1 §2, §11) |
| N57 | 6 | report rule coverage exercised versus untriggered | M6 step 3 | M6 | M6-03 | PLANNED | |
| N58 | 7 | Hybrid synchronization | D15 | M2/M4 | M2-06, M4-12 | PLANNED | |
| N59 | 7 | Test cascading and previously unknown dependencies and races | D15 | M4 | M4-12 | PLANNED | |
| N60 | 8 | One open operator run per person | M1 step 2 | M1 | M1-10 | PLANNED | |
| N61 | 8 | Sim Hours retries once after timeout/network error with same key | K06 | M1 | M1-02, M1-11 | PLANNED | |
| N62 | 8 | Keep health/status responsive independently of model calls | M1 step 1 | M1 | M1-09 | PLANNED | |
| N63 | 8 | HTTPS: Standard Webhooks headers | D11 | M1/M7 | M1-08, M7-01 | PLANNED | conditional on HTTPS being used |
| N64 | 8 | transport choice open | D11, decision 9 | — | M7-01 | SUPERSEDED | by D11: relay (tutor confirmation reported by user); live check M7 |
| N65 | 8 | After stop no more world writes | M2 step 6 | M2/M7 | M2-10, M7-07 | PLANNED | |
| N66 | 9 | Business time comes from virtual_now | M1 step 4 | M1 | M1-12 | PLANNED | |
| N67 | 9 | Exact payload schemas and tick cadence not yet known | M7 step 2 | M7 | M7-03, M7-04 | UNRESOLVED | OI-14 |
| N68 | 9 | Do not invent payload fields | M1 step 4, M7 step 2 | M7 | M7-03 | PLANNED | |
| N69 | 10 | call MCP `tools/list` on `world.mcp_url` using `operator_token` | K08 | M7 | M7-02 | PLANNED | |
| N70 | 10 | Capability registry: name, description, schema/hash | M7 step 1 | M7 | M7-02 | PLANNED | |
| N71 | 10 | Build mock adapter and event-envelope validation now | M3 step 5 | M3 | M3-06 | PLANNED | notes put the mock adapter in milestone 2; V3.1 puts it in M3 (order change, not a gap) |
| N72 | 10 | Practice opening will be announced; no date supplied | — | M7 | M7-01 | UNRESOLVED | OI-13; the brief also requires a practice run before the graded one |
| N73 | 11 | Implementation milestones (proposed order) | V3.1 §3–§10 | — | — | SUPERSEDED | by V3.1 M0–M7: context/compaction moved earlier (M4 first), live integration split into M7 |
| N74 | 11 | Inspect existing repositories, assignment requirements, contract and reusable harness/router code | M0 | M0 | M0-01, M0-05 | DONE-M0 | |
| N75 | 12 | changed PID and logs prove recovery without repetition | M1 | M1 | M1-03, M1-04 | PLANNED | |
| N76 | 12 | Crash after external success before local record | M2 step 4 | M2 | M2-07 | PLANNED | |
| N77 | 12 | crash before first checkpoint; same-thread and same-prospect locking | M1 | M1 | M1-03, M1-06 | PLANNED | |
| N78 | 12 | revoked approval, opt-out before approval; no repeated notification on resume | M2 step 3 | M2 | M2-04, M2-05 | PLANNED | |
| N79 | 12 | race between validation and send | D15 | M4 | M4-12 | PLANNED | |
| N80 | 12 | budget reservation, kill switch and in-flight stop tests | M2 | M2 | M2-09, M2-10 | PLANNED | |
| N81 | 12 | token expiry, signing/replay, schema changes and malformed events | M1, M7 | M1/M7 | M1-08, M1-12, M7-01, M7-02 | DONE-M1 | Done in M1 (25 Dec): malformed, unsupported, out-of-order, no-session and after-stop events are recorded and never acted on (status ignored/deferred); requests without a matchable key are tool errors; oversize/non-JSON bodies refused. Tests: tests/m1/test_m1_09_10_12_deadlines_sessions_time.py (test_n81_*), tests/m1/test_m1_14_review_fixes.py (h9 nested tool-like data). Token expiry and schema change remain M7 |
| N82 | 12 | Router audit-mode routing-disabled test | M3-06 | M3 | M3-06 | BLOCKED | Pi 1.9.1 not installed (OI-11) |
| N83 | 12 | Record failures and limitations, not just passes | C8, §0 | all | M6-05 | PLANNED | M0 records its failures (docs/milestones.md) |
| N84 | 13 | Verify SQLite concurrency and persistent memory backend | D02 | M1 | M1-06, M1-07 | PLANNED | |
| N85 | 13 | Finalize qualified-call criteria, approval expiry/reminders, communication limits, budget allocation, dreaming frequency and improvement approval boundaries | decisions 3–8, C4 | M2–M5 | M2-01, M2-04, M5-06 | RESOLVED-DEFAULT | all approved as defaults except **budget allocation: HELD** (OI-05, C4) |
| N86 | 13 | Reconcile call-booking policy with qualified-call definition | decision 6 | M3 | M3-05 | RESOLVED-DEFAULT | booking act-and-tell only when qualified + verified availability + owner hours |
| N87 | 13 | Existing repository state not inspected in this discussion | M0 | M0 | M0-01 | DONE-M0 | inspected; corrected fact: trp2-week2-harness has no commits |
| N88 | 14 | https://docs.langchain.com/oss/python/langgraph/durable-execution | F28 | — | — | SUPERSEDED | V3.1 §14 replaced it (this URL served the persistence page); behaviour verified in installed code instead (M0-04) |
| N89 | 14 | AdhereBench; verify citation before external use | F30 | — | — | RESOLVED-DEFAULT | V3.1 keeps it as F-verified; it must be re-checked before any public claim |

## Conditions C1–C8 against the notes
| C | Notes position | Result |
|---|---|---|
| C1 keep both repos and the Week 2 endpoint | N02 says preserve the repos; the notes don't mention the endpoint | consistent; C1 is stricter. Endpoint: OI-08 |
| C2 IDs-only checkpoints, no leaks of forgotten data | the notes have no forget-from-checkpoint rule | C2 adds requirements (M4-13 to M4-16); no conflict |
| C3 models are benchmark candidates; check Gemini/NVIDIA | the notes are silent on models | no conflict; OI-06 partly done |
| C4 spend only within authorised limits | N06 "$3" budget | N06 superseded by D08 + C4 |
| C5 find run length; start early | the notes are silent | no conflict; OI-09 |
| C6 keep mandatory items, simplify | the notes allow mocks (§13) | consistent |
| C7 real harness build optional | N82 says "pilot capacity evidence" | consistent: capacity evidence comes from existing Week 2 records (docs/product-claims.yaml), not a new build |
| C8 record every milestone | N83 says record failures | consistent (docs/milestones.md) |

## Summary (counted by the test)
89 items: DONE-M0 6, DONE-M1 1, PLANNED 61, SUPERSEDED 8, RESOLVED-DEFAULT 4, RESOLVED-USER 2, UNRESOLVED 4, MISSING 2, BLOCKED 1 (computed by tests/m0/test_m0_09_notes_and_brief.py).
MISSING items need a plan addition approved by the user: N11, N39, N49, N81.
