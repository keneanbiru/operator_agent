#!/usr/bin/env python3
"""Evaluator-side: runs interim/tools/regress.py (unchanged) on a temporary combined copy of the interim world:
public halves from the repository + sealed/rubric halves loaded through tools/fixtures.py (hash-checked).
The combined copy lives only in a temporary folder and is deleted afterwards.
  python -I tools/run_interim_regress.py [scenarios-folder-name]   (default: scenarios, the working set)
"""
import shutil, subprocess, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixtures  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def main():
    folder = sys.argv[1] if len(sys.argv) > 1 else "scenarios"
    with tempfile.TemporaryDirectory() as tmp:
        world = Path(tmp) / "world"
        world.mkdir()
        shutil.copy(ROOT / "interim" / "world" / "world.yaml", world / "world.yaml")
        shutil.copytree(ROOT / "interim" / "world" / folder, world / "scenarios")
        for rel in fixtures.manifest():
            prefix = f"interim-eval/{folder}/"
            if rel.startswith(prefix):
                dest = world / "scenarios" / rel[len(prefix):]
                dest.write_bytes(fixtures.read_bytes(rel))
        r = subprocess.run([sys.executable, "-I", str(ROOT / "interim" / "tools" / "regress.py"), str(world)])
        sys.exit(r.returncode)


if __name__ == "__main__":
    main()
