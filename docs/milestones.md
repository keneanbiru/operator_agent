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
