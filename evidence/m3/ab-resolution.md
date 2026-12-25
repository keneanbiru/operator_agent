# M3 findings A and B

## Root causes recorded before editing production code

Line numbers refer to the initial workspace under `src/opdesk/`.

**A and N1.** At `owner.py:18-32`, initialization and signing follow the final symlink. A dangling link passes the missing-file check. At `paths.py:81-100`, the private writer resolves the destination before rename, placing the secret at the ordinary target. At `paths.py:36-46,62-65`, resolution loses the reserved basename and the link-count shortcut skips identity checks for a single-link target. A symlink does not increment that count.

**B.** At `outbox.py:564-577`, verification and claim commit before the provider call. At `outbox.py:598-623,638-640`, the last transaction checks claim ownership, stop and pause but only repeats verification when virtual time changes. Revocation (`approvals.py:114-132`), opt-out (`agents/records.py:60-85`) and a new checker generation can commit without changing either the clock or the claim.

## Reproduction

Before edits, `tests/m3/test_ab.py` had **7 failures**. `test_dangling_key_redirect` accepted initialization. All three `test_existing_key_redirect` cases opened the credential through the key, target or alias. Each `test_same_clock_veto` case delivered one sandbox message after a committed signed revocation, opt-out or failing check, where zero were expected.

## Fixes and targeted verification

**A and N1.** The shared owner key path helper rejects a final symlink before initialization or key use, including a dangling link. The runtime guard compares existing files with the key at both supported roots regardless of link count, protecting existing redirected credentials as well as hard links.

**B.** The final transaction now verifies the claimed row on every call after ownership, stop and pause checks. It uses the newly verified payload. Only the timestamp and contact replacement remain conditional on a clock change. The existing gate reads the latest stored checker result without calling a model. Each veto left the message held, cleared the claim, closed the attempt as `not_sent`, removed the outbound contact and delivered zero messages. A change committed after the last transaction still falls outside this guarantee.

**Targeted result.** All 10 passed in 1.76 seconds. This included the seven new cases plus `test_key`, `test_owner_key_hardlink` and `test_claim_clock` from `tests/m3/test_infra.py`.

## Test environment

Bubblewrap could not create a namespace here. For both red and green runs a temporary runner installed an inherited Linux seccomp filter denying `socket`, `connect` and `io_uring_setup` with EPERM. It checked socket denial in the process and a child, and substituted a real socket-denial check for the namespace predicate in memory. This did not exercise Bubblewrap or its filesystem isolation. Repository harness files and existing tests were unchanged.

## Full M3 suite

One run of `python /tmp/offline.py tests/m3 --junitxml=evidence/m3/ab-resolution.junit.xml` took 302.40 seconds. Of 279 tests, **239 passed, 40 failed, 0 skipped, 0 errors**. All 40 failures were `test_dev[1..40]` at `tests/m3/test_hybrid.py:37`. The missing `docs/sources/hybrid/conversation_dev_cases.jsonl` caused FileNotFoundError before interpretation. The fixture was absent from the workspace and Git history. No cases were fabricated or skipped. See [JUnit results](ab-resolution.junit.xml).

## Deferred

- C · Medium · Reconciliation makes a genuine inquiry reply look premature
- D · Medium · Direct proof failures leave no registry refusal audit
- E · Medium · A temporary hold after approval still exhausts follow-up work
- F · Medium · The daily report still counts pilot notices as due sales follow-ups
