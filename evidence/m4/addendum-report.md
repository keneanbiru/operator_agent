# M4 addendum

## Root causes recorded before changes

* G1. The executor sets processed after admission attempts, even on checker holds. Workflow completion and event routing independently finish jobs without checking delivery.
* G2. Ticks scan outbound contact history only. Stable start jobs cannot be inserted again once failed.
* G3/G5. OpenRouter conflates empty and length, the context ceiling disallows a larger checker reserve, and malformed proposals skip directly to fallback. Existing fixtures omit provider finish reasons.
* G4. Lock tests exercise different prospects without an actual blocked model call.
* G6. Assembly already includes history despite the prompt template. Early text after character 96 disappears from excerpts. Sent quotes share the current action list. No stress or authority tests establish the boundaries.
* G7. Existing claims predate this coverage.

## Tests, fixes and evidence

The [initial diagnostic](addendum-before.txt) ran the first 37 cases before implementation. It had 31 failures and six passes. Four passes were the expected length fallback at the interpreter cap. The other two were long input and commitment pressure. The missing table caused several failures before assertions could reach the job state. Later tests cover recovery and schema edge cases separately.

The test names below refer to [test_addendum.py](../../tests/m4/test_addendum.py). The [final M4 log](addendum-m4.txt) includes replay call limits and results.

| Gap | Root cause | Test | Fix | Evidence |
|---|---|---|---|---|
| G1 | Interpreting or admitting an action marked mail processed without a confirmed result | test_checker_hold, test_delivery, test_parallel | Migration 007 adds a constrained run/event key. Executor and inbound.py record declines, opt-outs and local owner alerts. jobs.finish parks the routing and workflow jobs. Outbox confirmation or reconciliation records delivery and closes parked jobs in the same transaction. | Timeout and uncertain each produced one alert and no outbound action. A pending quote had no done jobs. After sandbox dispatch both jobs were done with one reply_sent. |
| G2 | Follow-up scans missed lost inbound jobs and terminal start keys prevented rescheduling | test_hold_and_recovery, test_lost_workflow_job, test_recovery_after_completion, test_recovery_exhaustion, test_outbox_backfill | Each tick checks accepted prospect mail in its run under the event lease. It checks active jobs, approval waits, suppression, dispositions and existing delivery first. Stable recovery keys distinguish routing from workflow execution. Exhausted recovery hands off. | Repeated ticks recovered a missing job, a failed workflow job and a legacy completion. A sent reply was backfilled without requeue. |
| G3 | Provider error classification lost the retry decision and the old checker reserve blocked growth | test_replay, test_wrong_setting_shape, M2 free_client failures, M3 test_provider | checker.py copies the free client for length. Both interpreters and the checker reassemble, reserve, settle and trace each attempt. Malformed free answers get one fixed validation note. The second attempt has no further retry. | A checker length stop used 4000 then 8000. Both interpretation routes stopped after one 8000 call on length. An unexpected charge stopped the chain in test_provider. |
| G4 | The lock test did not exercise a blocked checker | test_parallel | Added an event barrier around a checker call and ran another worker on a different prospect. No scheduling change was needed. | Y reached completed before X was released to raise a timeout or truncation. X handed off and Y recorded a decline. |
| G5 | The old scripts did not replay wire-level stop conditions | test_replay | Fixed HTTP response fixtures cover five failure types for three routes with repaired and repeated responses. | [Before](addendum-before.txt) and [after](addendum-m4.txt) include all 30 paired rows. See below. |
| G6 | Earlier excerpts omitted details and sent quotes appeared under current actions | test_long, test_commitments, test_delivery, test_recall | context.py separates historical quotes, labels price authority and retrieves relevant older originals alongside compacted history. tools/gen_m4.py documents the recipe and decision in [CONTEXT.md](../../CONTEXT.md). | The full 100004-character body was stored and held before inference. All 40 bookings fit and 250 forced a hold. A sent 1200 quote survived a signed change to 1550. The early warehouse code was recovered only for the matching question. |
| G7 | Prior claims did not describe the new limits | M0 generated-file check and tools/gen_m4.py --check | Updated the generator and [CLAIMS.md](../../CLAIMS.md) together. | Generated documents matched. The limits assign offline coverage to M4 and live integration to M7. |

### Replay interpretation

The fixtures are synthetic recorded responses served through a stubbed HTTP transport. They measure control flow and validation, with no claim about live inference. In each row the Boolean indicates whether a valid second response was available. The five cases are length, empty, malformed JSON, missing keys and wrong types. Before the patch all routes made one request. In particular, partial Conversation JSON could override a fixed price question with interest. The updated free route rejects that partial object. A repeated failure leaves the checker uncertain, Conversation at its fixed price classification, and Inquiry without a model proposal. A correct second response yields pass, interest or a daily limit of 20. Length at the interpreter cap always takes the fallback.

To reproduce the case matrix on a supported host, run `tools/netjail.sh python -m pytest -q -s tests/m4/test_addendum.py -k replay`. The existing M3 provider test retains its partial first answer, original outcome and usage checks, and now asserts the exact number of requests with a complete repair available. The M1 migration test retains earlier hashes and pins the new migration and ordered upgrade.

### Scope and decisions

The disposition contract covers normalized prospect mail. The accepted inbox is the recovery source. Owner responses remain on the separate Inquiry path. Deferred, ignored, suppressed and cancelled work is excluded. A confirmed booking needs no additional email. A local owner alert carries an opaque event ID and a fixed reason, never the prospect body or checker explanation. Operators can inspect it with `python -m opdesk.cli alerts`. Approval waits and unresolved provider calls stay pending. A handoff remains the single recorded disposition if an operator later resolves the action. Provider state remains in the outbox.

The validation retry applies to the real free OpenRouter route. The subscription checker retains its existing fallback chain. Injected clients without the free provider contract retain their original parsing and fallback behavior. Conversation retrieval uses a bounded word-overlap heuristic. The two prompt probes establish availability of the missing detail, with no semantic recall guarantee.

## Final checks

Each milestone suite ran once as an offline diagnostic after targeted work. M3 includes its standard pass-cubed test, which runs the four-week scenario three times internally. The [read-only audit](addendum-audit.sql) of those same databases produced [identical counts](addendum-audit.json) in every iteration. All 107 prospect messages were processed. Each run had 65 confirmed replies, 28 local owner alerts and 14 documented no-reply outcomes. There were zero missing dispositions, unconfirmed replies, missing alerts or inbound messages with a done job but no outcome.

| Suite log | Passed | Failed | Setup errors | Exclusions |
|---|---:|---:|---:|---|
| [M0](addendum-m0.txt) | 58 | 28 | 6 | One network install test |
| [M1](addendum-m1.txt) | 102 | 0 | 0 | None in tests/m1 |
| [M2](addendum-m2.txt) | 170 | 0 | 0 | None |
| [M3](addendum-m3.txt) | 279 | 0 | 0 | None |
| [M4](addendum-m4.txt) | 64 | 0 | 0 | None |

The host [denied namespace creation](addendum-jail.txt) for both network and runtime jail probes. Standard gated execution and the separate M0 and M1 runtime suites remain unverified. A temporary launcher imported the socket restrictions in tests/conftest.py, supplied the repository root fixture and used pytest with confcutdir at each milestone. It did not set jail flags. A seccomp filter blocked non-Unix sockets in M0, M2, M3 and M4, including child processes. M1 used local HTTP with the Python loopback restrictions in a temporary copy to preserve existing evidence. These results do not certify isolation.

M0 failures include unavailable Week 2 repositories and inventory, machine prerequisites, absent real-value scan inputs, supplied docs/sources files conflicting with earlier repository checks, and missing external fixtures. The six setup errors require brief-full.txt or plan-v3.1.md in the external fixture store. The socket filter also blocked loopback and raised a different error from the expected network namespace. No source files were removed or secrets fetched to satisfy those checks. The generated-document check and git diff --check passed.
