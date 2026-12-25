# M3 review resolution

Root causes recorded before editing production code. Line numbers refer to the reviewed tree under src/opdesk unless otherwise specified. The supplemental baseline ran tests/m3/test_review.py (25 failures, then test_changed separately, 1 failure). For the two coverage defects the failing criterion was mutation detection. Both mutants survived together (2 passed, 172 deselected). The temporary plugin pinned the runner clock to T2 and returned an empty valid followup.v1 output.

|ID|Verdict|Root cause|Failing test|Before → verified result|
|---|---|---|---|---|
|1|fixed|outbox.py:100,248 inherited mail storage drops slot and guest|test_calendar|0 guest rows → one guest row with exact JSON start and minutes|
|2|fixed|agents/handlers.py:156,251 extracts even negative timestamps and checks only hours|test_unavailable|both negative and past booked → neither negative nor past slot admitted|
|3|fixed|agents/intents.py:86 unbounded phrase in phone context|test_phone|authority present → no authority observation for rescheduling|
|4|fixed|agents/pipeline.py:145 and outbox.py:285 trust draft bit|test_snapshot, test_false_claim|0 after qualification, fabricated claim admitted → snapshot 1 after new evidence and false claim refused|
|5|fixed|agents/handlers.py:54 event identity permits duplicate slot|test_duplicate|2 rows → one booking across two inbound events|
|6|fixed|policy.py:509 ignores owner adapter override|test_override|ACT → NEVER before adapter invocation|
|7|fixed|outbox.py:251 passes A7 spec unchanged to Factory v1|test_intake|missing order → accepted order with original run, prospect and request|
|8|fixed|outbox.py:163 OR lookup lacks identity comparison|test_collision|B accepted → both identity and request conflicts refused, one provider row|
|9|fixed|server.py:126 passes wrong kind without order lookup|test_delivery|neither status nor scope proposal → customer status and third-change escalation resolved from sent Factory order|
|10|fixed|outbox.py:504 and workflow.py:263 trust stale times|test_stale|1 expired send → zero sends after expiry, backlogged approval created at T2|
|11|fixed|paths.py:29 allows market, tools/sales_cycle.py:40,132,266,353 reads private files|test_hidden|no denial → both private YAML paths denied, simulator and evaluator perform private reads|
|12|fixed|policy.py:321,420,516 lack run predicates|test_runs|prior order occupies capacity → no inherited cadence, capacity or cap, same-run cap still holds|
|13|fixed|server.py:126 no terminal status consumption after outbox.py:578|test_failed|capacity held → failed delivery update releases capacity|
|14|fixed|tools/sales_cycle.py:286 checks call before later states|test_summary|call_booked after opt-out → opted_out wins, pilot precedes booking|
|15|fixed|agents/executor.py:521 only immediate path moves stage|test_stage|negotiating → pilot move in admission transaction|
|16|fixed|agents/executor.py:507 commits marker before admission|test_crash|empty replay → replayed heartbeat produces report after crash|
|17|fixed|server.py:111 join omits sent state and respondent|test_unsent|answer stored → unsent replies and wrong sent recipient rejected, valid earlier recipient accepted|
|18|fixed|agents/inquiry.py:99 number without cap semantics|test_delay|2 → delay needs clarification|
|19|fixed|policy.py:359,370 numeric casts on withdrawn params|test_held|ValueError converting HELD → each withdrawn cadence parameter returns HOLD|
|20|fixed|registry.py:333 validation raises before audit and db.py:292 rolls back|test_rejected|no refusal trace → refusal survives rollback in trace_steps, accepted lineage unchanged|
|21|fixed|server.py:99 only lead scheduled, agents/executor.py:181 reduces due contacts to count|test_due|no follow_up → two ticks yield exactly one follow-up approval|
|22|fixed|server.py:85,131 tick-only wake and no signed change route|test_decided, test_changed|waiting, gap 48 instead of 72 → stored decision wakes waiting workflow, signed patch sets 72, unsigned event ignored|
|23|fixed|tests/m3/test_m3_08_event_loop.py:235 ends before resume|test_virtual_clock_never_moves_back_for_finish|stale clock survived → finish at 14:00 UTC, stale clock mutant fails at 12:00|
|24|fixed|tests/m3/test_m3_03_agents.py:308 vacuous all|test_m3_a1_new_specialist_by_entry_runs_through_the_shared_executor|empty handler survived → one follow_up required, empty handler mutant fails with zero|


## QUESTIONS

None outstanding for LOCAL_SIM. Live mapping remains M7 under I-19 and V3 §10 step 2, “Map actual schema to internal normalized events”. No live mapping was attempted.

## Scope and verification

- Findings 1–5 use Decision 6 and A3/A11. Calendar storage uses the sandbox's existing keyed record with the guest and a canonical slot body. Ambiguous availability goes to the owner. The policy-only R09 calculation still accepts supplied booleans as its input under M2. The outbox independently checks positive claims against observations and snapshots actual evidence under the write lock. Appointment uniqueness uses run, person and instant. An unsupported positive claim cannot execute.
- For 6 and 17 the authorized respondent is bound to the question notice. The existing positive calendar fixture now establishes qualification and drains unrelated effects. The positive inquiry fixture dispatches its question before responding. All previous assertions remain.
- For 7–9 and 13 the local adapter maps the A7 order key to the Factory order ID and uses the prospect identifier for the simulated client name. A structured spec is serialized canonically. Delivery uses the run and sent provider reference. A failed build releases capacity when its failure update is consumed. The provider database alone cannot mutate operator state.
- For 11 the operator file boundary is paths.check/runtime_open. The world driver calls simulator controls for confirmations and evaluator functions for behavior labels and violations. This does not claim OS-level isolation from arbitrary Python. OI-27 retention of opt-outs and declines is unchanged.
- For 20 refusal evidence is a redacted registry_change_refused trace, separate from accepted versions. For 21 the latest unanswered plan message drives a stable assignment, subject to existing cadence, checker and approval rules. For 22 local approval.decided references an already settled approval_id. Local owner.changed takes the existing signed patch, why, who and proof. Tests deliver both through the front door independently of the world driver. CONTRACT_KINDS and all five tools are unchanged.

## Test commands and counts

The standard commands stopped in tests/conftest.py before any test body ran. The environment lacked the required distinct network namespace. M1 and M2 final runs used /tmp/m1review-final, a copy of this workspace to isolate M1 timing evidence. No network namespace flags were set.

| Standard command | Result |
|---|---|
| `python -m pytest -q -p no:cacheprovider tests/m3` | 148 setup errors initially, 181 setup errors with initial regressions, 182 after the budget regression |
| `python -m pytest -q -p no:cacheprovider tests/m1` | 102 setup errors |
| `python -m pytest -q -p no:cacheprovider tests/m2` | 170 setup errors |

### Supplemental diagnostics outside the namespace jail

Following evidence/m3/codex-m3-report.md, temporary launchers import the original test socket restrictions and root fixture, use --confcutdir at the suite directory and run pytest with -q -p no:cacheprovider. localcheck also uses libseccomp to deny non-Unix socket creation in descendants and the parent. loopcheck allows local loopback for M1 servers. A standard jailed rerun is still required.

| Supplemental command | Result |
|---|---|
| `python /tmp/loopcheck.py tests/m3 tests/m3/test_review.py --tb=short` | 25 failed before edits |
| `python /tmp/loopcheck.py tests/m3 tests/m3/test_review.py -k changed --tb=short` | 1 failed, 25 deselected before edits |
| `python /tmp/loopcheck.py tests/m3 tests/m3 -p mut -k 'virtual_clock_never_moves_back_for_finish or new_specialist_by_entry' --tb=short` | 2 survived before, both killed after (2 failed, 179 deselected) |
| `python /tmp/localcheck.py tests/m3 tests/m3/test_review.py --tb=short` | 33 passed, then 34 with the budget case |
| `python /tmp/localcheck.py tests/m3` | 182 passed in 271.87s, including three four-week cycles |
| `NO_PROXY=127.0.0.1,localhost python /tmp/loopcheck.py tests/m1` | 102 passed in 276.71s |
| `python /tmp/localcheck.py tests/m2` | 170 passed in 24.22s |

### Intermediate regression

The first full seccomp M3 run had 180 passes and one failure. The provisional count fell from 10 to 9. The new availability check in agents/handlers.py:177 matched “cannot exceed” in a separate budget sentence. `python /tmp/localcheck.py tests/m3 tests/m3/test_review.py -k budget_limit --tb=short` reproduced the missed booking (1 failed, 33 deselected) before narrowing the match to the slot sentence.
