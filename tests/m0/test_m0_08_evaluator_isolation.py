"""M0 correction 1: course documents and sealed/rubric evaluation files live OUTSIDE the repository; their hashes are
pinned; evaluator code loads them through tools/fixtures.py; runtime code cannot reach them (code and OS layers)."""
import hashlib, os, re, subprocess, sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import fixtures  # noqa: E402
from opdesk import paths  # noqa: E402

MAN = fixtures.manifest()
SEALED = [r for r, e in MAN.items() if e["kind"] == "sealed-evaluation" and r.endswith(".yaml")]


def repo_files():
    for p in ROOT.rglob("*"):
        if p.is_file() and ".git" not in p.parts and "__pycache__" not in p.parts:
            yield p


def test_fixture_root_is_outside_repository():
    r = fixtures.root()
    assert ROOT not in r.parents and r != ROOT


def test_all_fixtures_present_with_pinned_hashes():
    v = fixtures.verify()
    assert v["ok"], v["problems"]
    assert v["files"] == 67 and len(SEALED) == 60     # 67 since 25 Dec: + sources/brief-full.txt (OI-01)


def test_tampered_or_missing_fixture_is_refused(tmp_path, monkeypatch):
    import shutil
    shutil.copytree(fixtures.root(), tmp_path / "fx")
    monkeypatch.setenv("OPDESK_FIXTURES", str(tmp_path / "fx"))
    (tmp_path / "fx" / SEALED[0]).write_text("tampered")
    with pytest.raises(fixtures.FixtureError, match="changed"):
        fixtures.read_bytes(SEALED[0])
    (tmp_path / "fx" / SEALED[1]).unlink()
    with pytest.raises(fixtures.FixtureError, match="missing"):
        fixtures.read_bytes(SEALED[1])
    with pytest.raises(fixtures.FixtureError, match="not in manifest"):
        fixtures.read_bytes("interim-eval/invented.yaml")


def test_no_repository_file_equals_or_quotes_a_sealed_file():
    """Content check, not names: no repo file has a sealed file's hash, and no distinctive sealed line (>= 40 chars,
    not also present in that scenario's PUBLIC half) appears in any repo file."""
    sealed_hashes = {MAN[r]["sha256"] for r in SEALED}
    lines = set()
    for rel in SEALED:
        public = ROOT / "interim" / "world" / Path(rel).relative_to("interim-eval").parent / "scenario.yaml"
        pub = public.read_text() if public.exists() else ""
        for l in fixtures.read_text(rel).splitlines():
            l = l.strip().strip("-").strip()
            if len(l) >= 40 and l not in pub:
                lines.add(l)
    assert len(lines) > 100   # sanity: there is real sealed content to look for
    hits = []
    for p in repo_files():
        data = p.read_bytes()
        if hashlib.sha256(data).hexdigest() in sealed_hashes:
            hits.append((str(p), "identical to a sealed file"))
            continue
        text = data.decode(errors="ignore")
        for l in lines:
            if l in text:
                hits.append((str(p.relative_to(ROOT)), l[:60]))
                break
    assert hits == []


def test_runtime_package_has_no_route_to_fixtures():
    allowed_mentions = {"paths.py"}   # only the refusal list may name the area
    for p in (ROOT / "src" / "opdesk").rglob("*.py"):
        t = p.read_text()
        assert "import fixtures" not in t and "tools.fixtures" not in t and "from fixtures" not in t, p
        if p.name not in allowed_mentions:
            assert not re.search(r"trp2-week3-fixtures|OPDESK_FIXTURES|sealed\.yaml|rubric\.yaml", t), p


def test_runtime_package_reads_files_only_through_runtime_open():
    for p in (ROOT / "src" / "opdesk").rglob("*.py"):
        if p.name == "paths.py":
            continue
        t = p.read_text()
        assert not re.search(r"(?<![\w.])open\(|\.read_text\(|\.read_bytes\(|io\.open\(", t), p


@pytest.fixture
def market_dir():
    d = ROOT / "market" / "_m0_test"
    d.mkdir(exist_ok=True)
    yield d
    for p in sorted(d.rglob("*"), reverse=True):
        p.unlink() if p.is_file() or p.is_symlink() else p.rmdir()
    d.rmdir()


def test_runtime_open_allows_normal_market_file(market_dir):
    (market_dir / "prospect.json").write_text("{}")
    with paths.runtime_open(market_dir / "prospect.json") as f:
        assert f.read() == "{}"


@pytest.mark.parametrize("case", ["sealed_name_in_allowed_root", "fixture_path", "symlink_to_fixture",
                                  "dotdot_traversal", "outside_roots", "write_mode"])
def test_runtime_open_refuses(market_dir, case):
    target = fixtures.root() / SEALED[0]
    if case == "sealed_name_in_allowed_root":
        (market_dir / "sealed.yaml").write_text("x"); p = market_dir / "sealed.yaml"
    elif case == "fixture_path":
        p = target
    elif case == "symlink_to_fixture":
        (market_dir / "innocent.txt").symlink_to(target); p = market_dir / "innocent.txt"
    elif case == "dotdot_traversal":
        p = market_dir / ".." / ".." / ".." / "trp2-week3-fixtures" / "sources" / "brief.txt"
    elif case == "outside_roots":
        p = Path.home() / ".config" / "copperline" / "keys.env"
    else:
        p = market_dir / "new.txt"
    with pytest.raises(paths.RuntimeAccessDenied):
        with paths.runtime_open(p, "w" if case == "write_mode" else "r"):
            pass


def test_fixture_area_refused_even_if_configured_as_runtime_data_dir(monkeypatch):
    """The fixture check must stand on its own: even if a misconfiguration made the fixture root an allowed runtime
    folder (OPDESK_DATA_DIR), reads there are refused."""
    monkeypatch.setenv("OPDESK_DATA_DIR", str(fixtures.root()))
    with pytest.raises(paths.RuntimeAccessDenied, match="fixture"):
        paths.check(fixtures.root() / "sources" / "brief.txt")


def test_evaluator_jail_can_read_fixtures_positive_control():
    """Positive control for tests/m0_runtime (which runs in the runtime jail and must NOT see these files):
    this suite runs in the evaluator jail, and the very file the runtime suite fails to read is readable here."""
    assert os.environ.get("OPDESK_RUNTIME_JAIL") != "1"
    assert (fixtures.root() / "sources" / "brief.txt").read_bytes()[:4] == b"TRP2"
