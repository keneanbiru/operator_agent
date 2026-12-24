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
