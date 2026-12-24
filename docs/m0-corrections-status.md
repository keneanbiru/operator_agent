# M0 corrections: status at pause (Thu 24 Dec 2026, about 19:25 EAT)

**M0 is NOT approved. M1 is not started. Paused at the user's request.**

## Done (verified)
1. Course documents and sealed/rubric files moved OUT of the repo to ~/trp2-week3-fixtures (66 files, byte-identical
   to the backup). Hash manifest: fixtures/MANIFEST.json. Loader: tools/fixtures.py. Docs: docs/fixtures.md.
   Runtime guard: src/opdesk/paths.py. OS jail: tools/runtime_jail.sh. Runtime-jail suite tests/m0_runtime: 69/69 passed.
2. Brief marked INCOMPLETE as an explicit blocker (OI-01; traceability.yaml coverage_blockers): Appendix A and
   References are missing, the "Cost and claims" row is cut off, and the per-submission pages and contract page are not held.
3. Network isolation verified: bwrap --unshare-net (tools/netjail.sh) gives its own network namespace, loopback only,
   ENETUNREACH for subprocesses too. Applies to the Week 3 tests (all except the install test) AND the Week 2 legacy tests.
4. Week 2 run_prepared failure recorded as OI-15 (root cause + impact). OI-16 to OI-18 added.
5. docs/notes-coverage.md written: 89 items. DONE-M0 6, PLANNED 61, SUPERSEDED 8, RESOLVED-DEFAULT 4, UNRESOLVED 4,
   MISSING 4 (N11, N39, N49, N81), BLOCKED 2.
6. New tests: test_m0_07 (network), test_m0_08 (evaluator isolation), test_m0_09 (brief + notes), m0_runtime.
   Last partial run in the jail: 85 passed, 2 failed. Both causes were fixed afterwards: nested bwrap not allowed (moved to its own
   runtime suite), and wrong summary counts typed by hand (now computed).

## Not yet done (resume here)
- Week 2 baseline rerun inside the jail: first 4 commands exit 0; run_prepared and the rootcause variant were still
  running at pause (background). Check evidence/m0/week2-baseline-netjail/ and week2-rootcause-netjail/, then update
  evidence/m0/week2-baseline/SUMMARY.md.
- Full reruns: tools/run_suite.py m0 tests/m0 -m "not install"; --runtime-jail m0 tests/m0_runtime;
  --allow-network install test; deliberate-failure (mutation) checks for the new tests.
- Update docs/milestones.md (M0 corrections section), then commit, backup + verify, and the final M0 report with verdict.
