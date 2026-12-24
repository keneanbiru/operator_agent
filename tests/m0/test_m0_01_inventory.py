"""M0-01: inventory outputs verify repo commits/paths and the actual environment; reported facts confirmed or corrected.

Runs tools/inventory.py for real (read-only git/hash commands) and checks every fact the plan reported."""
import json, subprocess, sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WEEK2_REF_HEAD = "ffb229d47ebf0b33cfb83c5ba0b48c0717bdaf1a"


def inventory(tmp_path):
    out = tmp_path / "inv.json"
    subprocess.run([sys.executable, "-I", str(ROOT / "tools" / "inventory.py"), str(out)], check=True,
                   capture_output=True)
    return json.loads(out.read_text())


def test_week2_reference_is_ffb229d_and_clean(tmp_path):
    inv = inventory(tmp_path)
    ref = inv["week2_reference"]
    assert ref["exists"] and ref["head"] == WEEK2_REF_HEAD
    assert ref["status_clean"], f"delivery-harness has local changes: {ref['status_short']}"
    assert ref["tracked_files"] > 0


def test_other_week2_copy_has_no_commits(tmp_path):
    other = inventory(tmp_path)["week2_other_copy"]
    assert other["exists"] and other["head"] is None  # VERIFIED fact: "does not have any commits yet"


def test_router_head(tmp_path):
    r = inventory(tmp_path)["router"]
    assert r["exists"] and r["head"].startswith("d34944f")


def test_environment_is_isolated_py312(tmp_path):
    inv = inventory(tmp_path)
    assert "operator" in inv["micromamba_envs"]
    assert "/envs/operator/" in inv["python"]["executable"]
    assert inv["python"]["version"].startswith("Python 3.12")


def test_submitted_scenarios_match_frozen_baseline(tmp_path):
    inv = inventory(tmp_path)
    frozen = yaml.safe_load((ROOT / "docs" / "traceability.yaml").read_text())["interim_scenarios"]
    got = {k: v["version"] for k, v in inv["interim"]["submitted_2"].items()}
    assert got == frozen
    # the never-uploaded local 1.0.6 must not be confused with the baseline
    assert inv["interim"]["working"]["same-follow-up-twice"]["version"] == "1.0.6"
    assert got["same-follow-up-twice"] == "1.0.5"


def test_interim_world_component_count_recorded_as_observed(tmp_path):
    w = inventory(tmp_path)["interim"]["world_yaml"]
    # Observed in the LOCAL world.yaml (version 1.0.4). Whether this equals the submitted world is OI-02.
    assert w["version"] == "1.0.4" and w["components"] == 34


def test_inventory_contains_no_secret_values(tmp_path):
    sys.path.insert(0, str(ROOT / "tools"))
    import secret_scan
    inventory(tmp_path)  # writes inv.json into tmp_path, which is then scanned
    found, _ = secret_scan.scan(tmp_path)
    assert found == []
