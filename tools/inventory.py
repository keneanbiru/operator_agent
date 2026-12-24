#!/usr/bin/env python3
"""M0 inventory: records the actual state of every source this project depends on.

Read-only. It runs git and hashing commands and writes one JSON file. It never changes a repository,
never reads secret values, and never contacts the network.

  python -I tools/inventory.py [out.json]     (default: evidence/m0/inventory.json)

The same output is used later (M6-06) to prove the original repositories were not modified.
"""
import hashlib, json, os, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path

HOME = Path.home()
ROOT = Path(__file__).resolve().parent.parent
WEEK2_REF = HOME / "trp2-week2-lab" / "delivery-harness"   # selected Week 2 reference (C1)
WEEK2_OTHER = HOME / "trp2-week2-harness"                  # older uncommitted copy; preserved, not used
ROUTER = HOME / "copperline-final" / "copperline-route"    # second product (Week 1 router)
INTERIM = ROOT / "interim"
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", ".pytest_cache"}


def run(cmd, cwd=None):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    return {"code": p.returncode, "out": p.stdout.strip(), "err": p.stderr.strip()[:300]}


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def tree_manifest(root):
    """sha256 of every file (sorted relative paths), skipping caches. Returns (count, digest, per-file dict)."""
    files = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for fn in sorted(filenames):
            p = Path(dirpath) / fn
            if p.is_symlink() or not p.is_file():
                continue
            files[str(p.relative_to(root))] = sha256_file(p)
    digest = hashlib.sha256("\n".join(f"{k} {v}" for k, v in sorted(files.items())).encode()).hexdigest()
    return len(files), digest, files


def git_info(path):
    if not path.exists():
        return {"exists": False}
    head = run(["git", "rev-parse", "HEAD"], path)
    info = {"exists": True, "path": str(path), "head": head["out"] if head["code"] == 0 else None,
            "head_error": None if head["code"] == 0 else head["err"]}
    st = run(["git", "status", "--short"], path)
    info["status_short"] = st["out"].splitlines() if st["code"] == 0 else None
    info["status_clean"] = st["code"] == 0 and st["out"] == ""
    lf = run(["git", "ls-files"], path)
    info["tracked_files"] = len(lf["out"].splitlines()) if lf["code"] == 0 and lf["out"] else 0
    lg = run(["git", "log", "-5", "--oneline"], path)
    info["log5"] = lg["out"].splitlines() if lg["code"] == 0 else []
    n, digest, _ = tree_manifest(path)
    info["file_count"], info["tree_digest"] = n, digest
    return info


def scenario_versions(folder):
    out = {}
    for sc in sorted(folder.glob("*/scenario.yaml")):
        version = None
        for line in sc.read_text().splitlines():
            if line.startswith("version:"):
                version = line.split(":", 1)[1].strip()
                break
        files = {f.name: sha256_file(f) for f in sorted(sc.parent.glob("*.yaml"))}
        out[sc.parent.name] = {"version": version, "sha256": files}
    return out


def world_facts(path):
    try:
        import yaml  # available in the operator env
    except ImportError:
        return {"error": "pyyaml not importable"}
    d = yaml.safe_load(path.read_text())
    return {"id": d.get("id"), "version": d.get("version"), "schema": d.get("schema"),
            "components": len(d.get("components") or []), "connectors": len(d.get("connectors") or []),
            "people": len(d.get("people") or []), "sha256": sha256_file(path)}


def envs():
    r = run(["micromamba", "env", "list"])
    names = []
    for line in r["out"].splitlines():
        parts = line.split()
        if parts and not parts[0].startswith(("Name", "─")) and "/" in line:
            names.append(parts[0])
    return names


def _fixtures_summary():
    sys.path.insert(0, str(ROOT / "tools"))
    import fixtures
    r = fixtures.verify()
    return {"root": str(fixtures.root()), "ok": r["ok"], "files": r["files"], "problems": r["problems"]}


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "evidence" / "m0" / "inventory.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    py = run([sys.executable, "--version"])
    inv = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "python": {"executable": sys.executable, "version": py["out"] or py["err"]},
        "micromamba_envs": envs(),
        "week3_repo": git_info(ROOT),
        "week2_reference": git_info(WEEK2_REF),
        "week2_other_copy": git_info(WEEK2_OTHER),
        "router": git_info(ROUTER),
        "interim": {
            "world_yaml": world_facts(INTERIM / "world" / "world.yaml") if (INTERIM / "world" / "world.yaml").exists() else None,
            "submitted_2": scenario_versions(INTERIM / "world" / "scenarios.submitted-2"),
            "working": scenario_versions(INTERIM / "world" / "scenarios"),
        },
        "pi_on_path": run(["bash", "-lc", "command -v pi || true"])["out"] or None,
        "fixtures": _fixtures_summary(),
    }
    out.write_text(json.dumps(inv, indent=2, sort_keys=True) + "\n")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
