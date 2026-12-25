# M4 local implementation and verification

M4-01 through M4-16 have local implementations and diagnostic coverage. The standard jail gate remains open. No live writes, paid calls, new packages, hosted tracing or commits. [Root causes](root-causes.md) records the investigation and subsequent review findings.

## Decisions

I-49 through I-52 are recorded in [decisions](../../docs/decisions.md). All memory scopes are run-local with no expiry. Opt-outs persist until explicit withdrawal. Opaque suppression identifiers and versions survive restorable snapshots. Forget covers the key lineage and managed source and derivative copies. Stale approved replies are held and surfaced in the local owner alert list. No automatic re-request was added.

I-53 through I-55 remain in force. Conversation and Inquiry proposals still use the existing validation, overrides and fallback. The checker retains the approved product description. Other handlers remain deterministic. Migration 006 is appended and pinned. M0 now checks generated CONTEXT and CLAIMS byte for byte, as it already did for RULES and OFFER.

## Requirement, implementation and test map

Paths below are relative to src/opdesk and tests/m4 unless another milestone is named.

| Gate | Implementation | Test and observation |
|---|---|---|
| M4-01 | context.assemble, agents/executor.View, agents/interpreter.propose, checker.check | test_context test_01 and test_01_roles_and_usage measure all roles, test provider deltas and hold overflow |
| M4-02 | compaction.extract and publish, summaries and messages in db | test_02_03_08_09 forces pressure. Cycle produced 42 smaller candidates with zero model calls for extraction |
| M4-03 | context snapshot, workflow finish, outbox gate and final verification | test_02_03_08_09 checks price, exact booking, pending workflow, approval, opt-out and denied admission after reconnect |
| M4-04 | compaction publication under BEGIN IMMEDIATE | test_04 injects a signed change between read and publish. Prior summary survives and next read sees new hours |
| M4-05 | memory.put, get, history and forget.retire | test_05_07, test_15_replacement_snapshot and M1-07 cover threads, reopening, version links and stale backup refusal |
| M4-06 | forget.apply, active_memory, pipeline and workflow cancellation | test_06_16 and test_06_16_queued_copy cover replacement lineage, source replay, caches, draft authority and current export |
| M4-07 | executor.View.require, context role and subject filters, pipeline aggregates | test_05_07 plus M3 read permission and qualification tests |
| M4-08 | compaction.publish revalidates raw inputs and commits cursor with summary | test_02_03_08_09 raises before and after commit and reconnects. Pending ID remains raw |
| M4-09 | interpreter.conversation with identical replay input | test_09_recorded_pair and test_02_03_08_09. See [measurements](m4-diagnostic.txt) |
| M4-10 | goals.tick, server.route, workflow.start, jobs.enqueue | test_goals test_10 and existing M3 clock, daily identity and exclusive qualification checks. Idle ticks still wake settled work |
| M4-11 | workflow._lock checks active peer leases. Existing worker pool, contact and pilot reservations remain authoritative | test_11, M2 contact_counts_from_admission and M3 two_threads_cannot_both_reserve_the_last_slot |
| M4-12 | registry.notify, owner_alerts, executor retrieval and outbox refresh | test_12, test_12_dependencies, test_12_claim_race. M3 same_clock_veto covers opt-out. M2 tests cover draft, wait, queue, restart and concurrent cost reservations |
| M4-13 | workflow references and FencedSaver error channel | test_13_error_and_resume, test_13_14_15 scan checkpoint rows including metadata and pending writes at failure, wait and resume |
| M4-14 | db.connect, workflow saver, forget.reconcile | test_13_14_15 checks secure deletion flags, DB and WAL bytes and both saver tables |
| M4-15 | service.Operator startup, control ledger and reconcile | test_13_14_15 restores both SQLite snapshots, removes the registry then restores it. test_15_interrupted covers both interruption points |
| M4-16 | forget.COLUMNS, scrub, jobs, agent cache and local exports | test_06_16 scans tables individually including responses, traces, errors, writes, attempts and local logs. test_06_16_queued_copy plants a real queued message |

## Measurements and cycle

[CONTEXT](../../CONTEXT.md) contains the per-role recipes, reserves and token sources. The recorded pair kept the validated price question and exact booking. Estimated input fell from 6,168 to 3,288. Total local latency rose from 4.08 to 5.61 ms. Both used a scripted free response and deterministic compression cost $0. This single comparison does not predict live latency or quality. [Cycle input ranges](context-measurements.json) and [compaction totals](compactions.json) are SQLite aggregates over trace_steps and summaries in the single local run.

[Four-week seed 0](cycle-seed-0.json) passed the existing check_cycle assertions. 115 sandbox messages, no reported violations or duplicate action keys. **0 of 5 qualified calls booked**, 10 provisionally qualified prospects and zero fully qualified. No pilot order in this run. Dedicated fixtures exercise Pilot. The 28-day goal expired. The cycle used tools.sales_cycle.build, ScriptedClient and ScriptedInterpreter. No live cadence or price was inferred.

## Verification

The host denied namespace creation for tools/netjail.sh even for python -V. Standard and runtime jail gate results are unavailable. The network-dependent installation case was excluded. Supplemental pytest runs used a temporary launcher outside the repository with the tests/conftest.py socket restrictions and root fixture, confcutdir at each suite, and no fabricated jail flags. A seccomp filter denied non-Unix socket creation in the process and children except for M1, which needs local HTTP and ran with the loopback restrictions in a temporary repository copy. These diagnostics provide test-body evidence only.

| Diagnostic suite, once each | Passed | Failed | Errors | Excluded |
|---|---:|---:|---:|---|
| M0 | 57 | 29 | 6 | 1 install |
| M1 | 102 | 0 | 0 | runtime jail separate |
| M2 | 169 | 1 | 0 | 0 |
| M3 | 277 | 1 | 0 | 1 pass-cubed case |
| M4 | 20 | 0 | 0 | 0 |

[Initial counts and failures](suite-summary.txt). The M3 pass-cubed test internally runs three cycles. To honor the one-cycle instruction, its check_cycle function ran separately once. No repeatability claim. Full diagnostics were not repeated after fixes. Targeted retests passed for M2 test_policy_change_after_check_needs_a_new_check, M3 test_m3_01_offer_is_generated_and_reproducible and M0 test_skeletons_do_not_pretend_to_be_results. M1 ran on the earlier implementation snapshot before final maintenance refinements. Later focused checks and the M4 suite exercised the revised paths.

The remaining M0 failures involve absent reference repositories, inventory and fixture prerequisites, unavailable real-value secret scan inputs, network isolation assumptions and the supplied docs/sources files conflicting with older repository checks. Those files were preserved. The standard gate and reference-environment checks remain outstanding.

## QUESTIONS

* What expiry periods should apply? I-49 leaves expiration disabled. Keep suppression while backups remain restorable.
* What are the CLI's effective window, hidden framing and observed tokenizer deltas on the live routes? The [free route listing](https://openrouter.ai/nvidia/nemotron-3.5-super-vl%3Afree/) describes 1M context. Local thresholds are provisional workload limits. No provider usage was collected in the scripted cycle.
* Which external snapshot and export systems will be used? Provisionally the restore unit is the SQLite data pair. The current control directory must remain separate. A snapshot predating a replacement is quarantined if the newer value is unavailable. Restoring the entire directory including old control data is unsupported.
* Which owner notification channel should carry holds beyond the local alerts CLI? No external notification was sent. Post-dispatch remote cancellation remains unverified.

[CLAIMS](../../CLAIMS.md) limits deletion claims to logical forget. Exact-text cleanup may overmatch shared text or miss transformed copies. Derived work for the same prospect is cancelled conservatively. Dreaming is an M5 consumer and must use filtered reads. No graded or live readiness claim.
