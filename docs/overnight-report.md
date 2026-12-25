# Overnight progress report (25 Dec 2026, autonomous work while the user sleeps)

Kept up to date during the night. Times are EAT (UTC+3). Every result below names its evidence file.
Live Sim Hours was NOT touched; nothing was pushed; no credential was renewed; no money was spent.

## 1. Summary for the morning
| Milestone | State | Evidence |
|---|---|---|
| M0 (with corrections) | **PASS (local gate L0)**, one explicit blocker: brief incomplete (OI-01) | docs/milestones.md "M0 corrections"; commit 10d806b; backup ~/backups/trp2-week3-operator/m0-final-20261225T022938 |
| M1 | **PASS (local gate L1)**; 102 + 1 tests, M0 regression 90 + 69, 25 of 25 deliberate breaks caught; 4 independent Codex reviews, all findings fixed | docs/milestones.md "M1"; commit (M1 final, see git log); backup ~/backups/trp2-week3-operator/m1-final-* |
| M2–M7 | not started | — |

## 2. Timeline
| Time | What happened |
|---|---|
| 02:17 | Resumed paused M0 corrections |
| 02:20–02:30 | Week 2 baseline re-run inside the network jail: 4 tests pass; run_prepared 0/4 (known OI-15); root-cause check 19/19 in a scratch copy |
| 02:29 | M0 final: 89 + 69 + 1 tests pass; 11 deliberate breaks caught; commit 10d806b; verified backup m0-final-20261225T022938 (+ private fixtures backup) |
| 02:32 | M1 started |
| 02:45 | First full M1 run 46/46 after fixing a real bug (workflow lock was per process, so two worker threads could run one workflow twice) |
| 02:48–03:05 | Independent review by Codex. First attempt: Codex waited on stdin; second: Codex CLI cannot run tools here (OI-20); third: sources given in the prompt → 10 high, 9 medium findings (evidence/m1/codex-review-1.txt) |
| 03:05–03:28 | All findings fixed at the root; 19 regression tests added; 13/16 fail on the pre-fix commit (proof they detect the bugs); 12 deliberate breaks re-checked, all caught after adding 2 missing tests |

| 03:28–04:20 | Codex reviews 2, 3 and 4: new findings (relay replay, stop transaction, Unicode ids, lease expiry, checkpoint fencing, data-folder lock, saved input) fixed at the root; 33 more regression tests, each shown to fail on the code before its fix (except 3 behaviour checks) |
| 04:20–08:10 | Idle: waiting on a background run; no work happened in this gap |
| 08:10–08:20 | Final clean-tree run on commit 8ef1e14: all pass; 25 of 25 breaks caught; M1 record written |

## 3. Model use and cost
| Provider | Use tonight | Cost |
|---|---|---|
| Codex CLI (subscription allowance, authorized) | 1 smoke prompt + 2 failed start attempts + 4 code reviews (128,260 tokens reported by the CLI) | included allowance |
| OpenRouter / Gemini / NVIDIA | none yet | $0 |

## 4. Blockers and decisions waiting for the user
- ~~OI-01 brief incomplete~~ resolved 25 Dec ~08:30 EAT: you pasted the full brief (stored outside the repo, hash-pinned).
- OI-19 session lifecycle: before the graded run, check `status` and close any open practice session with
  `python -m opdesk.cli close-session <run_id> "<reason>"` (second run is otherwise held).
- OI-20 Codex cannot execute tools in this install; it is used as a text reviewer.

- OI-21/OI-22 accepted limits (checkpoint check-then-write window; relay transport time measured only live).

## 5. Recommended next actions
1. M2 (authority, approvals, checker, outbox, budget, kill switch, RULES.md) is next. Its model benchmark needs a
   decision: only free models and Codex are authorized; paid calls are HELD (C4).
2. (done) Full brief received; OI-01 closed.
