"""Runtime file-access boundary (M0 correction 1: runtime agents cannot reach sealed evaluation criteria).

Every runtime file read in src/opdesk goes through runtime_open(); tests/m0 checks that no other module in src/opdesk
calls open() or Path.read_* directly. runtime_open refuses:
  - anything outside the allowed runtime roots (the repository's runtime folders and the run's data folder);
  - any path whose resolved location is inside the evaluator fixture root (symlinks and '..' are resolved first);
  - any file named sealed.yaml or rubric.yaml, wherever it is.
This is a code boundary. The OS boundary is tools/runtime_jail.sh, which hides the fixture root entirely.
"""
import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FORBIDDEN_NAMES = {"sealed.yaml", "rubric.yaml"}


class RuntimeAccessDenied(PermissionError):
    pass


def _fixture_roots():
    # The runtime knows only that this area is forbidden; it has no way to load from it.
    roots = {Path.home() / "trp2-week3-fixtures"}
    if os.environ.get("OPDESK_FIXTURES"):
        roots.add(Path(os.environ["OPDESK_FIXTURES"]).expanduser())
    return [r.resolve() for r in roots]


def allowed_roots():
    roots = [REPO / d for d in ("market", "memory", "traces", "evals", "registries", "data")]
    if os.environ.get("OPDESK_DATA_DIR"):
        roots.append(Path(os.environ["OPDESK_DATA_DIR"]).expanduser())
    return [r.resolve() for r in roots]


def check(path) -> Path:
    p = Path(path).expanduser().resolve()
    if p.name in FORBIDDEN_NAMES:
        raise RuntimeAccessDenied(f"evaluation file refused: {p.name}")
    for fr in _fixture_roots():
        if p == fr or fr in p.parents:
            raise RuntimeAccessDenied("evaluator fixture area refused")
    if not any(p == r or r in p.parents for r in allowed_roots()):
        raise RuntimeAccessDenied(f"outside runtime roots: {p}")
    return p


def runtime_open(path, mode="r", **kw):
    if any(c in mode for c in "wax+"):
        raise RuntimeAccessDenied("runtime_open is read-only; writes go through the executor/stores")
    return open(check(path), mode, **kw)
