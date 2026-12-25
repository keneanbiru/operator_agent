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

BRIEF_SHA = "0cf5006f919071c99f7e0ec86cd5bab99fe60f1b83a898cfacae1a13c7a7ded5"   # full brief, 25 Dec (OI-01 resolved)
TRACE = yaml.safe_load((ROOT / "docs" / "traceability.yaml").read_text())


@pytest.fixture(scope="module")
def brief():
    data = fixtures.read_bytes("sources/brief-full.txt")
    assert hashlib.sha256(data).hexdigest() == BRIEF_SHA
    return data.decode()


@pytest.fixture(scope="module")
def plan():
    return fixtures.read_text("sources/plan-v3.1.md")


def plan_test_ids(plan):
    """The plan's own test IDs plus the amendment IDs added from the full brief (docs/plan-amendments.md)."""
    amend = (ROOT / "docs" / "plan-amendments.md").read_text()
    return set(re.findall(r"^\| (M\d-\d\d) \|", plan, re.M)) | set(re.findall(r"^\| (M\d-A\d) \|", amend, re.M))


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
            "entries replaced and forgotten as asked", "commitments kept through compaction",
            "which decision the evidence proved wrong", "each line of AUTONOMY.md backed by traces",
            "each fix with before-and-after results on repeated runs", "a second product runs through the same agents"]
    phrases = " ".join(r["phrase"] for r in TRACE["brief"])
    assert [r for r in rows if r not in phrases] == []


def test_five_interim_scenarios_recorded_by_real_id():
    ids = set(TRACE["interim_scenarios"])
    on_disk = {p.name for p in (ROOT / "interim" / "world" / "scenarios.submitted-2").iterdir() if p.is_dir()}
    assert ids == on_disk and len(ids) == 5


def test_twelve_persistent_properties_traced(plan):
    props = TRACE["persistent_properties"]
    assert [p["id"] for p in props] == [f"P{i:02d}" for i in range(1, 13)]
    assert [len([p for p in props if p["group"] == g]) for g in ("goal", "always on", "see what it does", "control")] == [3, 3, 3, 3]
    known, rids = plan_test_ids(plan), {r["id"] for r in TRACE["brief"]}
    assert all(p["tests"] and set(p["tests"]) <= known and set(p["trace"]) <= rids for p in props)


def test_every_amendment_cites_text_that_is_in_the_brief(brief):
    rows = [l for l in (ROOT / "docs" / "plan-amendments.md").read_text().splitlines() if re.match(r"^\| M\d-A\d \|", l)]
    assert len(rows) == 9
    norm = lambda t: t.replace("’", "'")
    for l in rows:
        quotes = re.findall(r'"([^"]+)"', l.split("|")[4])
        parts = [x.strip() for q in quotes for x in q.split(" ... ")]      # "..." marks an elision; each part exact
        assert quotes and all(norm(x) in norm(brief) for x in parts), [x for x in parts if norm(x) not in norm(brief)]
