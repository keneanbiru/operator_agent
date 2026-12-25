"""Runtime file-access boundary (M0 correction 1: runtime agents cannot reach sealed evaluation criteria).

Every runtime file read in src/opdesk goes through runtime_open(); tests/m0 checks that no other module in src/opdesk
calls open() or Path.read_* directly. runtime_open refuses:
  - anything outside the allowed runtime roots (the repository's runtime folders and the run's data folder);
  - any path whose resolved location is inside the evaluator fixture root (symlinks and '..' are resolved first);
  - any file named sealed.yaml or rubric.yaml, wherever it is.
This is a code boundary. The OS boundary is tools/runtime_jail.sh, which hides the fixture root entirely.
"""
import os, secrets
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
    if (REPO / "market").resolve() in p.parents and p.suffix in {".yaml", ".yml"}:
        raise RuntimeAccessDenied("private simulator data")
    if p.name == "owner.key" or p.name.startswith("owner.key.tmp"):
        raise RuntimeAccessDenied("private owner credential")
    # A redirected key may have an ordinary basename and only one hard link.
    if p.exists():
        for root in (REPO / "data", Path(os.environ.get("OPDESK_DATA_DIR") or REPO / "data").expanduser()):
            key = root / "owner" / "owner.key"
            if key.exists() and p.samefile(key):
                raise RuntimeAccessDenied("private owner credential")
    if p.name in FORBIDDEN_NAMES:
        raise RuntimeAccessDenied(f"evaluation file refused: {p.name}")
    for fr in _fixture_roots():
        if p == fr or fr in p.parents:
            raise RuntimeAccessDenied("evaluator fixture area refused")
    parents = p.parents
    if data := os.environ.get("OPDESK_DATA_DIR"):
        root = Path(data).expanduser().resolve()
        if p == root or root in parents:
            return p
    if not any(p == r or r in parents for r in allowed_roots()):
        raise RuntimeAccessDenied(f"outside runtime roots: {p}")
    return p


def runtime_open(path, mode="r", **kw):
    if any(c in mode for c in "wax+"):
        raise RuntimeAccessDenied("runtime_open is read-only; writes go through the executor/stores")
    return open(check(path), mode, **kw)


# ---- runtime data folder (M1) -------------------------------------------------------------------------------------
# Runtime state (databases, secrets references, logs) lives in the data folder: $OPDESK_DATA_DIR, else <repo>/data.
# Writes are allowed only inside it, never inside the fixture area, and private files are created with mode 600.

def data_dir() -> Path:
    d = Path(os.environ.get("OPDESK_DATA_DIR") or (REPO / "data")).expanduser().resolve()
    for fr in _fixture_roots():
        if d == fr or fr in d.parents:
            raise RuntimeAccessDenied("data folder may not be inside the evaluator fixture area")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _data_path(path) -> Path:
    p = Path(path).expanduser().resolve()
    d = data_dir()
    if not (p == d or d in p.parents):
        raise RuntimeAccessDenied(f"runtime writes only inside the data folder: {p}")
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def write_private(path, text: str) -> Path:
    """Write a whole file (mode 600) atomically: temp file + rename, so a crash leaves old or new, never half."""
    p = _data_path(path)
    tmp = p.with_name(p.name + f".tmp{os.getpid()}.{secrets.token_hex(6)}")      # unique per writer (review H2)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except BaseException:
        tmp.unlink(missing_ok=True)         # never leave a half-written private file behind (third review N7)
        raise
    dfd = os.open(p.parent, os.O_RDONLY)          # make the rename itself durable
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)
    return p


def append_line(path, text: str) -> None:
    p = _data_path(path)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a") as f:
        f.write(text.rstrip("\n") + "\n")


def read_private(path) -> str:
    p = _data_path(path)
    with open(p) as f:
        return f.read()


def remove_private(path) -> None:
    p = _data_path(path)
    try:
        p.unlink()
    except FileNotFoundError:
        pass


class DataDirBusy(RuntimeError):
    pass


def lock_data_dir():
    """Exclusive, process-lifetime lock on the data folder (fourth review H16): only ONE operator process may serve,
    sweep and recover a data folder. The OS releases it when the process ends, also on a crash."""
    import fcntl
    p = _data_path(data_dir() / "operator.lock")
    fd = os.open(p, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        raise DataDirBusy(f"another operator process is using {p.parent}") from None
    return fd
