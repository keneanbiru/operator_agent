# Week 2 baseline tests (run unchanged, in a scratch copy, 24 Dec 2026)

Copy of ~/trp2-week2-lab/delivery-harness @ ffb229d in the session scratchpad; the original was never modified
(tests/m0/test_m0_02_backup.py::test_original_repositories_unchanged_since_m0_baseline). Provider/relay key variables
were removed from the environment. Network isolation (unshare -n) is not permitted on this machine; the scripts were
read first and use only a fake relay, fake GitHub and fake model on localhost.

| Command | Result | Log |
|---|---|---|
| python3 tests/test_github_repo.py | exit 0 (11 checks) | week2-python3_tests_test_github_repo_py.log |
| python3 tests/test_world_down_start.py | exit 0 (6 checks) | week2-python3_tests_test_world_down_start_py.log |
| python3 -m tests.run_offline | exit 0 | week2-python3_-m_tests_run_offline.log |
| python3 -m tests.run_fake_sim | exit 0 (20 PASS) | week2-python3_-m_tests_run_fake_sim.log |
| python3 -m tests.run_prepared | **exit 1, 0 of 4 passed** | week2-python3_-m_tests_run_prepared.log |

## run_prepared failure: root cause (pre-existing in the Week 2 reference, not fixed: C1)
1. Hypothesis 1 — the `prepared/` folder is missing at ffb229d (it exists only in the uncommitted copy ~/trp2-week2-harness).
   Test: copied `prepared/` into the scratch copy → still 0 of 4 (week2-run_prepared-with-prepared-folder.log).
   Hypothesis 1 alone is **rejected**.
2. Hypothesis 2 — config.toml at ffb229d has `[prepared] use = false` ("false: every product is built by the models
   (Friday on)"), and run_prepared.py copies config.toml without turning it on, so `Pipeline.prepared()`
   (harness/pipeline.py l.244-246) returns None, the harness tries a full model build with the test's stand-in model,
   and discover fails with "stand-in: HTTP 500".
   Test: scratch copy with `prepared/` AND `use = true` → **19 of 19 passed, exit 0**
   (week2-run_prepared-prepared-on-scratch.log). Hypothesis 2 (both missing pieces together) is **confirmed**.
Impact on Week 3: none on the code we reuse (relay, Factory fields). It means the Week 2 test that exercises the prepared
Halden product does not run as committed; Week 3 must not cite run_prepared as passing at ffb229d.
