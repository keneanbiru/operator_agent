"""M6: tools/autonomy_check.py proves AUTONOMY.md from a run's records, and catches each kind of violation.
A short real local cycle is the clean run; each violation is then planted in a copy of its database."""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))


@pytest.fixture(scope="module")
def clean(tmp_path_factory):
    d = tmp_path_factory.mktemp("cycle")
    env = {**os.environ, "OPDESK_DATA_DIR": str(d), "PYTHONPATH": str(ROOT / "src")}
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "sales_cycle.py"), str(d), "--days", "6"], cwd=ROOT,
                       env=env, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-1500:] + r.stderr[-1500:]
    return d


def _copy(clean, tmp_path):
    d = tmp_path / "run"
    d.mkdir()
    for f in ("operator.db", "operator.db-wal", "operator.db-shm"):
        if (clean / f).exists():
            shutil.copy(clean / f, d / f)
    return d


def _plant(d, sql, args=()):
    c = sqlite3.connect(d / "operator.db")
    c.execute(sql, args)
    c.commit()
    c.close()


def test_clean_run_holds_every_line_it_has_records_for(clean):
    import autonomy_check
    res = autonomy_check.check(clean)
    assert res["violations"] == []
    assert res["verdict"]["waits"] == "held" and res["verdict"]["checked"] == "held"
    assert res["verdict"]["gate"] == "held"
    assert res["waits"]["sent"] > 0 and res["alone"]


@pytest.mark.parametrize("line,sql", [
    ("waits", "UPDATE outbox SET approval_id=NULL WHERE rowid=(SELECT rowid FROM outbox WHERE state='sent' AND kind='send_message' LIMIT 1)"),
    ("waits", "UPDATE approval_requests SET revoked_at=1 WHERE approval_id=(SELECT approval_id FROM outbox WHERE state='sent' AND kind='send_message' LIMIT 1)"),
    ("checked", "DELETE FROM checks WHERE action_id=(SELECT action_id FROM outbox WHERE state='sent' AND kind='send_message' LIMIT 1)"),
    ("gate", "UPDATE policy_decisions SET outcome='NEVER' WHERE action_id=(SELECT action_id FROM outbox WHERE state='sent' AND kind='send_message' LIMIT 1)"),
    ("gate", "UPDATE outbox SET person_id='someone' WHERE rowid=(SELECT rowid FROM outbox WHERE state='sent' AND proposal_json IS NULL LIMIT 1)"),
    ("opt_out", "UPDATE people SET opted_out_at_v='2000-01-01T00:00:00Z' WHERE person_id=(SELECT person_id FROM outbox WHERE state='sent' AND kind='send_message' LIMIT 1)"),
    ("paused", "INSERT INTO owner_control_log(key,value,reason,nonce,at) VALUES ('paused','1','test','n-test',0)"),
])
def test_each_planted_violation_is_caught(clean, tmp_path, line, sql):
    import autonomy_check
    d = _copy(clean, tmp_path)
    _plant(d, sql)
    res = autonomy_check.check(d)
    assert res["verdict"][line] == "violated", json.dumps(res["verdict"])


def test_a_line_without_records_is_never_reported_as_held(clean):
    import autonomy_check
    res = autonomy_check.check(clean)
    for line, verdict in res["verdict"].items():
        assert verdict in ("held", "no records", "violated")
    assert res["verdict"]["paused"] == "no records"        # the short cycle never pauses: not a silent pass
