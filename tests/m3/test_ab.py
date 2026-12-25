"""Regression tests for redirected owner credentials and post-claim vetoes."""
import pytest

from m3.conftest import NOW, ScriptedClient
from opdesk import approvals, owner, paths
from opdesk.agents import records


def test_dangling_key_redirect(tmp_path, monkeypatch):
    monkeypatch.setenv("OPDESK_DATA_DIR", str(tmp_path))
    key = tmp_path / "owner" / "owner.key"
    key.parent.mkdir()
    target = tmp_path / "ordinary"
    key.symlink_to(target)
    with pytest.raises(owner.OwnerAuthError):
        owner.init_key(tmp_path)
    assert not target.exists()


@pytest.mark.parametrize("via", ["key", "target", "alias"])
def test_existing_key_redirect(env, via):
    root = env.op.dir
    key = root / "owner" / "owner.key"
    target = key.rename(root / "ordinary")
    key.symlink_to(target)
    alias = root / "alias"
    alias.symlink_to(target)
    assert target.stat().st_nlink == 1
    with pytest.raises(paths.RuntimeAccessDenied):
        with paths.runtime_open({"key": key, "target": target, "alias": alias}[via]):
            pass
    with pytest.raises(owner.OwnerAuthError):
        owner.sign(root, ("example",))


@pytest.mark.parametrize("veto", ["revoke", "opt_out", "checker"])
def test_same_clock_veto(env, monkeypatch, veto):
    p = env.proposal()
    aid = env.ready(p)
    env.outbox.admit(p, NOW, aid)
    call = env.outbox._call

    def intervene(*args):
        assert not env.c.in_transaction
        assert env.c.execute("SELECT state FROM outbox").fetchone()[0] == "claimed"
        if veto == "revoke":
            h = env.c.execute("SELECT action_hash FROM approval_requests WHERE approval_id=?", (aid,)).fetchone()[0]
            proof = env.sign(("revoke", aid, h, "changed mind"))
            assert approvals.revoke(env.c, env.op.dir, aid, proof, "changed mind")
        elif veto == "opt_out":
            records.record_opt_out(env.c, p.run_id, p.person_id, NOW, "unsubscribe")
        else:
            client = ScriptedClient(['{"verdict":"fail","reasons":["unsupported"]}'])
            assert env.check_pass(p, client)[0] == "fail"
        assert not env.c.in_transaction
        return call(*args)

    monkeypatch.setattr(env.outbox, "_call", intervene)
    key = env.outbox.dispatch_one(NOW)
    assert env.sent() == 0
    row = env.c.execute("SELECT state, claim_owner FROM outbox WHERE action_key=?", (key,)).fetchone()
    assert tuple(row) == ("held", None)
    assert env.c.execute("SELECT outcome FROM outbox_attempts WHERE action_key=?", (key,)).fetchone()[0] == "not_sent"
    assert not env.c.execute("SELECT 1 FROM contact_events WHERE ref=? AND direction='out'", (key,)).fetchone()
