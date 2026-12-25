# M3 infrastructure resolution

Root causes recorded before production edits. Locations refer to the incoming tree under src/opdesk unless stated otherwise. Tests are in tests/m3/test_infra.py. The supplemental launcher reproduced all 21 inherited cases and five prompt cases. The first bad-mail fixture tried to approve two deterministic NEVER decisions, corrected before retesting the missing block.

|Item|Verdict|Root cause|Failing test or probe|Evidence after repair|
|---|---|---|---|---|
|N1|Fixed|paths.py:39–51 permits owner.key through data roots|test_key|Reserved filename denied before root shortcuts|
|12|Fixed|policy.py:328–339 scopes unresolved delivery by run|test_unresolved|Unknown and uncertain hold block across runs|
|5|Fixed|outbox.py:322–326 compares unnormalized SQLite dates|test_conflict|Compact ISO conflicts with extended|
|N8|Fixed|outbox.py:322 checks guest and exact start only|test_conflict|Same and overlapping starts blocked across guests|
|N6|Fixed|outbox.py:317–326 raises after affirmative decision without trace|test_booking_trace|Refusal reason persisted|
|9|Fixed|server.py:177–181 discards update before local send confirmation|test_early_update[testing]|Scope escalation after lookup|
|13|Fixed|outbox.py:653–659 promotes reservation after failure event was dropped|test_early_update[failed]|Failed pilot releases capacity|
|10|Fixed|outbox.py:574–585 checks stop and pause only after claim, agents/executor.py:408 uses pre-check clock|test_claim_clock, test_checker_clock|Expired send blocked and approval dated at advanced clock|
|N5|Fixed|server.py:138–147,185–188 writes outside job and session fence|test_cancelled_change|No lineage after stop|
|17|Fixed|server.py:158–166 validates sent state at processing only|test_reply_before_dispatch|Backlogged reply rejected|
|19|Fixed|registry.py:249–252 accepts unrepresentable durations|test_overflow|Both cadence changes refused|
|20|Fixed|registry.py:325–339 validates metadata outside trace handler|test_blank_reason|Refusal survives rollback|
|14|Fixed|tools/sales_cycle.py:282–294 uses historical flags and sends|test_summary_current|Withdrawal and failure reflected|
|N2|Fixed|outbox.py:403–405 uses admission day|test_daily_identity|Report retains Monday|
|N3|Fixed|server.py:96–114 treats even held work as assigned forever|test_pause_due|Approval after resume|
|N4|Fixed|agents/handlers.py:357–360 inherits plan basis|test_status_not_outreach|No follow-up on delivery status|
|C1|Fixed|checker.py:143–154 omits registry description|test_cycle_prompt, test_bad_mail|Inspect actual prompt and replay pass and four failures|
|Breaks|Fixed|tools/break_check.py:274–280 assumes old adjacency and unscoped capacity SQL|Both substitution counts zero|See mutation results below|

Additional failing probes before extending N1 and N8

- test_owner_key_hardlink exposed a second name for the same inode at paths.py:36–51. Resolving symlinks alone misses hard links.
- test_slot_filled_during_wait reached workflow.py:302–305 with one correctly refused booking but no owner escalation. The workflow only logged admission failure. A calendar conflict needs the existing owner handoff path so the team has a next step without inventing another slot.

Both additional probes passed after repair. The reverse product selection test also passed. It checks that the second product receives its own description.

## Scope and choices

- Calendar intervals are half-open and run-local. The reservation stores UTC, while the signed envelope and provider body retain the requested spelling. Uncertain outcomes keep their slot. A blocked agent workflow starts a stable conversation-agent handoff through the checker and policy gate.
- Early delivery events wait as durable held jobs keyed to the order action. Successful finish or reconciliation wakes them transactionally. Failure updates and owner changes require a current event lease and open session under the write lock.
- The final dispatch transaction rechecks the gate if virtual time advanced after claim. It replaces the contact occurrence using the updated time and decision. The provider call remains outside the database lock. Reply routing checks both the virtual dispatch time and whether local send confirmation preceded inbox receipt.
- A report carries its UTC day in its signed envelope's source references. A completed follow-up hold permits a new workflow attempt with the same action identity. Pilot notices carry owner basis and historical pilot metadata also excludes them from the plan scan.
- C1 exercises a real first-contact workflow built by tools/sales_cycle.py. A recording client captures the exact production prompt. The four negative cases use the experiment's template edits and scripted fail verdicts with representative reasons. This checks prompt contents and enforcement offline. It does not measure live model accuracy.
- Language findings 2, 3, 18 and N7 remain outside scope. No intent classifier changes, external calls or commits.

## QUESTIONS

No blocking product decisions. The calendar policy here covers the single owner's reservations within a run. Cross-run message uncertainty follows I-41 independently of run-local cadence and capacity.

## Mutation results

In separate temporary copies, each restored M3 substitution matched once. The supplemental launcher ran tests/m3/test_m3_06_delivery.py with -k d1. Removing admission reservation caused six failures. Omitting reservations from capacity caused three failures and three passes. Both mutations failed the second-order and concurrent-reservation checks. All M3 break patterns matched exactly once. The unrelated M1 saved-input patterns still have two and zero matches respectively and were left outside this task.

## Supplemental suites outside the namespace jail

Temporary launchers imported tests/conftest.py for the socket restrictions, unit-test mode and root fixture. Pytest used -q -p no:cacheprovider and --confcutdir at each suite directory. Localcheck added an inherited seccomp restriction on non-Unix socket creation. Loopcheck allowed local loopback for M1 in a workspace copy to isolate timing files. No namespace flags were asserted. These are supplemental results pending the normal jailed run.

|Supplemental command|Result|
|---|---|
|`NO_PROXY=127.0.0.1,localhost python /tmp/loopcheck.py tests/m1`|102 passed in 265.69 s|
|`python /tmp/localcheck.py tests/m2`|170 passed in 21.37 s|
|`python /tmp/localcheck.py tests/m3`|211 passed in 263.81 s, including 29 infrastructure cases|

All 483 tests passed. Each suite ran once. The single existing four-week test ran its three built-in simulations and verified identical digests. No standalone cycle ran. The M1 fake relay logged a broken pipe while responding to a disconnected local client. Its tests passed. M1 used a copy made before the final M2/M3 contact occurrence and legacy pilot metadata refinements. Both later suites used the final tree.
