"""M0 corrections 2 and 5: the incomplete brief is an explicit, accurate blocker; WEEK3_MAIN_NOTES.md coverage is
complete, quoted exactly, mapped to real plan tests, and its summary counts are computed, not typed."""
import collections, re, sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import fixtures  # noqa: E402

TRACE = yaml.safe_load((ROOT / "docs" / "traceability.yaml").read_text())
STATUSES = {"DONE-M0", "DONE-M1", "PLANNED", "SUPERSEDED", "RESOLVED-DEFAULT", "RESOLVED-USER", "UNRESOLVED", "MISSING",
            "BLOCKED"}


# ---- brief blocker -----------------------------------------------------------------------------------------------
def brief_contents_and_body():
    lines = fixtures.read_text("sources/brief.txt").splitlines()
    start = lines.index("Overview")                       # contents list starts here
    end = lines.index("Overview", start + 1)              # body starts at the second "Overview"
    return lines[start:end], lines[end:]


def test_missing_sections_recomputed_from_the_brief_itself():
    contents, body = brief_contents_and_body()
    missing = [h for h in contents if h not in body]
    assert missing == TRACE["coverage_blockers"]["missing_sections"]


def test_truncation_recorded_matches_brief_end():
    last = fixtures.read_text("sources/brief.txt").rstrip().splitlines()[-1]
    rec = TRACE["coverage_blockers"]["truncated"][0]
    assert last.startswith("Cost and claims") and last.endswith(rec["last_text"])
    assert not last.rstrip().endswith((".", ")"))       # genuinely cut off mid-sentence


def test_blocker_is_open_in_issue_register():
    oi = [l for l in (ROOT / "docs" / "open-issues.md").read_text().splitlines() if l.startswith("| OI-01 |")][0]
    assert "BLOCKER" in oi and "Appendix A" in oi and "References" in oi and "Cost and claims" in oi
    assert TRACE["coverage_blockers"]["brief_status"] == "INCOMPLETE"


# ---- notes coverage ----------------------------------------------------------------------------------------------
def rows():
    out = []
    for l in (ROOT / "docs" / "notes-coverage.md").read_text().splitlines():
        if re.match(r"^\| N\d\d \|", l):
            c = [x.strip() for x in l.strip().strip("|").split("|")]
            out.append({"id": c[0], "sec": int(c[1]), "quote": c[2].replace("\\|", "|"), "ref": c[3], "ms": c[4],
                        "tests": [t.strip() for t in c[5].split(",") if t.strip() not in ("—", "")],
                        "status": c[6], "note": c[7]})
    return out


def _norm(s):
    return s.replace("`", "")


def test_every_quote_is_exact_text_of_the_notes():
    notes = _norm(fixtures.read_text("sources/main-notes.md"))
    bad = [r["id"] for r in rows() if _norm(r["quote"]) not in notes]
    assert bad == []


def test_ids_unique_contiguous_and_every_section_covered():
    rs = rows()
    assert [r["id"] for r in rs] == [f"N{i:02d}" for i in range(1, len(rs) + 1)]
    assert {r["sec"] for r in rs} == set(range(1, 15))


def test_statuses_valid_and_tests_exist_in_plan():
    plan_ids = set(re.findall(r"^\| (M\d-\d\d) \|", fixtures.read_text("sources/plan-v3.1.md"), re.M))
    for r in rows():
        assert r["status"] in STATUSES, r["id"]
        assert set(r["tests"]) <= plan_ids, (r["id"], set(r["tests"]) - plan_ids)
        if r["status"] in {"PLANNED", "DONE-M0", "DONE-M1"}:
            assert r["tests"], f"{r['id']} {r['status']} without a test"
        if r["status"] in {"SUPERSEDED", "UNRESOLVED", "MISSING", "BLOCKED", "RESOLVED-DEFAULT", "RESOLVED-USER"}:
            assert r["note"], f"{r['id']} needs a reason"


def test_done_m0_rows_only_cite_m0_tests():
    for r in rows():
        if r["status"] == "DONE-M0":
            assert any(t.startswith("M0-") for t in r["tests"]), r["id"]


def test_done_m1_rows_cite_m1_tests_that_exist_as_files():
    for r in rows():
        if r["status"] == "DONE-M1":
            assert any(t.startswith("M1-") for t in r["tests"]), r["id"]
            assert "tests/m1/" in r["note"], f"{r['id']} must name the test file that proves it"
            for f in re.findall(r"tests/m1/[\w./]+\.py", r["note"]):
                assert (ROOT / f).exists(), f


def test_missing_items_are_in_issue_register():
    missing = [r["id"] for r in rows() if r["status"] == "MISSING"]
    oi17 = [l for l in (ROOT / "docs" / "open-issues.md").read_text().splitlines() if l.startswith("| OI-17 |")][0]
    assert missing and all(m in oi17 for m in missing)


def test_summary_counts_are_computed_not_typed():
    c = collections.Counter(r["status"] for r in rows())
    text = (ROOT / "docs" / "notes-coverage.md").read_text()
    m = re.search(r"^(\d+) items: (.+?) \(", text, re.M)
    assert m and int(m.group(1)) == len(rows())
    stated = dict((k, int(v)) for k, v in re.findall(r"([A-Z][A-Z0-9-]+) (\d+)", m.group(2)))
    assert stated == dict(c)


def test_conditions_c1_to_c8_compared():
    text = (ROOT / "docs" / "notes-coverage.md").read_text()
    assert all(f"| C{i} " in text for i in range(1, 9))
