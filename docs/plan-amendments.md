# Plan amendments from the full brief (25 Dec 2026)

The approved plan (plan-v3.1.md, a hash-pinned course file outside the repo) is not edited. These acceptance criteria
are ADDED to its milestones because the full brief (fixtures `sources/brief-full.txt`, received 25 Dec ~08:30 EAT)
asks for something no existing plan test checks. Each one quotes the brief text it comes from. They are mandatory
unless marked otherwise; Appendix A ideas are guidance only and are traced separately (traceability.yaml A01–A06).
tests/m0/test_m0_03_traceability.py accepts these IDs as real tests, alongside the plan's own.

| ID | Milestone | Pass criterion | Brief text it comes from |
|---|---|---|---|
| M2-A1 | M2 | A rule change is an edit to the rule registry entry, checked against its schema; it yields a new policy version that the very next decision uses; an invalid rule file is refused and nothing runs on it. | "Adding a product, changing a rule or adding a specialist agent is a change to an entry, checked against its schema, not a change to the code." |
| M2-A2 | M2 | Every cost record (budget reservation, model call trace) carries run, prospect (when there is one), agent and virtual day, AND a cost class: actual (provider-reported charge), free (verified $0 route), subscription (covered by the existing Codex allowance), estimated (labelled, with its method) or unknown. No dollar amount is invented; unknown stays unknown and stays reserved (user clarification 5). | "Cost per prospect and per day is reported with the grade and not scored." and RESULTS.md "cost per simulated day and per agent" |
| M3-A1 | M3 | A new specialist agent is added by a schema-checked agent registry entry alone and runs through the shared executor with no code change; an entry that fails its schema is never loaded. | "adding a specialist agent is a change to an entry, checked against its schema" |
| M3-A2 | M3 | An owner's price or rule change that arrives at run time becomes a new registry version with lineage (who, when, why); from that moment it is the only value any agent or check reads; earlier versions are kept for traces. Tested with actions at every stage when the change lands: drafted, awaiting approval, queued in the outbox, and being resumed after a restart; none may use the stale price or rule (user clarification 1). | "The owner's change (10%) ... 5: the change applied from the moment the owner made it." |
| M6-A1 | M6 | The interview sheet (M6-08) names, with evidence files, which design decision the evidence proved wrong, what was changed, and what we would do next for the owner. | "Decisions and reasoning ... 5: as 3, and you can say which decision the evidence proved wrong, what you changed, and what you would do next for the owner." |
| M6-A2 | M6 | memory/ week snapshots are files organised by scope (prospect / system / business), GENERATED from the one authoritative store (the SQLite memory records); the files are an export, never read back as a source, so there is no second source of truth; each entry shows source, time, replaced-by and forgotten status (user clarification 2). | Terms: persistent agent "memory kept as files by scope"; "memory/: memory as it stood at the end of each simulated week" |
| M6-A3 | M6 | Evaluation is enforced in code before a version is activated: a version (commit plus registry versions) becomes active only through a promotion step that requires a stored passing eval result for that exact version; failed or missing results refuse promotion; the previous active version can be restored by a recorded rollback; tested, not only documented (user clarification 3). | "Evals built from traces, rules and failures score each version before it runs." |
| M7-A1 | M7 | Hidden owner rules in the live world: before acting where the owner's brief is silent, the agent asks the owner's people through the world's channel; each answer is stored with its source and becomes an owner-confirmed rule version. The SAME mechanism is implemented and tested in the local market in M3 (M3-04); M7 only verifies it live (user clarification 4). | "The owner's people know rules the brief leaves out." and "Truth and discovery ... every hidden rule found" |
| M7-A2 | M7 | The live adapters cover every market service the brief lists: mail, pipeline record, calendar, the owner's approval queue, and the delivery service with Factory contract v1 order fields; an unmapped service is held, not guessed. | "The services your agent works through: mail, a pipeline record, a calendar for calls, the owner's approval queue, and a delivery service that takes pilot orders with the order fields of Factory contract v1." |

## User clarifications accepted with these criteria (25 Dec 2026, ~09:00 EAT)
1. M3-A2 covers changes landing on drafted, awaiting-approval, queued and restart-resumed actions.
2. M6-A2 files are generated from the authoritative memory store; no second source of truth.
3. M6-A3 is enforced in code: promotion only with a passing stored eval; controlled rollback.
4. Hidden owner rule discovery is built and tested locally in M3; M7 verifies it live.
5. Cost classes: actual, free, subscription-covered, estimated, unknown. No invented dollar amounts.
6. Models: free providers and the existing Codex subscription allowance; Codex used as a real agent for important,
   difficult responsibilities where it is supported (it runs text-in/text-out here, OI-20).
7. Investigate the missing Pi dependency and the router audit test without modifying the Week 1 repository and
   without advertising unverified capabilities.
8. Unresolved owner parameters stay configurable; a missing value never yields an unrestricted action (it holds or
   waits) and is never replaced by an invented permanent rule.
9. When the assignment opens: establish graded-run duration, practice availability, latest safe start and exact
   contract requirements (read-only). The graded run is never started without the user's approval.
10. The consolidated report carries the final M1 evidence.
11. Continue M2 onward under the approved protocol; test each milestone thoroughly before advancing; no scope creep.
