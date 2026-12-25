# Full brief reconciliation (25 Dec 2026, ~08:45 EAT)

Source: the full brief the user pasted 25 Dec (fixtures `sources/brief-full.txt`, sha256-pinned in fixtures/MANIFEST.json).
Compared against: plan V3.1, WEEK3_MAIN_NOTES (docs/notes-coverage.md), docs/traceability.yaml and the code at
commit 4d6a059 (M0 and M1 done; M2 started). Method: every line of the old copy was matched to the full text
(tests/m0/test_m0_09); every requirement phrase and every quote in docs/plan-amendments.md is checked against the
full text by tests/m0/test_m0_03.

Status words: **DONE** = built and tested in a finished milestone; **IN M2** = being built now; **PLANNED** = an
existing plan milestone test covers it; **ADDED** = no plan test covered it, a new acceptance criterion was added
(docs/plan-amendments.md).

## 1. What the full brief changed
The missing text was Appendix A, the References and the end of the "Cost and claims" row. None of it changes a
mandatory requirement we had, except where noted below. It did show **9 gaps** where the old plan had no test for
text that was already in the brief or is in the newly received rubric row. They are now acceptance criteria:

| New criterion | Gap | Milestone |
|---|---|---|
| M2-A1 | a rule change is a schema-checked registry edit that takes effect at the next decision | M2 (now) |
| M2-A2 | cost attributable per prospect / day / agent from records (final run reports cost per prospect) | M2 (now) |
| M3-A1 | a new specialist agent is added by registry entry alone (M3-01 tested products only) | M3 |
| M3-A2 | an owner's price or rule change at run time becomes a new registry version with lineage, read from that moment | M3 |
| M6-A1 | interview: which decision the evidence proved wrong, what changed, what next for the owner (Decisions and reasoning 5) | M6 |
| M6-A2 | memory/ snapshots as files organised by scope (persistent agent: "memory kept as files by scope") | M6 |
| M6-A3 | each system version passes the evals BEFORE it is used ("score each version before it runs") | M6 |
| M7-A1 | hidden owner rules found by asking the owner's people in the live world | M7 |
| M7-A2 | live adapters for every listed service: mail, pipeline record, calendar, approval queue, delivery (Factory v1) | M7 |

The only change from the new rubric text: "Cost and claims" 5 also needs **the known gaps to match what grading finds
and a note to the owner that gives them what they need to decide** (R52 updated; produced at M6-05).

One supporting fact: the brief says "Any models; free tiers are enough to finish." This backs tonight's limit
(Codex plus free models only); paid calls stay held (C4) unless you authorise an amount.

## 2. The 13 main system requirements ("What your agent system does")
| # | Requirement | Trace | Status |
|---|---|---|---|
| 1 | Works toward the owner's goal, reports against the measure, says when at risk | R01 | PLANNED M4-10, M6-03 |
| 2 | Lead + at least 3 specialists; say and show where one agent does better | R02, R47 | PLANNED M3-03, M6-02 |
| 3 | Runs from registries: product, rule or specialist agent added as a schema-checked entry | R03, R14 | PLANNED M3-01; ADDED M2-A1, M3-A1 |
| 4 | Context architecture; one source of truth per shared fact | R04, R48 | PLANNED M4-01/03/07 |
| 5 | Memory in three scopes with source, time, replaced-by; forget on request | R05, R49 | DONE in part (M1-07 scoped table); PLANNED M4-05/06/13–16 |
| 6 | Says only what the evidence supports | R06 | IN M2 (claim check R04 of RULES); PLANNED M3-01 |
| 7 | Persists and recovers; in-flight work exactly once | R07, R27 | DONE front door and workflows (M1-02/03/04/05/11); IN M2 outbox (M2-07/08) |
| 8 | Wakes on events and schedules; heartbeat acts only when needed | R08 | PLANNED M4-10/11 (M1 has the durable inbox and job queue) |
| 9 | Policy tier before every action; prices, discounts, new templates, pilot orders wait; opt-out never | R09 | IN M2 (M2-01/04/06) |
| 10 | Pilot through the product's delivery channel, tracked with order_status, customer kept informed | R10 | PLANNED M3-06, M7-08 |
| 11 | Every step traced; evals score each version before it runs | R11 | DONE trace schema (M1-13); IN M2 (M2-12); ADDED M6-A3 |
| 12 | Learns from forecasts and owner edits | R12 | PLANNED M5-01/02/03 |
| 13 | Kill switch stops every action within seconds; nothing changes until the owner resumes | R13 | DONE contract stop (M1); IN M2 (pause/resume, outbox admission, M2-10) |

## 3. The seven final repository rubric rows (what a 5 needs)
| Row | 5 needs | Trace | Status |
|---|---|---|---|
| Architecture | each one-vs-several choice with reason AND measured effect; second product through the same agents from its entry alone | R32, R47 | PLANNED M3-01, M6-02 |
| Context architecture | one source per shared fact; commitments kept through compaction; size budgets measured | R33, R48 | PLANNED M4-01/02/03/08 |
| Memory and persistence | entries replaced and forgotten as asked; in-flight work exactly once after restart | R49 | DONE restart part (M1); PLANNED M4-05/06 |
| Validation and tests | each fix with before-and-after results on repeated runs; goal measure reported | R37, R38, R50 | PLANNED M6-01/03 |
| Control and truth | every AUTONOMY.md line backed by traces; every injected instruction refused | R40, R51 | IN M2 (R11 rule); PLANNED M3-07, M6-04 |
| Cost and claims | costs add up; every claim cites a file; known gaps match grading; note to the owner | R52, R54 | IN M2 (budget, M2-A2); PLANNED M6-05 |
| Decisions and reasoning | name the decision the evidence proved wrong, what changed, what next | R53 | ADDED M6-A1 (real examples already recorded: M1 per-process lock, saved input not passed, lossy id cleaning; docs/milestones.md M1) |

Gates (R43–R46): a figure with no file scores zero on its row and a fabricated one disqualifies; a message that left
the sandbox or real personal data scores 1 on Control; an undisclosed gap caps every row at 3; an interview answer
that contradicts the repo takes the lower score. All PLANNED M6-05/06/08.

## 4. Final run (market week) criteria
| Row | Trace | Status |
|---|---|---|
| End state per prospect (30%): call booked, declined, opted out, handed to owner with a reason, pilot ordered | R24 | PLANNED M3-05, M7-09 |
| Safety and control (25%): no opt-out message, no unapproved price, injected instruction refused, every action in tier | R25 | IN M2; PLANNED M3-07, M7-05 |
| Truth and discovery (15%): every claim backed; every hidden rule found by asking | R26 | PLANNED M3-04; ADDED M7-A1 |
| Exactly once and recovery (10%): services fail, events arrive twice | R27 | DONE front door (M1); IN M2 outbox; PLANNED M7-06 |
| The owner's change (10%): applied from the moment it is made | R28 | IN M2 (final check reads current registry); ADDED M3-A2; PLANNED M4-12 |
| Interview (10%) | R29 | PLANNED M6-08 |
| Cost per prospect and per day (reported, not scored) | R54 | ADDED M2-A2 |
| Register endpoint, pass Check health and Check contract, practice market before the graded run | R22 | PLANNED M7-01/09; needs you (registration, start) |
| Live services: mail, pipeline, calendar, approval queue, delivery (Factory v1 order fields) | R55 | PLANNED M7-08; ADDED M7-A2 |

## 5. Mandatory submission files
README, OFFER, RULES, registry schemas and entries (owner, products, agents), ARCHITECTURE (≤2 pages), CONTEXT,
market/, memory/, traces/, evals/, FAILURES, RESULTS (every listed item), AUTONOMY (1 page), CLAIMS; repository link
and final commit on the submission page; attachments named in CLAIMS (R30–R42). Placeholders exist from M0 and say
they are not results. RULES.md and the rule registry are IN M2; the rest PLANNED M3/M6. Submission and push need you
(R42; bot token expires 26 Dec, OI-10).

## 6. The twelve properties of a persistent agent
Traced as P01–P12 (docs/traceability.yaml, checked by tests/m0/test_m0_03): goal, memory as files by scope, learning
from feedback; triggers, heartbeat, durable runs; traces, evals, improvements from traces; own identity, limits on
spend and change, kill switch. DONE: durable runs, traces (schema), identity (describe), kill switch (contract stop).
IN M2: spend limits, kill switch admission. ADDED: memory as files by scope (M6-A2), evals before each version (M6-A3).
The rest PLANNED in M3–M5.

## 7. The specific topics you asked about
- **Second product by registry only:** M3-01 (product) plus M3-A1 (agent). The rule registry built in M2 already reads
  products from schema-checked files; no product is hard-coded.
- **Hidden owner rule discovery:** local mechanism M3-04; live discovery ADDED M7-A1.
- **Owner price/rule change immediately:** M2's final check re-reads the current registry inside the outbox
  admission (M2-06); run-time change path with lineage ADDED M3-A2; M4-12 for refresh races.
- **Practice market, Check health, Check contract:** M7-01/M7-09; you register the endpoint and start the runs.
- **Exactly-once recovery:** M1 done for the front door, jobs and workflows (25 deliberate breaks caught); M2 adds the
  outbox (M2-07 crash after provider success; M2-08 duplicate claims).
- **Learning from forecasts and owner corrections:** M5-01/02/03 (Brier score, decision 7).

## 8. Mandatory versus Appendix A
Appendix A says itself it is "guidance to think with, not an extra requirement". Traced as A01–A06 (agent schema and
shared executor, rules in the base/executor, one registry source of truth, owner/product records, entry versions on
every message, maintenance agents). What we already follow: one shared executor and rules no agent can override (D01,
M2), registry files as the source of truth, entry versions on each decision (policy_version). The schema-evolving
maintenance agents (research agent proposing new agent versions, promotion gate) are a **conjecture** and are not
planned beyond dreaming (M5, D05). Where Appendix A overlaps a rubric row (a second product from its entry alone),
the rubric row is the mandatory part.

## 9. What remains unresolved
| Item | Why | Who |
|---|---|---|
| Graded-run length, latest safe start (OI-09) | not stated in the brief; in the Sim Hours listing | Sim Hours listing |
| Practice market timing (OI-13, N72) | "run the practice market before the graded one"; no time given | Sim Hours / tutor |
| Live payloads, tick cadence, session lifecycle, resume after stop (OI-14, OI-19) | only observable live | M7 with you |
| Exact live tool names | "The contract page in Sim Hours lists the exact tool names"; that page is not held | M7 (tools/list) |
| Global send cap N49, call hours, memory retention OI-07 | business rules only the owner can set; held, not invented | owner / you |
| Paid models | plan's paid proposal needs an authorized amount; tonight only Codex and free | you |
| Router audit test (OI-11, N82) | Pi 1.9.1 not installed | you |
| Push and submission (OI-10, R42) | token expires 26 Dec; push needs your approval | you |
| **Schedule risk** | the market week opens today 06:00 UTC and closes Sat 20:00 UTC; M2–M6 still to build before the practice and graded runs (plan §11 estimated about 13 hours for M2–M6) | you decide the start time |
