"""OI-16 (per milestone): the operator server runs inside the runtime jail, works, and cannot see the fixture area."""
import os, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tests.m1.helpers import Proc, start_args, tool, driver    # noqa: E402

FIX = Path(os.environ.get("OPDESK_FIXTURES") or Path.home() / "trp2-week3-fixtures")


def test_server_in_runtime_jail_works_and_sees_no_fixtures(tmp_path):
    assert os.environ.get("OPDESK_RUNTIME_JAIL") == "1"
    p = Proc(tmp_path)
    try:
        assert tool(p.url, "describe")["contract"] == "operator"
        assert tool(p.url, "start_session", start_args())["accepted"] is True
        assert list(FIX.iterdir()) == []
        r = driver(tmp_path, f"import pathlib; print(sorted(pathlib.Path({str(FIX)!r}).rglob('*')))")
        assert r.stdout.strip() == "[]", r.stdout + r.stderr
        env_of_server = (Path("/proc") / str(p.p.pid) / "environ").read_bytes()
        assert b"OPDESK_RUNTIME_JAIL=1" in env_of_server
    finally:
        p.kill()
