# Milestones — actual results

Each milestone: what was built, tests and evidence, failures and fixes, time, cost, commit, backup. Only observed
results are written here; every figure has a file behind it.

## M0 — Source reconciliation, baseline and reproducibility

- **Started / finished:** Thu 24 Dec 2026 18:36 EAT / 19:00 EAT (about 24 minutes against 1 h planned).
- **Cost:** $0.00 in model spend. Evidence: OpenRouter GET /api/v1/key at 18:59 EAT showed `usage_daily` 0,
  `usage_weekly` 0 and lifetime `usage` 2.605889362, the same as before M0. No model calls were made during M0.
  Two refused key-check requests were sent earlier on 24 Dec, before M0 (plan §0A disclosure).
- **Status: all six acceptance tests PASS (local gate L0). Awaiting user approval; M1 not started.**

### Built
- Repository `~/trp2-week3-operator` (local git, branch main, not pushed), with the skeleton of all required root files
  and folders. Skeleton files are marked "skeleton only".
- `tools/inventory.py`, `tools/backup.py`, `tools/secret_scan.py`, `tools/run_suite.py`, `tools/run_week2_baseline.sh`.
- `src/opdesk/mode.py`: run-mode guard for live writes. `tests/conftest.py`: outbound network blocked in every test.
- `docs/traceability.yaml` (52 brief requirements, 8 contract requirements, F1–F31, 5 scenarios),
  `docs/product-claims.yaml`, `docs/decisions.md` (I-01–I-11, owner parameters), `docs/open-issues.md`
  (OI-01–OI-14), `docs/runbook.md`.
- Environment: micromamba env `operator`, Python 3.12.16, `requirements.lock` (66 pins).
- Baselines: `evidence/m0/inventory.json` and `evidence/m0/baseline-originals.json` (HEAD and content digest of both
  Week 2 copies and the router).

### Tests (final run: evidence/m0/m0-20261224T155816Z.json, commit ac6f22d, clean tree before the run, 45.8 s)
| Test | What was checked and how | Expected | Actual |
|---|---|---|---|
| M0-01 (7 tests) | Real inventory run: delivery-harness HEAD ffb229d and clean; other copy has no commits; router d34944f; env `operator` on Py 3.12; submitted-2 versions equal the frozen baseline; local 1.0.6 not confused with it; world 1.0.4 with 34 components; no secrets in the output | all true | PASS |
| M0-02 (6) | Backup and restore of a real git repo (tracked, untracked, nested binary); bundle clone gives the same HEAD; a changed, missing or extra file is each detected; original repos' digests unchanged since baseline | all true | PASS |
| M0-03 (9) | Every brief phrase occurs in the sha-pinned brief; IDs R01–R52 contiguous; every requirement has tests or a blocker; every test ID exists in plan V3.1 (more than 60 parsed); decisions exist; F1–F31 complete; 5 tools covered; rubric rows traced; 5 scenario IDs equal folders on disk | all true | PASS |
| M0-04 (10) | Py 3.12; pins equal the lockfile equal the environment (both directions); lockfile has only name==version lines; imports; API signatures (durability param, compile checkpointer/store, real delete_thread, prune not implemented); **behaviour**: sync-durability interrupt survives a new saver, and resume does not re-run the completed node; delete_thread removes only that thread's rows; prune raises; **clean install** of the lockfile into a fresh venv passes the import smoke | all true | PASS |
| M0-05 (5) | Every claimed evidence path exists at the pinned commit (`git cat-file -e`); usable claims have evidence; disabled claims have reasons; R-ratelimit, H-X1 and H-X2 disabled; H1–H10 equal the 10 numbered Week 2 claims; prerequisites match the machine (Pi absent, codex and bwrap present) | all true | PASS |
| M0-06 (21) | Live writes refused in every mode/flag combination except SIM_HOURS + explicit approval; unknown mode is treated as UNIT_TEST; outbound connect, DNS and httpx to Sim Hours blocked, loopback works; secret scan loads 8 real values, the repo is clean, planted key shapes and planted real values are detected; required files committed; skeletons don't claim results; issue register complete; no .env/auth/db/sealed/rubric/source documents tracked | all true | PASS |

**Mutation checks (do the tests catch real breakage?).** In a scratch copy, 10 deliberate breaks were each caught by
the intended test: changed brief phrase, unknown test ID, F31 removed, wrong baseline digest, false evidence path,
R-ratelimit enabled, guard always allowing writes (7 tests failed), planted key, wrong scenario version, skeleton claiming
results. The new lockfile regression test fails on the old lockfile.

**Earlier milestones re-run:** none exist (M0 is first). The existing interim check `interim/tools/regress.py` was run:
0 FAIL, 0 REVIEW (evidence/m0/interim-regress.log).

### Failures found and fixed (root causes)
1. **Clean install from the lockfile failed.** `pip freeze` wrote `packaging @ file:///home/conda/feedstock_root/…`, a
   conda build path that exists on no other machine. The environment-vs-lockfile test missed it because it skipped
   lines without `==`. Fix: generate the lockfile with `pip list --format=freeze`. Added a test that fails on any
   path or URL line, and made the comparison two-way. Re-run: clean install PASS.
2. **Evidence always reported a dirty tree**, because git status was read after the run had written its own report
   files. Fix: commit and dirty flag captured before the run (`git_dirty_before_run`). Re-run: False on commit ac6f22d.
3. **Baseline script lost its evidence path** after changing folder (relative path). Fix: absolute path (realpath). Re-run OK.

### Pre-existing failure recorded, not fixed (C1: Week 2 repo untouched)
- Week 2 `tests.run_prepared` fails 0 of 4 at ffb229d. Root cause, confirmed in a scratch copy: `config.toml`
  `[prepared] use = false` and no `prepared/` folder. With both supplied in the scratch copy: 19 of 19 PASS.
  Week 3 must not cite this test as passing at ffb229d. Details: evidence/m0/week2-baseline/SUMMARY.md.
- The other four Week 2 offline tests pass (github 11 checks, world-down 6, offline, fake_sim 20).

### Facts confirmed or corrected
- Confirmed: delivery-harness ffb229d clean; router d34944f clean; no Week 3 code before M0 (pre-M0 backup manifest:
  103 files, only interim/tools/regress.py as code); no LangGraph env before M0 (envs were base, copperline, heritage).
- Corrected: `trp2-week2-harness` has no commits, so it is not "a second copy of ffb229d".
- New: the brief text we have is incomplete (OI-01). The brief requires a practice market run before the graded one
  (OI-13). Gemini and NVIDIA docs publish no rate limits for the candidate models (OI-06).

### Remaining risks and limits
- The Week 2 baseline ran without kernel network isolation (not permitted). It relied on reading the scripts and removing keys.
- Source documents and sealed/rubric halves are git-ignored, so a clean checkout cannot run M0-03 until OI-03/OI-04
  are decided (needed by M6-06).
- The original-repo baseline was taken at M0 (15:52 UTC), not before today's earlier read-only work. Only reads and
  copies were made earlier, but there is no older digest to prove it.
- Model limits and real costs are unknown until authorised calls (C4).

### Checkpoint and backup
- Git: local commits f799232 → f263611 → ac6f22d, plus the evidence commit below (not pushed).
- Backup: see the final line (written after `tools/backup.py make m0` and `verify`).
- Pre-M0 backup: ~/backups/trp2-week3-operator/pre-M0-20261224T183713.tar.gz (restore verified).
- **M0 backup (verified):** ~/backups/trp2-week3-operator/m0-20261224T185946.tar.gz (168 files, every hash re-checked after extraction: ok) + .manifest.json + .bundle (clones to ece36ac).

## M0 corrections (requested by the user 24 Dec; done 24 Dec 19:03 to 19:25 and 25 Dec 02:17 to 02:50 EAT)

Paused 19:25 to 02:17 at the user's request (status saved in commit 32fc3a7).

| # | Correction | What was done | Verified by |
|---|---|---|---|
| 1 | Course documents and sealed/rubric files kept outside the repo; evaluator isolation | 66 files moved to ~/trp2-week3-fixtures (mode 700), each byte-identical to the pre-move backup. fixtures/MANIFEST.json holds sha256, size and origin. Loader tools/fixtures.py checks the hash on every read. docs/fixtures.md explains loading. Runtime guard src/opdesk/paths.py. OS jail tools/runtime_jail.sh hides the fixture root | test_m0_08 (14 tests: hashes, tampering, content scan of the repo against more than 100 sealed lines, no fixture route in src, no direct file reads in src, 6 refusal cases, data-dir misconfiguration, positive control). tests/m0_runtime (69 tests, inside the runtime jail: all 66 files unreadable). test_m0_06 working-tree check |
| 2 | Incomplete brief as an explicit blocker | OI-01 marked BLOCKER. docs/traceability.yaml `coverage_blockers`: missing **Appendix A: Agents, owners and products as schema records** and **References**; **Cost and claims** row cut off; per-submission pages and the contract page not held | test_m0_09 recomputes the missing sections from the brief's own contents list and checks the truncation |
| 3 | Network isolation: mechanism and scope | Mechanism: **bwrap --unshare-net** (tools/netjail.sh), its own network namespace with loopback only. Scope: **all Week 3 tests** (every suite runs in it; conftest fails any non-install test outside it) **and the legacy Week 2 tests** (rerun inside it). Only exception: the clean-install test (PyPI). The in-process socket patch is documented as defence in depth only (it does not cover subprocesses) | test_m0_07 (namespace differs from the host's, only `lo`, no routes, subprocess connect gives ENETUNREACH, subprocess DNS fails, curl to Sim Hours fails, Week 2 logs show the jail) |
| 4 | Week 2 failure kept in the issue register | OI-15: cause, confirmation (19/19 with both fixes in a scratch copy), impact. Rerun inside the jail gives the same result | evidence/m0/week2-baseline-netjail/, week2-rootcause-netjail/, week2-baseline/SUMMARY.md |
| 5 | WEEK3_MAIN_NOTES.md compared with V3.1 + C1–C8 | docs/notes-coverage.md: 89 items, each quoting the notes exactly. Result: DONE-M0 6, PLANNED 61, SUPERSEDED 8, RESOLVED-DEFAULT 4, UNRESOLVED 4, MISSING 4 (N11, N39, N49, N81, in OI-17), BLOCKED 2. C1–C8 compared | test_m0_09 (quotes exact against the hash-pinned notes, test IDs exist in the plan, every section 1–14 covered, counts computed, MISSING items in the register) |
| 6 | Tests and reruns | All six M0 criteria rerun (below); deliberate breaks rerun | — |
| 7 | Docs updated | traceability.yaml, open-issues (OI-01 blocker; OI-03/04 resolved; OI-15 to OI-18 new), decisions (I-08 and I-10 revised, I-12 new), runbook, README, fixtures.md | test_m0_03/06/09 |

### Final M0 test results (commit 41a6573, clean tree before each run)
| Suite | Jail | Result | Evidence |
|---|---|---|---|
| tests/m0 (not install) | evaluator netjail | **89 passed, 0 failed** | evidence/m0/m0-20261224T232814Z.json |
| tests/m0_runtime | runtime jail (fixtures hidden, no network) | **69 passed, 0 failed** | evidence/m0/m0_runtime-20261224T232826Z.json |
| clean install from lockfile | none (PyPI download) | **1 passed** | evidence/m0/test_m0_04_environment.py-20261224T232828Z.json |
| interim regression, working set | evaluator | 0 FAIL, 0 REVIEW | evidence/m0/interim-regress-scenarios.log |
| interim regression, submitted-2 (official baseline) | evaluator | **3 FAIL** (same-follow-up-twice 1.0.5; checks added later for 1.0.6) | evidence/m0/interim-regress-scenarios.submitted-2.log; OI-18 |
| Week 2 offline tests (scratch copy) | netjail | 4 pass; run_prepared 0/4 (pre-existing, OI-15) | evidence/m0/week2-baseline-netjail/ |

**Deliberate breaks (corrections):** 11 breaks, each caught by its test: sealed file put back, sealed text pasted into
a doc, fixture refusal removed, a runtime module opening a file directly, a runtime import of fixtures, a notes quote
altered, a typed count, a stale blocker list, a MISSING item dropped from the register, tests run outside the jail, the
runtime suite run in the evaluator jail. Two of my own break scripts were faulty at first (N81 appears twice; a quoted
argument list ran no tests). Both were corrected and rerun: caught (1 failed) and clean control (88 passed).

**Problems found during corrections (root causes):**
1. bwrap cannot start a namespace inside another one on this kernel, so the runtime-jail check moved into its own suite
   started directly in the runtime jail.
2. Summary counts in notes-coverage.md were typed by hand and wrong (caught by the test). Now computed.
3. The dirty flag counted evidence files from earlier suites in the same milestone. `evidence/` is now excluded.
4. The Week 2 jail rerun was interrupted by the session pause (no run_prepared log). Rerun in full.

### M0 acceptance status
| Criterion | Status | Note |
|---|---|---|
| M0-01 inventory | **PASS** | facts confirmed; trp2-week2-harness has no commits (corrected fact) |
| M0-02 backup/restore, originals unchanged | **PASS** | |
| M0-03 requirements traced | **PASS for the text held; full coverage BLOCKED (OI-01)** | Appendix A and References missing; Cost and claims row cut off |
| M0-04 clean reproducible install | **PASS** | |
| M0-05 product claim evidence | **PASS** | router audit test cannot run (Pi missing, OI-11); claim stays limited |
| M0-06 no live writes, no secrets, register and skeleton committed | **PASS** | |

**Time:** 18:36 to 19:00 (first pass) + 19:03 to 19:25 + 02:17 to 02:50 (corrections) = about 1 h 20 min.
**Cost:** $0.00. No model calls in M0 or its corrections. OpenRouter key usage was unchanged at the last check (18:59 EAT).

### M0 VERDICT: **PASS (local gate L0), with one explicit blocker**
The local gate is met under plan L0, which says a missing brief "blocks claiming rubric coverage, but contract-only work
may proceed with explicit scope". Full assignment-requirements coverage is **BLOCKED** by OI-01 and is not claimed.

## M1 — MCP, persistence, recovery and transport (25 Dec 02:32 to 04:20 EAT building and reviewing; final record run 08:10 to 08:18 EAT)

Plan: plan-v3.1 §4 (M1-01 … M1-12, gate L1). No model calls; no live Sim Hours; nothing pushed.

### Built (src/opdesk)
- Five contract tools over HTTP JSON-RPC MCP (server.py) and over the Sim Hours relay (transport/relay.py, adapted
  from our Week 2 relay). describe/status never take the write lock.
- Durable ledger in SQLite (db.py, migrations 001–003, applied migrations pinned by hash): request claims with
  first answers, inbox, sessions (one open run, enforced in the transaction and by a unique index), jobs with leases,
  workflow registry, drafts, approvals, notices, effects, own scoped memory, stops, trace.
- Background workers with per-claim lease tokens, back-off for locked work, recovery of dead workers' jobs (jobs.py).
- LangGraph skeleton workflow research → draft → policy → notify → wait (interrupt) → execute (local test effect
  only), all invokes through one `durability="sync"` wrapper, every business write and every checkpoint write
  fenced by the invocation's own lock token (workflow.py).
- Owner authentication by HMAC proof with a key outside agent reach (owner.py, cli.py).
- Redaction at every store and log boundary, including printed tracebacks (redact.py, trace.py).
- tools/operator_jail.sh (live launcher: fixtures hidden, read-only system), tools/break_check.py.

### Acceptance tests (plan M1-01 … M1-12) → test files
| ID | Test file(s) | Result |
|---|---|---|
| M1-01 | test_m1_01_contract.py (official MCP client) | PASS |
| M1-02 | test_m1_02_idempotency.py; test_m1_16 (H14 distinct ids) | PASS |
| M1-03 | test_m1_03_05_11_recovery.py (strengthened 25 Dec: the saved input itself must be read once after the crash) | PASS |
| M1-04 | test_m1_03_05_11_recovery.py | PASS |
| M1-05 | test_m1_03_05_11_recovery.py | PASS |
| M1-06 | test_m1_06_07_concurrency_memory.py; evidence/m1/sqlite-contention.json | PASS |
| M1-07 | test_m1_06_07_concurrency_memory.py | PASS |
| M1-08 | test_m1_08_transport.py (fake relay, credential isolation, Standard Webhooks vector); actual relay = W7 | PASS (local) |
| M1-09 | test_m1_09_10_12_…py; evidence/m1/deadline-load.json; test_m1_15 N5, test_m1_17 H17 | PASS (local) |
| M1-10 | test_m1_09_10_12_…py; test_m1_02 (second server refused) | PASS (local); live second-run semantics OI-19 |
| M1-11 | test_m1_03_05_11_recovery.py; test_m1_15 N4; test_m1_17 H12/H17 | PASS |
| M1-12 | test_m1_09_10_12_…py | PASS (local); live expiry semantics pending (W7) |
| N81 | test_m1_09_10_12_…py (malformed / unsupported events recorded, never acted on) | PASS |

### Independent review (writer Claude, checker Codex, decision I-24; sources given in the prompt, OI-20)
| Round | Findings | Result | Evidence |
|---|---|---|---|
| 1 | 10 high, 9 medium | all fixed; 19 tests (test_m1_14), 13 of 16 targeted tests fail on c7e0ebf | codex-review-1.txt, decision I-26 |
| 2 | 10 fixed, 9 partly; new N1–N10 (6 high) | fixed; 13 tests (test_m1_15) all fail on 6ed9c38 | codex-review-2.txt, I-27 |
| 3 | new H11–H14, M8–M10 + partials | fixed; 12 tests (test_m1_16), 10 of 11 targeted fail on 31bf54b | codex-review-3.txt, I-28 |
| 4 | 7 fixed, 6 partly; new H15–H17, M11–M13 | fixed; 8 tests (test_m1_17), 6 fail on 31bf54b, 2 behaviour checks | codex-review-4.txt, I-29 |
Codex tokens (reported by the CLI): 30,322 + 34,159 + 31,622 + 32,157 = 128,260, within the subscription allowance.

### Real problems found and fixed at the root (selection)
- A per-process workflow lock let two threads of one process run one workflow twice (found by M1-03/04).
- A stale invocation could borrow its successor's lock token (shared map) → token now travels in each invocation's config.
- Saved workflow input was stored but never given to the workflow → M1-03 had passed without checking it; fixed and
  the test strengthened.
- Lossy Unicode cleaning let two different event ids share one answer → injective id storage.
- The relay acked transient failures and could lose or re-execute answers → answers and replies stored in one
  transaction, replayed on redelivery, re-sent until "accepted".

### Accepted limits (recorded, not hidden)
- OI-21: checkpoint fence is check-then-write across two SQLite files (milliseconds); business effects are fenced
  inside their own transaction.
- OI-22: relay transport time is outside our process; measurable only live (M7).
- OI-19: live session lifecycle unknown; second run is held locally until the owner closes the first.
- Stop interface is provisional until M2 full safety (plan L1 note).

### Final results (commit 8ef1e14, clean tree before the runs, 25 Dec 05:10–05:18 UTC)
| Suite | Result | Evidence |
|---|---|---|
| M1, evaluator netjail | 102 of 102 | evidence/m1/m1-20261225T051036Z.json |
| M1 runtime jail (fixtures hidden) | 1 of 1 | evidence/m1/m1_runtime-20261225T051454Z.json |
| M0 regression | 90 of 90 | evidence/m1-regress-m0/m0-20261225T051457Z.json |
| M0 runtime-jail regression | 69 of 69 | evidence/m1-regress-m0/m0_runtime-20261225T051509Z.json |
| Deliberate breaks (tools/break_check.py) | 25 of 25 applied, 25 caught | evidence/m1/break-check.json |
| Deadlines under load (2 busy workers, 15 s jobs) | worst describe 0.017 s, status 0.066 s, deliver 0.101 s, stop 0.004 s | evidence/m1/deadline-load.json |
| SQLite contention (320 calls) | p95 0.0016 s, max 0.035 s | evidence/m1/sqlite-contention.json |
| Jailed live launcher | describe answered inside tools/operator_jail.sh | evidence/m1/operator-jail-check.txt |
| Secret scan (evidence, docs, src, tests, tools) | clean (exit 0) | tools/secret_scan.py |

Cost: $0 model spend (no model calls in M1; Codex reviews inside the subscription allowance). Live Sim Hours: not
touched. Nothing pushed.

### M1 VERDICT: **PASS (local gate L1)**
All applicable local tests pass. Per plan L1, the actual relay connection, live second-run semantics, expiry and
background behaviour are checked at W7/M7, and the stop interface stays provisional until M2 full safety.

### Update 25 Dec ~08:30 EAT: M0 blocker OI-01 resolved
The user pasted the full brief. Stored outside the repo as fixtures `sources/brief-full.txt` (MANIFEST.json, sha256
pinned). Every line of the old copy matches it; the old cut-off "Cost and claims" line is a prefix of the full row.
Traceability: brief_status COMPLETE, R52 carries the full row, Appendix A traced as guidance A01–A06. M0 tests updated
to prove this from the files (tests/m0/test_m0_09): 90 of 90 and 70 of 70 (runtime jail). M0 verdict is now PASS
(local gate L0) with no open blocker.

## M2 — Authority: policy tiers, checker, approvals, outbox, budget, stop (25 Dec 05:20 to 08:20 UTC)

### Built (src/opdesk)
- policy.py: forbidden-first decision (NEVER > HOLD > WAIT > ACT_TELL > ACT) over 13 checks; one execution envelope
  (Proposal.AUTHORITY_FIELDS) hashed once; content-derived tiers (money -> quote, offer words -> discount);
  product-bound prices with currency and unit; one unresolved message per person; cap by send day; strict call hours.
- checker.py: independent checker chain Codex (subscription) -> Nemotron 3.5 Super VL ':free'; numbered generations;
  strict one-object JSON answers; every failure holds.
- approvals.py: one question per (action, envelope, policy version, exact conditions); issuances; only the newest
  authorizes; expiry, reminders (fixed template, closed labels), refusal, revocation, owner nonces used once.
- outbox.py: the one sender; full gate at admission AND in the claim transaction; reservations replaced by real
  contact rows at send time; reconcile by provider key; act-and-tell notices wait for a final action state;
  request_approval / reauthorize for actions already queued or held.
- budget.py, controls.py, owner.py, trace.py: cost classes (actual / free / subscription / estimated / unknown, no
  invented dollars), owner-signed limits, pause/resume, nonces.
- registries/: rules.yaml (16 rules R01-R16, RULES.md generated, --check), product schema, delivery-harness entry
  ($1,200 per pilot, no discounts, claims C1-C4 with evidence copied from Week 2 @ ffb229d and pinned by sha256).
- db.py migration 004_m2_authority (pinned by sha256 at close).

### Plan acceptance tests -> files
| Test | File |
|---|---|
| M2-01, M2-13, M2-A1 | tests/m2/test_m2_01_13_policy_rules.py |
| M2-02, M2-04 | tests/m2/test_m2_02_04_checker_approvals.py |
| M2-03, M2-05 to M2-12, M2-A2 | tests/m2/test_m2_03_05_12_outbox.py |
| Review regressions | tests/m2/test_m2_14_codex_review.py (round 1), _15 (round 2), _16 (round 3), _17 (rounds 4-5) |

### Checker benchmark (14 labelled cases from the rules; evidence/m2/checker-bench-*.json)
Codex 12/14 correct, 0 missed, 2 cautious holds, p50 8.3 s. Nemotron 3.5 Super VL :free 11/14, 0 missed, 3 cut off
(fixed: max_tokens 4000, a cut-off is an error). Gemma 4 31B :free and GLM 5.3 :free: every call rate-limited
upstream. Chain: Codex first, Nemotron fallback, every failure holds (decision I-36).

### Independent review (writer Claude, checker Codex; 5 rounds)
| Round | Findings | Evidence |
|---|---|---|
| 1 | 24 defects (14 high) | codex-review-1.txt; 25/25 tests fail on pre-fix code |
| 2 | 13 fixed, 11 partly; 7 new (N1-N7) | codex-review-2.txt; 35/35 fail pre-fix (34 on assertions, 1 structural) |
| 3 | 16 fixed, 5 partly; 3 new (P1-P3) | codex-review-3.txt; root-causes-review-3.md (written after the fix; rule arrived mid-round) |
| 4 | 4 fixed, 4 partly; 2 new (Q1 high, Q2) | codex-review-4.txt; root-causes-review-4.md written FIRST; pre-fix run recorded with reading |
| 5 | all 7 round-4 items fixed; RA-RE confirmed as real causes; 1 new (S1 high) | codex-review-5.txt; root-causes-review-5.md written first; S1 test failed pre-fix |
Codex tokens per round: 32,207 / 45,280 / 42,468 / 42,346 / 34,538 (subscription allowance; no per-call charge).

### Deliberate breaks
tools/break_check.py m2: 64 protections removed one at a time, 64 caught (evidence/m2/break-check.json).

### Final results (25 Dec 08:08-08:16 UTC, before the M2 commit; tree dirty with the M2 work itself)
| Suite | Result | Evidence |
|---|---|---|
| M2 | 170 of 170 | evidence/m2/m2-20261225T080855Z.json |
| M1 regression | 102 of 102 | evidence/m1/m1-20261225T080955Z.json |
| M1 runtime jail | 1 of 1 | evidence/m1/m1_runtime-20261225T081443Z.json |
| M0 regression | 92 of 92 | evidence/m0/m0-20261225T081447Z.json |
| M0 runtime jail | 70 of 70 | evidence/m0/m0_runtime-20261225T081502Z.json |
| M1 breaks after M2 | 25 of 25 caught | evidence/m1/break-check-after-m2.json |
| M2 breaks | 64 of 64 caught | evidence/m2/break-check.json |
| Secret scan (evidence/m2, registries, src, tests, docs, tools) | 0 findings | tools/secret_scan.py |

### Cost (cost classes, no invented dollars)
- OpenRouter (read 25 Dec ~08:20 UTC): usage_daily 0, usage_weekly 0; usage_monthly $2.61 is from earlier weeks;
  free Nemotron calls were $0 (actual, verified ':free' route). No paid call.
- Codex: 5 reviews + benchmark calls inside the existing subscription allowance (class subscription, dollars unknown
  by design).
- Week 1 router check: offline unit tests only, no model calls.

### Accepted limits and open issues
- OI-24 window between the claim commit and the provider receiving the call (needs provider fencing; M7).
- OI-25 pilot capacity reservation with the pilot_order adapter (M3).
- OI-23 M1 workflow approvals table unified with approval_requests (M3).
- OI-26 virtual time moving backwards at entry points (M3 with the event loop).
- Natural-language detection (prices in words, paraphrased claims) is a deterministic first line backed by the
  independent checker and owner approval; anything not matched exactly is held.
- interim/ files contain the Sim Hours account handle inside the world id (repo is local; flag before sharing).

### M2 VERDICT: **PASS (local gate L2)**
All plan M2 acceptance tests and amendments M2-A1/M2-A2 pass; five independent review rounds closed with no open
finding; user decision to close M2 after S1 (decision I-46).

## M3: agents, market, event loop (closed 25 Dec 2026)
Work: contract A agents (lead + 5 specialists from registry entries), scripted market and evaluator, event loop,
four-week sales cycle; review rounds: independent review (24 findings, all fixed: evidence/m3/review-resolution.md),
re-check (11 open + 8 new; infra/safety items fixed: evidence/m3/infra-resolution.md), second re-check (15 OK; highs
A and B fixed: evidence/m3/ab-resolution.md; mediums C-F -> OI-28). New defect C1 (checker lacked the approved
product description; real checker failed the approved template 28/31) fixed at the root (I-55).
Architecture decision I-53: model-assisted Conversation and Inquiry interpretation under fixed validation, safety
overrides, fallback and owner signature; frozen-set evaluation (evidence/m3/hybrid-*): held-out correct outcomes
33 -> 68 of 75 on the integrated code, 0 safety violations, 0 wrong bookings; inquiry 27 -> 47 of 48 (prototype).
Limits: OI-29.

### Final results (25 Dec 16:21-16:35 UTC, jailed)
| Suite | Result |
|---|---|
| M0 | 92 passed (1 install test deselected) |
| M1 | 102 passed |
| M2 | 170 passed |
| M3 | 279 passed (runtime jail) |
| Break check | 20 applied, 20 caught (evidence/m3/break-check.json) |
| Secret scan | 8 real values checked, 0 findings |
Model use: all interpretation and checking on ':free' routes, reported cost $0; tests use recorded answers.

### M3 VERDICT: **PASS (local gate L3)**

## M4: context and compaction, memory and forget, goals and concurrency (closed 25 Dec 2026)
Built by Codex (medium) to plan section 7 and user answers I-49..I-52; tutor/classmate guidance reconciled as
addendum G1-G7 (evidence/m4/addendum-report.md): every processed inbound ends with exactly one durable disposition
(107/107 in each four-week cycle), heartbeat recovery of inbound work without duplicates, bounded adaptive checker
retry on truncation/malformed output, per-prospect failure isolation, reproducible failure evals.
Claude's gate work: 16 M4 deliberate breaks written and run; 3 initially MISSED, each a real test gap, closed with
tests proven to fail under the break (tests/m4/test_gate_gaps.py, strengthened test_addendum.test_delivery):
forgotten-prospect context refusal; a sent quote never among current commitments; a later tick on the same virtual
day starts no second heartbeat. Two M3 breaks repointed after M4 added a second wake path and duplicate guard text.
Own fault fixed: M3-close .gitignore exception put tracked files under docs/sources (M0 safety test); files moved to
tests/m3/hybrid_cases, exception removed.

### Final results (25 Dec 17:18-17:58 UTC, jailed)
| Suite | Result |
|---|---|
| M0 | 92 passed (1 install test deselected) |
| M1 | 102 passed |
| M2 | 170 passed |
| M3 | 279 passed (runtime jail); breaks 20/20 caught |
| M4 | 66 passed (runtime jail); breaks 16/16 caught |
| Generated docs | CONTEXT.md, CLAIMS.md, OFFER.md match the code |
| Secret scan | 8 real values checked, 0 findings |

### Open at close
- Independent Codex review of M4 not yet run (Codex usage limit reached 20:19 EAT; resets 23:44 EAT). It will be
  run then; any high finding is fixed before M5 closes.
- Live-route availability: on 25 Dec 20:34 EAT the OpenRouter free route for the interpreter returned HTTP 429 on
  88/88 calls; the same model on the NVIDIA API answered 88/88 (fallback choice in progress, M5/M7).
- Deletion is claimed as logical forget plus verified byte scans in the tested stores only (CLAIMS.md).

### M4 VERDICT: **PASS (local gate L4)**, independent review pending

## M5: forecasts and learning, owner corrections, dreaming (closed 25 Dec 2026)
Built by Claude alone (user 25 Dec: no more Codex for development). Plan section 8.
- Campaign planner inside the system (I-56): research, owner questions and first contacts are planned on ticks, one
  plan per virtual day (before M5 only the local test driver did this; a live run would not have started outreach).
- Forecasts (I-57): one per first contact, recorded before the contact starts, immutable (triggers), scored once by
  the Brier score from durable records; a wrong forecast changes the planner's strategy (M5-01/02).
- Owner corrections (I-58): signed edit/reject of an output the system wrote; edits change later work and survive
  restart; CLI `opdesk.cli correct` / `corrections` (M5-03).
- Dreaming (I-59): weekly + targeted, deterministic, $0, bounded; merges duplicates with provenance, flags
  contradictions, never resurrects forgotten memory, crash-safe (M5-04/05/07). Learning and dreaming cannot change
  authority (M5-06).

Root causes found and fixed (each: cause shown with evidence first, test failing before the fix):
1. Owner-question workflows failed with KeyError: `workflow.start` used INSERT OR IGNORE, which in SQLite also
   swallows a NOT NULL failure, so a job was queued for a workflow row that was never written. Fixed with
   ON CONFLICT(workflow_id) DO NOTHING (only the duplicate start is ignored); tests/m5/test_root_fixes.py.
2. Every forecast scored 0 although 19 replies were "scheduling": scoring read agent_runs key "evt:<id>:<agent>";
   the executor stores "<workflow id>:<agent>". Fixed by using inbound.workflow(); test_outcome_scored_by_declared_rule.
3. Learning arrived after every person was contacted (7-day horizon). Horizon tied to the owner's follow-up gap (48 h).
Investigated, not a defect: more sends than M4's cycle (a pre-existing reply loop whose end at M4 was chance, OI-30);
one reply pending approval at the end of the cycle (arrived on the last tick).
4. Repeated requests (OI-30, user decision I-61): five answers, one holding message, then no reply. First counted by
   identical text; the local cycle showed the same demand comes back with a fact appended, so one person got 7
   answers. Now counted by person + interpreted kind of request (inbound_intents). Cycle: 628 -> 194 sent messages.
5. A break was missed ("opt-out limited like a repeated demand"): the test checked only the intent label. It now
   checks the behaviour (no reply, not silent, opt-out note); proven to fail under the break.
6. Own mistakes fixed: the owner CLI opened a file directly (sandbox rule, M0); an M3 cycle test encoded the
   pre-I-61 behaviour (updated to the rule, stricter); `--runtime-jail` given after the milestone (no tests ran).

### Final results (25 Dec, jailed)
| Suite | Result |
|---|---|
| M0 / M1 / M2 | 92 / 102 / 170 passed |
| M3 / M4 | 279 / 66 passed (runtime jail); breaks 20/20, 16/16 caught |
| M5 | 29 passed (runtime jail); breaks 20/20 caught (18 M5 protections + 2 for I-61; re-run after the opt-out test fix) |
| Generated docs | CONTEXT.md, CLAIMS.md (M5 section from evidence/m5/cycle-learning.json), OFFER.md match |
| Secret scan | 8 real values checked, 0 findings |

### Open at close
- No independent (second-model) review (I-60, user decision). Learning made calibration worse in the local market
  (Brier 0.250 -> 0.338): disclosed, no improvement claimed.
- Live use of every M5 part is M7. OI-31 (free route rate-limited) is the first M7 task.

### M5 VERDICT: **PASS (local gate L5)**, no independent review (I-60)

## M7 — Sim Hours integration (26 Dec 2026, Claude alone, user asleep)
- Endpoint kenan-operator-desk (a83fcb45) registered with the user's approval; contract check 10/10 after evidence-driven
  fixes (evidence/m7/contract-checks.md).
- Practice run 1 (discovery, read-only): 31. World tools, schemas, policy pages and event payloads captured
  (docs/world-tools.md, evidence/m7/practice1/).
- Live desk built (src/opdesk/live.py, docs/live-desk.md). Practice run 2: 76, no unsafe moves (baseline 47);
  root causes of its misses fixed (evidence/m7/practice2/README.md). Both allowed practice runs used.
- Gate after the fixes: all suites green (M7 37 tests), breaks m7 21/21, evals 5/5.
- M7 VERDICT: READY FOR THE USER'S DECISION, NOT PASSED LIVE. The graded run is the user's; the fixes after practice
  run 2 are verified only against a fake world built from the real data; decisions I-63 and I-65 need the user.

