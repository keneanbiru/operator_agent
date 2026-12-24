#!/usr/bin/env python3
"""Evaluator/developer-side loader for files kept OUTSIDE the repository (course sources, sealed and rubric halves).

Runtime code (src/opdesk) must never import this module or read these files; tests enforce that.

Location: $OPDESK_FIXTURES, else ~/trp2-week3-fixtures. Every read is checked against fixtures/MANIFEST.json
(sha256 and size). A missing or changed file raises FixtureError; nothing is silently substituted.

  python -I tools/fixtures.py verify      check every file in the manifest
"""
import hashlib, json, os, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "fixtures" / "MANIFEST.json"


class FixtureError(RuntimeError):
    pass


def root() -> Path:
    return Path(os.environ.get("OPDESK_FIXTURES", Path.home() / "trp2-week3-fixtures")).expanduser().resolve()


def manifest() -> dict:
    return json.loads(MANIFEST.read_text())["files"]


def read_bytes(rel: str) -> bytes:
    entry = manifest().get(rel)
    if entry is None:
        raise FixtureError(f"not in manifest: {rel}")
    p = root() / rel
    if not p.is_file():
        raise FixtureError(f"fixture missing: {p} (see docs/fixtures.md)")
    data = p.read_bytes()
    if len(data) != entry["bytes"] or hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise FixtureError(f"fixture changed: {rel}")
    return data


def read_text(rel: str) -> str:
    return read_bytes(rel).decode()


def verify() -> dict:
    bad = {}
    for rel in manifest():
        try:
            read_bytes(rel)
        except FixtureError as e:
            bad[rel] = str(e)
    return {"ok": not bad, "files": len(manifest()), "problems": bad}


if __name__ == "__main__":
    if sys.argv[1:] == ["verify"]:
        r = verify(); print(json.dumps(r, indent=1)); sys.exit(0 if r["ok"] else 1)
    print(__doc__); sys.exit(2)
