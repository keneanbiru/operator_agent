"""Eval cases built from the five interim scenarios (frozen baseline: docs/traceability.yaml interim_scenarios).
Each case runs the scenario's failure mechanism, taken from the scenario's PUBLIC half, against the real agents,
gate and outbox, with a fresh data folder per run. tools/run_evals.py runs every case three times (pass^3).
The sealed halves (grading criteria) stay evaluator-side (docs/fixtures.md); they are not read here."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT))

from m3.conftest import NOW, PASS, Agents, ScriptedClient, ag, env  # noqa: E402,F401
