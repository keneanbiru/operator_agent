"""M0-06: the test environment cannot write to the live world; secrets absent from logs and repo; issue register and
required artifact skeleton committed."""
import http.server, socket, subprocess, sys, threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import secret_scan  # noqa: E402
from opdesk import mode  # noqa: E402
from conftest import BlockedNetwork  # noqa: E402


# ---- live-write guard -------------------------------------------------------------------------------------------
def test_default_mode_is_unit_test_and_live_write_refused():
    assert mode.current_mode() is mode.Mode.UNIT_TEST
    with pytest.raises(mode.LiveWriteForbidden):
        mode.require_live_write("send mail")


@pytest.mark.parametrize("m,flag", [("LOCAL_SIM", None), ("LOCAL_SIM", mode.LIVE_APPROVAL_VALUE),
                                    ("SIM_HOURS", None), ("SIM_HOURS", "yes"), ("garbage", mode.LIVE_APPROVAL_VALUE),
                                    ("", mode.LIVE_APPROVAL_VALUE)])
def test_live_write_refused_unless_both_settings(monkeypatch, m, flag):
    monkeypatch.setenv("OPDESK_MODE", m)
    if flag is None:
        monkeypatch.delenv("OPDESK_LIVE_WRITES", raising=False)
    else:
        monkeypatch.setenv("OPDESK_LIVE_WRITES", flag)
    with pytest.raises(mode.LiveWriteForbidden):
        mode.require_live_write("x")


def test_live_write_allowed_only_with_explicit_approval(monkeypatch):
    monkeypatch.setenv("OPDESK_MODE", "SIM_HOURS")
    monkeypatch.setenv("OPDESK_LIVE_WRITES", mode.LIVE_APPROVAL_VALUE)
    mode.require_live_write("x")  # does not raise


def test_unknown_mode_falls_back_to_unit_test(monkeypatch):
    monkeypatch.setenv("OPDESK_MODE", "PRODUCTION")
    assert mode.current_mode() is mode.Mode.UNIT_TEST


# ---- network block in tests -------------------------------------------------------------------------------------
def test_outbound_connect_blocked():
    s = socket.socket()
    try:
        with pytest.raises(BlockedNetwork):
            s.connect(("1.1.1.1", 443))
    finally:
        s.close()


def test_dns_blocked_for_sim_hours():
    with pytest.raises(BlockedNetwork):
        socket.getaddrinfo("simhours.10academy.org", 443)


def test_httpx_to_live_world_blocked():
    import httpx
    with pytest.raises(Exception) as e:
        httpx.get("https://simhours.10academy.org/api/mcp/relay", timeout=5)
    assert "blocked" in str(e.value).lower()


def test_loopback_still_works():
    srv = http.server.HTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler)
    t = threading.Thread(target=srv.handle_request, daemon=True)
    t.start()
    s = socket.create_connection(("127.0.0.1", srv.server_address[1]), timeout=5)
    s.close()
    srv.server_close()


# ---- secret scan -------------------------------------------------------------------------------------------------
def test_secret_scan_loads_real_values():
    vals = secret_scan.real_values()
    names = {k.split(":")[1] for k in vals if k.endswith("_KEY") or "TOKEN" in k}
    assert {"OPENROUTER_API_KEY", "GITHUB_BOT_TOKEN", "SIMHOURS_RELAY_KEY"} <= names


def test_repository_and_evidence_free_of_secrets():
    found, n = secret_scan.scan(ROOT)
    assert n > 0 and found == [], found


def test_planted_key_shape_detected(tmp_path):
    (tmp_path / "log.txt").write_text("token sk-or-v1-" + "0" * 40 + "\n")
    found, _ = secret_scan.scan(tmp_path)
    assert found and "openrouter" in found[0][1]


def test_planted_real_value_detected(tmp_path, monkeypatch):
    fake = b"FAKE-SECRET-VALUE-FOR-TEST-123456"
    monkeypatch.setattr(secret_scan, "real_values", lambda: {"keys.env:FAKE": fake})
    (tmp_path / "trace.jsonl").write_bytes(b'{"x":"' + fake + b'"}')
    found, _ = secret_scan.scan(tmp_path)
    assert found == [(str(tmp_path / "trace.jsonl"), "real value of keys.env:FAKE")]


# ---- skeleton and issue register committed ---------------------------------------------------------------------
REQUIRED_ROOT = ["README.md", "OFFER.md", "RULES.md", "ARCHITECTURE.md", "CONTEXT.md", "AUTONOMY.md", "FAILURES.md",
                 "RESULTS.md", "CLAIMS.md"]
REQUIRED_DIRS = ["market", "memory", "traces", "evals", "src", "tests", "migrations", "docs", "evidence"]
REQUIRED_DOCS = ["docs/decisions.md", "docs/open-issues.md", "docs/runbook.md", "docs/milestones.md",
                 "docs/traceability.yaml", "docs/product-claims.yaml"]


def tracked():
    r = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, "repository not initialised"
    return set(r.stdout.split())


def test_required_artifacts_exist_and_are_committed():
    t = tracked()
    for f in REQUIRED_ROOT + REQUIRED_DOCS:
        assert f in t, f"{f} not committed"
    for d in REQUIRED_DIRS:
        assert any(x.startswith(d + "/") for x in t), f"{d}/ has nothing committed"


# Files that a milestone has turned into real, checkable content (no longer skeletons). Each must PROVE it: it is
# regenerated from its source and compared byte for byte, so it cannot pretend either.
GENERATED = {"RULES.md": ["tools/gen_rules.py", "--check"]}       # M2: generated from registries/rules.yaml
GENERATED["OFFER.md"] = ["tools/gen_offer.py", "--check"]
GENERATED["CONTEXT.md"] = GENERATED["CLAIMS.md"] = ["tools/gen_m4.py", "--check"]
# M6: hand-written documents prove themselves differently: every path and test they cite exists and they keep their
# page limit (tools/doc_check.py); their factual lines cite evidence files that the checks above and in tests/m6 test.
WRITTEN = {"ARCHITECTURE.md", "AUTONOMY.md", "FAILURES.md", "RESULTS.md"}      # RESULTS.md written from the graded runs (26 Dec)


def test_skeletons_do_not_pretend_to_be_results():
    for f in REQUIRED_ROOT[1:]:
        text = (ROOT / f).read_text()
        if f in GENERATED:
            r = subprocess.run([sys.executable, "-I", *GENERATED[f]], cwd=ROOT, capture_output=True, text=True)
            assert r.returncode == 0, f"{f} is not exactly what its generator produces: {r.stdout}{r.stderr}"
            assert "skeleton only" not in text.lower(), f
        elif f in WRITTEN:
            r = subprocess.run([sys.executable, "-I", "tools/doc_check.py", f], cwd=ROOT, capture_output=True, text=True)
            assert r.returncode == 0, f"{f}: {r.stdout}{r.stderr}"
            assert "skeleton only" not in text.lower(), f
        else:
            assert "skeleton only" in text.lower(), f


def test_issue_register_has_open_items_with_gates():
    text = (ROOT / "docs" / "open-issues.md").read_text()
    rows = [l for l in text.splitlines() if l.startswith("| OI-")]
    assert len(rows) >= 10
    assert all(len(l.split("|")) >= 9 for l in rows)


def test_no_secrets_or_sealed_halves_tracked():
    t = tracked()
    assert not [f for f in t if f.endswith((".env", "auth.json", ".db"))]
    assert not [f for f in t if f.endswith(("sealed.yaml", "rubric.yaml"))]
    assert not [f for f in t if f.startswith("docs/sources/") and f != "docs/sources/README.md"]


def test_no_evaluation_or_course_files_anywhere_in_working_tree():
    """Correction 1: not just untracked, physically absent from the repository folder (incl. untracked files)."""
    bad = [str(p.relative_to(ROOT)) for p in ROOT.rglob("*") if p.is_file() and ".git" not in p.parts and (
        p.name in ("sealed.yaml", "rubric.yaml") or p.suffix in (".zip", ".pptx", ".pdf")
        or (p.parent == ROOT / "docs" / "sources" and p.name != "README.md"))]
    assert bad == []
