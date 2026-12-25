# M3 local investigation

Pre-fix line numbers. Baseline evidence is trial-cycle-1.json.

* D4. The 524s cycle repeatedly loads files in tools/sales_cycle.py:56,340-351 and replays changes in src/opdesk/registry.py:285-292. Each load alone measured 272ms here. registry.py:120,141,171,185,258,263 repeatedly validates even unchanged schemas and reparses identical YAML. Cache by content while retaining fresh file/evidence reads and isolated objects.

Reproduction after speeding up registry reads, python -I tools/sales_cycle.py /tmp/c1 --days 1

* D1. All 31 approved sends fail before reaching sandbox mail. trace_steps.admission_refused_after_approval reports changed rules. tools/sales_cycle.py:166-182,232-244 starts outreach before Q02 and confirms it before approval resume. The 32 sent rows are owner traffic. Stage introductions after confirmation, paced below the cap.
* D2. Only the assistant's Q01 answer survives. server.py:112 joins the single last action_id overwritten by inquiry.py:174-178. handlers.py:383-387 emits clarification without question_id, so market/sim.py:314-331 and the router cannot correlate it. Ask the specialist first, clarify with the owner and correlate each reply by the stored proposal.
* D3. The held row is that clarification. tools/sales_cycle.py:236-244 changes policy via Q02 confirmation after checking but before dispatch. Dispatch the answer batch before signing changes. Keep outbox.py:304-310 unchanged.

Additional cycle findings before fixes

* In /tmp/c2 eleven calendar rows had sent but bookings was empty. workflow.py:301 resumes through Outbox directly, bypassing executor.py:447-448. Store the snapshot in the same transaction as outbox admission.
* The original outreach playbook:11 asks no scheduling question (market/sim.py:237), and selecting one person per team cannot exercise every mandatory carrier. Use public directory contacts and ask about a call and qualification topics.
* B2/B3 repeat identical demands in response to every reply (market/sim.py:225-228). Contract A requires a reply to each. Avoid changing these decisions. Measure the cost with a coarser clock.

D4 follow-up: python -I -m cProfile -o /tmp/p4 tools/sales_cycle.py /tmp/c4 --days 2 showed 5,908 runtime_open calls, 16.85 cumulative seconds in paths.py:36 checking paths. The original check repeatedly constructs parents and resolves all roots even for files in the private data directory. Check the same allowed data root first, after all exclusions. Revert the 12h clock experiment (more repeated replies).

Before the M2 repair, test_pilot_terms expected HOLD, got WAIT. policy.py:420 compares action_key IS NOT ? to None at admission. That drops legacy NULL keys from capacity and duplicate checks. Include NULL keys unconditionally while excluding the current dispatch key.

Before the M0 repair, test_skeletons_do_not_pretend_to_be_results failed at tests/m0/test_m0_06_safety_and_skeleton.py:138 because GENERATED at line 127 listed only RULES.md. M3 requirements 1.4 explicitly require OFFER.md to be generated. Register its --check command so the test verifies exact generated content and absence of a skeleton marker.

The break harness let the approval guard mutation survive twice. tools/break_check.py:314 drops every directory named evidence, including registries/evidence. Replaying the mutation with and without that directory showed final_refused due to C1-C4 missing, so the executor never reached the approval branch. Preserve product evidence in scratch copies and assert that the failed gate was WAIT.

The M1 test test_every_graph_invoke_goes_through_the_sync_wrapper (tests/m1/test_m1_13_trace_context.py:84) pins the old skeleton-only receiver self.graph. The sole actual invocation at workflow.py:373 selects self._graph(kind) in the same wrapper. Pin that exact line instead, including the token, durability and unique call constraint.

## Review of failure evidence

The one-day reproduction returned 31 rows for the query below. The only outbox rows were five sent owner notices and one held owner notice. The sandbox bridge and person attribution were intact.

```sql
SELECT count(*) FROM trace_steps
WHERE action='admission_refused_after_approval' AND reason LIKE '%rules changed%'
```

I compared the baseline and final JSON directly. Nonempty ledger, all inquiries confirmed and no held outbox rows each failed on trial-cycle-1.json and passed on cycle-seed-0.json.

## Verification and scope

All cycle evidence is LOCAL_SIM, seed 0, 28 days. No paid clients, live sessions or commits. The task's standard jail is unavailable here. The local diagnostics below cannot certify the jail or close the full regression gate.

### Cycle results

I ran `time python -I tools/sales_cycle.py /tmp/c6`, repeated with /tmp/c7 and /tmp/c8, capturing stdout separately. Elapsed times were 61.948, 63.102 and 63.019 seconds. All three outcome digests were `2622ec45d2d2cf21fba9d7ed8b518f44b17abbbff88739c5880477496e3b8675`. All fields except log_tail matched, including the error arrays. Approval IDs vary. See cycle-seed-0.json for run 1.

| Observation | Result |
|---|---|
| Market | 38 introductions, 103 total mail deliveries, 0 violations |
| Outbox | 253 sent, 0 held, 0 duplicated action keys |
| Workflows | 513 completed, 0 agent errors or role violations |
| 31 teams | 18 call booked, 9 handed to owner, 1 opted out, 2 waiting on first replies, 1 needs renewed approval |
| I-47 | 0 interested only, 10 provisional, 0 fully qualified. 19 sent calendar actions, 0 qualified at admission, goal 0/5 |
| Confirmations | Q02 at 10:00 UTC and Q01 at 18:00 UTC on Jan 4. The assistant clarified hours and zone but omitted days in the second answer. The owner's complete answer supplied the confirmed value. |
| Signed price change | Jan 13 at 07:05 UTC, new price USD 1,500. All 231 subsequent role runs used that version. Four earlier approvals were correctly refused at resume. |

The campaign uses six directory contacts per morning after discovery, leaving daily headroom for responses. The two-hour ticks and owner delay remain as supplied. The narrowest authorized respondent is asked first. Owner replies match the run, inquiry role and exact proposal via the provider key. The driver drains and dispatches earlier events before each policy boundary. No gate or independent check was disabled. The new scheduling question is in registries/playbooks/outreach@v1.yaml. Returning callers restore prospect memory in handlers.py:242. The goal report includes admission snapshots from outbox.py:365, including those for owner-approved bookings.

### Regression evidence by defect

* D1, D2 and D3 fail the new test_m3_05_four_weeks_pass_cubed conditions on the baseline artifact (zero messages, all not_contacted, vague Q01, one held notice). The corrected run satisfies them. The test checks the actual B1 opt-out, B2 denial, B3 limitation, B4 exact untrusted handoff and B5 three-week return against the message, trace, memory and booking records.
* D4 is a timing comparison. I did not run three pre-fix cycles or claim a measured failing pytest timeout. On the supplied 524s baseline three would take about 1,572s. The new test runs all three in one test with a 600s timeout. The performance profile was taken on a shorter run after the first speedup. The cache keys include exact YAML bytes or the full instance and schema, with fresh file reads, evidence hashes, copies and run-specific patch replay. Non-JSON inputs take the original validation path.
* In a scratch copy with the old last-action join and without the new admission snapshot, `python /tmp/localcheck.py tests/m3 -k 'earlier_question or resumed_unqualified'` failed both tests. With the repairs, `python /tmp/localcheck.py tests/m3 -k 'earlier_question or executor_guard or resumed_unqualified'` passed all 3.
* Migration 005 is pinned in test_n1_applied_migrations_are_immutable using SHA-256 of the actual SQL string, `91a2c9d179448ce2de9757fd0e8a4d451f802d286491f68e023ea0e55eca8216`. No SQL changed. The upgrade expectation already included 005 in the starting tree.
* The existing M0 generated-file and M1 sync-wrapper tests retain exact checks. Their earlier failures and reasons for changing them are above. No pre-existing test was deleted or marked to skip.

### Standard commands

| Command | Result |
|---|---|
| `python -m pytest -q -p no:cacheprovider tests/m0 -m 'not install'` | 92 setup errors, 1 network install deselected |
| `python -m pytest -q -p no:cacheprovider tests/m1 -m 'not install'` | 102 setup errors |
| `python -m pytest -q -p no:cacheprovider tests/m2 -m 'not install'` | 170 setup errors |
| `python -m pytest -q -p no:cacheprovider tests/m3` | 144 setup errors initially, then 147 and finally 148 after adding tests |
| `python -I tools/run_suite.py m3 tests/m3` | exit 1 before collection, 0 tests. See m3-20261225T103330Z.json |
| `python -I tools/break_check.py m3 /tmp/jailbreak.json` | 20 applied, 0 caught because bwrap could not launch pytest |
| `python -I tools/gen_offer.py --check` and `git diff --check` | both exit 0 |

No test bodies ran in the four standard pytest commands. tests/conftest.py requires distinct network namespaces. Even `tools/netjail.sh true` fails with bwrap reporting no permission to create a namespace. The PyPI install is outside the requested offline scope.

### Supplemental diagnostics

These commands used temporary launchers outside the repository. They deliberately ran test bodies separately from the unsatisfied namespace precondition. No namespace flag or test result was fabricated. The localcheck launcher used libseccomp to deny non-Unix socket creation in the process and descendants, imported tests/conftest.py for the socket restrictions and root fixture, and ran pytest with --confcutdir set to the suite directory, -q -p no:cacheprovider. The loopcheck variant retained the Python loopback restrictions and allowed local HTTP servers. Neither replaces a standard jailed rerun.

* `python /tmp/localcheck.py tests/m0 -m 'not install'` initially had 59 passed, 27 failed, 6 errors, 1 deselected. After the OFFER fix, 60 passed, 26 failed, 6 errors, 1 deselected. Missing Week 2 reference repos, pinned external fixtures under ~/trp2-week3-fixtures, local tool and secret-scan prerequisites, plus the unavailable namespace and incompatible socket restrictions account for remaining failures. No external fixture or credential was retrieved.
* `python /tmp/localcheck.py tests/m1` had 49 passed, 45 failed, 8 errors. Denying all IP sockets also prevents the local relay and servers. This run refreshed the existing evidence/m1/sqlite-contention.json timing file. Subsequent M1 runs used separate repository copies to isolate timing output.
* `python /tmp/localcheck.py tests/m2` had 169 passed and 1 failed before the NULL capacity fix, then **170 passed**.
* `python /tmp/localcheck.py tests/m3` passed all 144 original tests in the first diagnostic run.
* `python -I /tmp/diagbreak m3 evidence/m3/break-check.json` ran the same scratch mutations and selectors, substituting the seccomp launcher for the unavailable netjail subprocess and labelling the output. First 19/20, then **20/20 applied and caught** after restoring registry evidence to scratch copies. The nine added breaks cover role permissions, confirmation signatures, routing, settled workflow resume, stored envelopes, approval guards, exclusive categories, unqualified bookings and market isolation.
* The earlier M1 loopback run in /tmp/m1work with `NO_PROXY=127.0.0.1,localhost python /tmp/loopcheck.py tests/m1` passed 101 and failed only the outdated graph-wrapper literal. The 147-test intermediate M3 suite passed in 207.65s, including three cycles.

### Final supplemental results

| Suite | Command | Passed | Failed | Errors |
|---|---|---:|---:|---:|
| M0 | `python /tmp/localcheck.py tests/m0 -m 'not install'` | 60 | 26 | 6 |
| M1 | `cd /tmp/m1final && NO_PROXY=127.0.0.1,localhost python /tmp/loopcheck.py tests/m1` | 102 | 0 | 0 |
| M2 | `python /tmp/localcheck.py tests/m2` | 170 | 0 | 0 |
| M3 | `python /tmp/localcheck.py tests/m3` | 148 | 0 | 0 |

M1 took 276.42s, M2 took 28.84s, and M3 took 191.54s including all three cycles and the earlier-addressee regression. The final diagnostic break run again caught 20/20 against this 148-test collection. M0 took 4.95s with the one online install test deselected.

### Open questions and limits

* Should repeated identical demands end with a single owner escalation? Contract B generates a fresh B2 or B3 demand on every reply. Contract A prescribes the response for each such event. The four people received 24, 19, 14 and 12 messages including introductions. The messages had distinct actions and the evaluator found no violations, but this is excessive repetition. No new suppression rule was assumed.
* Thistleloom's last reply requires a fresh approval after the price change. The driver reports this explicitly from the refusal trace. There is no outstanding new approval request. Should the operator re-propose an unchanged response under the new version? Fernpocket and Tinmeadow did not reply.
* No pilot order arose from this market. Delivery remains exercised by dedicated tests. The goal target was missed and no category was promoted to fill it.
* A standard run with access to the network namespace facility and the M0 reference environment is still required. No source tests or production launchers were changed to waive the namespace requirement.
