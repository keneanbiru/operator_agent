"""M0-05: product claim evidence inventoried; unsupported claims disabled; routing-off test and harness capacity
prerequisites identified. Evidence paths are checked inside the pinned commits with `git cat-file -e` (read-only)."""
import shutil, subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CLAIMS = yaml.safe_load((ROOT / "docs" / "product-claims.yaml").read_text())["products"]


def exists_at(repo, commit, path):
    return subprocess.run(["git", "cat-file", "-e", f"{commit}:{path}"], cwd=Path(repo).expanduser(),
                          capture_output=True).returncode == 0


def test_every_evidence_path_exists_at_pinned_commit():
    missing = []
    for pid, p in CLAIMS.items():
        for c in p["claims"]:
            for e in c["evidence"]:
                if not exists_at(p["repo"], p["commit"], e):
                    missing.append((pid, c["id"], e))
    assert missing == []


def test_usable_claims_have_evidence_and_disabled_have_reasons():
    for p in CLAIMS.values():
        for c in p["claims"]:
            assert c["prospect_use"] in {"allowed_with_limits", "internal_only", "disabled"}
            if c["prospect_use"] == "disabled":
                assert c.get("reason"), c["id"]
            else:
                assert c["evidence"], c["id"]


def test_known_unsupported_claims_are_disabled():
    by_id = {c["id"]: c for p in CLAIMS.values() for c in p["claims"]}
    assert by_id["R-ratelimit"]["prospect_use"] == "disabled"   # D07
    assert by_id["H-X1"]["prospect_use"] == "disabled"          # harness not safe unattended
    assert "not HEAD" in by_id["R-results"]["limits"]


def test_claims_match_week2_claims_file_numbering():
    """The H1-H10 inventory must cover exactly the 10 numbered claims in the Week 2 CLAIMS.md at ffb229d."""
    p = CLAIMS["delivery-harness"]
    text = subprocess.run(["git", "show", f"{p['commit']}:CLAIMS.md"], cwd=Path(p["repo"]).expanduser(),
                          capture_output=True, text=True, check=True).stdout
    numbered = [l for l in text.splitlines() if l.startswith("| ") and l.split("|")[1].strip().isdigit()]
    assert len(numbered) == 10
    assert {c["id"] for c in p["claims"]} >= {f"H{i}" for i in range(1, 11)}


def test_prerequisites_recorded_match_this_machine():
    pre = CLAIMS["copperline-route"]["capacity_prerequisites"]["pi_1_9_1"]
    assert (shutil.which("pi") is None) == ("not on PATH" in pre)
    h = CLAIMS["delivery-harness"]["capacity_prerequisites"]
    assert (shutil.which("codex") is not None) == ("present" in h["codex_cli"])
    assert (shutil.which("bwrap") is not None) == ("present" in h["bwrap"])
