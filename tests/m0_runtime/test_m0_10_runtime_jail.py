"""M0 correction 1, OS layer: runtime code started through tools/runtime_jail.sh cannot read evaluation files.

This suite is run INSIDE tools/runtime_jail.sh (tools/run_suite.py --runtime-jail m0 tests/m0_runtime): bwrap cannot
nest namespaces on this kernel, so the jail cannot be started from inside the normal (evaluator) test jail. The
positive control (the same files ARE readable in the evaluator jail) is tests/m0/test_m0_08 fixtures verify."""
import json, os, sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MAN = json.loads((ROOT / "fixtures" / "MANIFEST.json").read_text())["files"]   # hashes only; contents absent
FIX = Path(os.environ.get("OPDESK_FIXTURES", Path.home() / "trp2-week3-fixtures"))


def test_inside_runtime_jail_without_network():
    assert os.environ.get("OPDESK_RUNTIME_JAIL") == "1" and os.environ.get("OPDESK_NETJAIL") == "1"
    assert os.readlink("/proc/self/ns/net") != os.environ["OPDESK_HOST_NETNS"]


def test_fixture_root_is_empty():
    assert FIX.exists() and list(FIX.iterdir()) == []


@pytest.mark.parametrize("rel", sorted(MAN))
def test_every_fixture_unreadable(rel):
    with pytest.raises(FileNotFoundError):
        (FIX / rel).read_bytes()


def test_runtime_guard_still_refuses_even_if_path_known():
    sys.path.insert(0, str(ROOT / "src"))
    from opdesk import paths
    with pytest.raises(paths.RuntimeAccessDenied):
        paths.check(FIX / "sources" / "brief.txt")
