# evals/

One folder per interim scenario (frozen baseline versions: docs/traceability.yaml `interim_scenarios`). Each folder
has `case.yaml` (where the case came from, with the hash of the scenario's public half) and a pytest file whose
cases replay the scenario's failure mechanism against the real system with fresh data.

Run every case three times in fresh processes (pass^3) and record the result for the current version:
```
micromamba run -n operator python -I tools/run_evals.py <label> --runs 3
```
Results per version are in `evals/results/<label>.json` (commit, dirty flag, each run's result). FAILURES.md links
each scenario to its case and its results before and after the fix.

Other eval sources: rule cases (tests/m2), market cases (tests/m3, tools/sales_cycle.py), trace checks
(tools/autonomy_check.py, tests/m6) and deliberate-break checks (tools/break_check.py).
