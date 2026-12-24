# Operator Desk (TRP2 Week 3) — persistent multi-agent sales operator

**Status: M0 (source reconciliation and reproducible setup). No agent functionality exists yet.**

## Setup (reproducible)
```
micromamba create -y -n operator -c conda-forge python=3.12
micromamba run -n operator python -m pip install -r requirements.lock
micromamba run -n operator python -I tools/fixtures.py verify                         # evaluator fixtures (docs/fixtures.md)
micromamba run -n operator python -I tools/run_suite.py m0 tests/m0 -m "not install"    # M0 tests, no network
micromamba run -n operator python -I tools/run_suite.py --runtime-jail m0 tests/m0_runtime
micromamba run -n operator python -I tools/run_suite.py --allow-network m0 tests/m0/test_m0_04_environment.py -m install
```
Tests run inside a network jail (tools/netjail.sh = bwrap --unshare-net, loopback only) in UNIT_TEST mode.
Only the clean-install test runs outside it (it downloads from PyPI). Course documents and sealed/rubric evaluation
files are not in this repository (docs/fixtures.md).

## Tools
- `tools/inventory.py` — read-only inventory of all source repositories and environments
- `tools/backup.py make <label>` / `verify <tar.gz>` — recoverable backups in ~/backups/trp2-week3-operator/
- `tools/secret_scan.py` — real key values and key-shaped text must not appear in the repository
- `tools/run_suite.py <milestone> <tests>` — machine-readable test evidence under evidence/<milestone>/

## Reused work and credits
- Week 2 delivery harness (`~/trp2-week2-lab/delivery-harness` @ ffb229d): referenced read-only; relay code will be
  copied and adapted at M1 (marked in the copied files).
- LangGraph, langgraph-checkpoint-sqlite, MCP Python SDK, httpx, PyYAML, jsonschema, pytest (see requirements.lock).

## Documents
docs/decisions.md · docs/open-issues.md · docs/traceability.yaml · docs/product-claims.yaml · docs/runbook.md ·
docs/milestones.md
