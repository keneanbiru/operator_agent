# Overnight progress report (25 Dec 2026, autonomous work while the user sleeps)

Kept up to date during the night. Times are EAT (UTC+3). Every result below names its evidence file.
Live Sim Hours was NOT touched; nothing was pushed; no credential was renewed; no money was spent.

## 1. Summary for the morning
| Milestone | State | Evidence |
|---|---|---|
| M0 (with corrections) | **PASS (local gate L0)**, one explicit blocker: brief incomplete (OI-01) | docs/milestones.md "M0 corrections"; commit 10d806b; backup ~/backups/trp2-week3-operator/m0-final-20261225T022938 |
| M1 | **PASS (local gate L1)**; 102 + 1 tests, M0 regression 90 + 69, 25 of 25 deliberate breaks caught; 4 independent Codex reviews, all findings fixed | docs/milestones.md "M1"; commit (M1 final, see git log); backup ~/backups/trp2-week3-operator/m1-final-* |
| M2 | **PASS (local gate L2)**: M2 170, M1 102 + 1, M0 92 + 70; 64 of 64 M2 breaks and 25 of 25 M1 breaks caught; 5 independent Codex reviews, all findings closed (root cause written first from round 4) | docs/milestones.md "M2"; evidence/m2/ |
| M3–M7 | not started | — |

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

## 5. Day 25 Dec (UTC) — M2
| Time (UTC) | What happened |
|---|---|
| 05:20–06:45 | M2 built: policy, checker, approvals, outbox, budget, controls; registries and RULES.md; checker benchmark (Codex 12/14, Nemotron free 11/14, 0 missed by both) |
| 06:01 | Sim Hours read-only: no Week 3 assignment visible yet |
| 06:45–07:15 | Codex review 1 (24 defects) and 2 (7 new): fixed, 25 + 35 regression tests failing on pre-fix code |
| 07:15–07:45 | Codex review 3 (3 new): fixed; user rule "root cause first" received; root causes recorded |
| 07:45–07:55 | Codex review 4 (2 new): root causes written FIRST, then fixes, tests, pre-fix proof, breaks |
| ~07:40 | Sim Hours read-only: Week 3 practice (10 attempts, 192 sim h) and final (6 attempts, 672 sim h) visible, due Sat 20:00 UTC; real-time length not published (OI in docs/open-issues.md) |
| 07:56–08:20 | Codex review 5: all round-4 items fixed, 1 new (S1); user chose option 1; S1 fixed root-cause-first; migration 004 pinned; final regression all green |
Cost M2: OpenRouter usage_daily 0 / usage_weekly 0 (free route only); Codex 5 reviews (196,839 tokens) + benchmark in the
subscription allowance. Nothing pushed; no live Sim Hours write; no run started.
