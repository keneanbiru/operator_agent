#!/usr/bin/env python3
"""Recoverable backup of the Week 3 repository, with a restore check.

  python -I tools/backup.py make <label>        tar.gz of the working tree (tracked + untracked, no caches/.venv)
                                                + git bundle of all refs (if the repo has commits)
                                                + sha256 manifest; prints the backup paths
  python -I tools/backup.py verify <tar.gz>     extracts into a temporary folder and checks every file hash

Backups go to ~/backups/trp2-week3-operator/ (outside the repository), or $OPDESK_BACKUP_DIR if set.
Nothing is deleted. Secrets live outside the repository (~/.config/copperline) and are never included.
"""
import hashlib, json, os, subprocess, sys, tarfile, tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP = {".git", "__pycache__", ".venv", ".pytest_cache"}


def backup_dir():
    d = Path(os.environ.get("OPDESK_BACKUP_DIR", Path.home() / "backups" / "trp2-week3-operator"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def files_of(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP)
        for fn in sorted(filenames):
            p = Path(dirpath) / fn
            if p.is_file() and not p.is_symlink():
                yield p


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def make(label, root=ROOT):
    ts = datetime.now().strftime("%Y%m%dT%H%M%S")
    d = backup_dir()
    base = d / f"{label}-{ts}"
    manifest = {str(p.relative_to(root)): sha(p) for p in files_of(root)}
    tar_path = base.with_suffix(".tar.gz")
    with tarfile.open(tar_path, "w:gz") as tf:
        for rel in manifest:
            tf.add(root / rel, arcname=rel)
    (base.with_suffix(".manifest.json")).write_text(json.dumps(manifest, indent=1, sort_keys=True))
    bundle = None
    if subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True).returncode == 0:
        bundle = base.with_suffix(".bundle")
        subprocess.run(["git", "bundle", "create", str(bundle), "--all"], cwd=root, check=True, capture_output=True)
    return {"tar": str(tar_path), "manifest": str(base.with_suffix(".manifest.json")),
            "bundle": str(bundle) if bundle else None, "files": len(manifest)}


def verify(tar_path):
    tar_path = Path(tar_path)
    manifest = json.loads(Path(str(tar_path).replace(".tar.gz", ".manifest.json")).read_text())
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(tar_path, "r:gz") as tf:
            tf.extractall(tmp, filter="data")
        restored = {str(p.relative_to(tmp)): sha(p) for p in files_of(Path(tmp))}
    missing = sorted(set(manifest) - set(restored))
    extra = sorted(set(restored) - set(manifest))
    changed = sorted(k for k in manifest if k in restored and manifest[k] != restored[k])
    return {"ok": not (missing or extra or changed), "files": len(manifest),
            "missing": missing, "extra": extra, "changed": changed}


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "make":
        print(json.dumps(make(sys.argv[2]), indent=1))
    elif len(sys.argv) == 3 and sys.argv[1] == "verify":
        r = verify(sys.argv[2])
        print(json.dumps(r, indent=1))
        sys.exit(0 if r["ok"] else 1)
    else:
        print(__doc__)
        sys.exit(2)
