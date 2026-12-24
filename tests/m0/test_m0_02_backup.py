"""M0-02: backup restores tracked and untracked files; original repos unchanged.

Positive: a real git repo with a commit, an untracked file and a nested folder is backed up and restored (tar and bundle).
Negative: a tampered archive, a missing file and an extra file are each detected.
Preservation: the original repositories' content digests equal the M0 baseline."""
import json, os, subprocess, sys, tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import backup  # noqa: E402
import inventory  # noqa: E402


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("OPDESK_BACKUP_DIR", str(tmp_path / "backups"))
    r = tmp_path / "repo"
    (r / "sub").mkdir(parents=True)
    (r / "tracked.txt").write_text("tracked\n")
    (r / "sub" / "deep.bin").write_bytes(bytes(range(256)))
    subprocess.run(["git", "init", "-q"], cwd=r, check=True)
    subprocess.run(["git", "add", "."], cwd=r, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c1"], cwd=r, check=True)
    (r / "untracked.txt").write_text("not committed\n")
    return r


def test_backup_then_restore_matches_every_file(repo):
    b = backup.make("t", root=repo)
    assert b["files"] == 3 and Path(b["tar"]).exists() and Path(b["bundle"]).exists()
    r = backup.verify(b["tar"])
    assert r["ok"], r


def test_bundle_restores_commit_history(repo, tmp_path):
    b = backup.make("t", root=repo)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
    subprocess.run(["git", "clone", "-q", b["bundle"], str(tmp_path / "clone")], check=True)
    got = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path / "clone", capture_output=True, text=True).stdout.strip()
    assert got == head


def _rewrite(tar_path, mutate):
    members = {}
    with tarfile.open(tar_path) as tf:
        for m in tf.getmembers():
            members[m.name] = tf.extractfile(m).read()
    mutate(members)
    with tarfile.open(tar_path, "w:gz") as tf:
        for name, data in members.items():
            p = Path(tar_path).parent / "_tmp"
            p.write_bytes(data)
            tf.add(p, arcname=name)
            p.unlink()


@pytest.mark.parametrize("kind", ["changed", "missing", "extra"])
def test_tampered_backup_is_detected(repo, kind):
    b = backup.make("t", root=repo)
    if kind == "changed":
        _rewrite(b["tar"], lambda m: m.__setitem__("tracked.txt", b"evil\n"))
    elif kind == "missing":
        _rewrite(b["tar"], lambda m: m.pop("untracked.txt"))
    else:
        _rewrite(b["tar"], lambda m: m.__setitem__("planted.txt", b"x"))
    r = backup.verify(b["tar"])
    assert not r["ok"] and r[kind], r


def test_original_repositories_unchanged_since_m0_baseline():
    base = json.loads((ROOT / "evidence" / "m0" / "baseline-originals.json").read_text())
    for key, path in [("week2_reference", inventory.WEEK2_REF), ("week2_other_copy", inventory.WEEK2_OTHER),
                      ("router", inventory.ROUTER)]:
        now = inventory.git_info(path)
        assert now["head"] == base[key]["head"], key
        assert now["tree_digest"] == base[key]["tree_digest"], f"{key} content changed since M0 baseline"
        assert now["file_count"] == base[key]["file_count"], key
