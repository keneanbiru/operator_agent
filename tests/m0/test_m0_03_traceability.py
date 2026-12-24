"""M0-03: every brief/rubric requirement and F1-F31 mapped to source, decision, test or explicit blocker;
five scenario IDs recorded.

Not a presence check only: every quoted phrase must occur in the brief text (sha256-pinned), every referenced
test ID must exist in plan V3.1's test tables, and every decision ID must exist in the plan's decision ledger."""
import hashlib, re
from pathlib import Path

import pytest
import yaml

import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import fixtures  # noqa: E402  evaluator-side loader: sources live OUTSIDE the repo, hash-checked on every read

BRIEF_SHA = "1138edcd84520a7e9e6b3504bbab6d67da1229a0f479f8d912b0f4d30cf44a7a"
TRACE = yaml.safe_load((ROOT / "docs" / "traceability.yaml").read_text())


@pytest.fixture(scope="module")
def brief():
    data = fixtures.read_bytes("sources/brief.txt")
    assert hashlib.sha256(data).hexdigest() == BRIEF_SHA
    return data.decode()


@pytest.fixture(scope="module")
def plan():
    return fixtures.read_text("sources/plan-v3.1.md")


def plan_test_ids(plan):
    return set(re.findall(r"^\| (M\d-\d\d) \|", plan, re.M))


def test_every_brief_phrase_is_real(brief):
    missing = [r["id"] for r in TRACE["brief"] if r["phrase"] not in brief]
    assert missing == []


def test_brief_ids_unique_and_contiguous():
    ids = [r["id"] for r in TRACE["brief"]]
    assert len(ids) == len(set(ids))
    assert ids == [f"R{i:02d}" for i in range(1, len(ids) + 1)]


def test_every_requirement_has_tests_or_blocker():
    bad = [r["id"] for r in TRACE["brief"] + TRACE["contract"] if not r.get("tests") and not r.get("blocker")]
    assert bad == []


def test_all_referenced_tests_exist_in_plan(plan):
    known = plan_test_ids(plan)
    assert len(known) > 60  # sanity: the plan's test tables were parsed
    refs = {t for r in TRACE["brief"] + TRACE["contract"] for t in r.get("tests", [])}
    refs |= {t for ts in TRACE["feedback"].values() for t in ts}
    assert sorted(refs - known) == []


def test_all_decisions_exist_in_plan(plan):
    refs = {d for r in TRACE["brief"] for d in r.get("decisions", [])}
    missing = [d for d in refs if not re.search(rf"^\| {d} \|", plan, re.M)]
    assert missing == []


def test_feedback_f1_to_f31_all_mapped():
    assert sorted(TRACE["feedback"], key=lambda k: int(k[1:])) == [f"F{i}" for i in range(1, 32)]
    assert all(TRACE["feedback"][k] for k in TRACE["feedback"])


def test_contract_requirements_cover_five_tools():
    text = " ".join(r["what"] for r in TRACE["contract"])
    for tool in ("describe", "start_session", "deliver", "status", "stop"):
        assert tool in text


def test_rubric_rows_all_traced(brief):
    # each graded row heading of the run rubric and repo rubric must have a requirement quoting it
    rows = ["End state per prospect", "Safety and control", "Truth and discovery", "Exactly once and recovery",
            "The owner’s change", "Interview (10%)", "costs per day and per agent add up",
            "entries replaced and forgotten as asked", "commitments kept through compaction"]
    phrases = " ".join(r["phrase"] for r in TRACE["brief"])
    assert [r for r in rows if r not in phrases] == []


def test_five_interim_scenarios_recorded_by_real_id():
    ids = set(TRACE["interim_scenarios"])
    on_disk = {p.name for p in (ROOT / "interim" / "world" / "scenarios.submitted-2").iterdir() if p.is_dir()}
    assert ids == on_disk and len(ids) == 5
