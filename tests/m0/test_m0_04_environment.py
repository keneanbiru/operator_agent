"""M0-04: clean isolated install and imports succeed; lockfile and setup reproducible; API signatures inspected
and the behaviours the design depends on actually work in the installed versions (not just importable)."""
import inspect, os, sqlite3, subprocess, sys, venv
from importlib import metadata
from pathlib import Path
from typing import TypedDict

import pytest

ROOT = Path(__file__).resolve().parents[2]
PINS = {"langgraph": "1.3.6", "langgraph-checkpoint": "4.4.2", "langgraph-checkpoint-sqlite": "3.2.0",
        "mcp": "2.4.1", "httpx": "0.29.0", "PyYAML": "6.0.5", "jsonschema": "4.26.0", "pytest": "9.2.0"}


def lock():
    return dict(l.split("==", 1) for l in (ROOT / "requirements.lock").read_text().split() if "==" in l)


def test_python_312():
    assert sys.version_info[:2] == (3, 12)


def test_installed_versions_equal_pins_and_lockfile():
    lk = {k.lower(): v for k, v in lock().items()}
    for name, ver in PINS.items():
        assert metadata.version(name) == ver
        assert lk[name.lower()] == ver


def test_lockfile_has_only_name_version_pins():
    """Regression (M0 failure 1): `pip freeze` wrote `packaging @ file:///home/conda/feedstock_root/...`, a conda
    build path that exists on no other machine, so a clean install failed. Every line must be name==version."""
    lines = [l for l in (ROOT / "requirements.lock").read_text().splitlines() if l.strip()]
    bad = [l for l in lines if "==" not in l or "@" in l or "://" in l]
    assert bad == []


def test_lockfile_matches_environment_exactly():
    installed = {d.metadata["Name"].lower(): d.version for d in metadata.distributions()}
    lk = {k.lower(): v for k, v in lock().items()}
    assert {k: installed.get(k) for k in lk} == lk
    assert set(installed) <= set(lk), f"installed but not locked: {sorted(set(installed) - set(lk))}"


def test_imports():
    from langgraph.graph import StateGraph, START, END  # noqa: F401
    from langgraph.types import Command, interrupt, RetryPolicy  # noqa: F401
    from langgraph.checkpoint.sqlite import SqliteSaver  # noqa: F401
    from mcp import ClientSession  # noqa: F401
    import httpx, yaml, jsonschema  # noqa: F401


def test_api_signatures_we_depend_on():
    from langgraph.graph import StateGraph
    from langgraph.pregel import Pregel
    from langgraph.checkpoint.base import BaseCheckpointSaver
    from langgraph.checkpoint.sqlite import SqliteSaver
    assert "durability" in inspect.signature(Pregel.invoke).parameters
    assert {"checkpointer", "store"} <= set(inspect.signature(StateGraph.compile).parameters)
    assert SqliteSaver.delete_thread is not BaseCheckpointSaver.delete_thread   # real implementation
    assert SqliteSaver.prune is BaseCheckpointSaver.prune                       # NOT implemented for SQLite


class S(TypedDict, total=False):
    n: int
    decision: str


def _graph(saver, side_effects):
    from langgraph.graph import StateGraph, START, END
    from langgraph.types import interrupt

    def work(state):
        side_effects.append("work")
        return {"n": state.get("n", 0) + 1}

    def ask(state):
        d = interrupt({"approval_id": "A1"})   # JSON-serialisable payload, IDs only
        return {"decision": d}

    g = StateGraph(S)
    g.add_node("work", work)
    g.add_node("ask", ask)
    g.add_edge(START, "work")
    g.add_edge("work", "ask")
    g.add_edge("ask", END)
    return g.compile(checkpointer=saver)


def test_sqlite_sync_durability_interrupt_resume_across_new_saver(tmp_path):
    """Behaviour, not presence: state written with durability='sync' survives closing the DB; a NEW saver
    (as after a process restart) resumes the interrupt with Command(resume=...) without re-running 'work'."""
    from langgraph.checkpoint.sqlite import SqliteSaver
    from langgraph.types import Command
    db = tmp_path / "cp.db"
    cfg = {"configurable": {"thread_id": "prospect:p1:workflow:w1"}}
    effects = []
    with SqliteSaver.from_conn_string(str(db)) as saver:
        out = _graph(saver, effects).invoke({"n": 0}, cfg, durability="sync")
        assert "__interrupt__" in out
    with SqliteSaver.from_conn_string(str(db)) as saver2:
        out2 = _graph(saver2, effects).invoke(Command(resume="approved"), cfg, durability="sync")
    assert out2["decision"] == "approved" and out2["n"] == 1
    assert effects == ["work"], "completed node re-ran after restart"


def test_delete_thread_removes_rows_and_other_threads_survive(tmp_path):
    from langgraph.checkpoint.sqlite import SqliteSaver
    db = tmp_path / "cp.db"
    with SqliteSaver.from_conn_string(str(db)) as saver:
        g = _graph(saver, [])
        for t in ("prospect:p1:workflow:w1", "prospect:p2:workflow:w1"):
            g.invoke({"n": 0}, {"configurable": {"thread_id": t}}, durability="sync")
        saver.delete_thread("prospect:p1:workflow:w1")
    con = sqlite3.connect(db)
    for table in ("checkpoints", "writes"):
        rows = dict(con.execute(f"SELECT thread_id, count(*) FROM {table} GROUP BY thread_id").fetchall())
        assert "prospect:p1:workflow:w1" not in rows
    assert dict(con.execute("SELECT thread_id, count(*) FROM checkpoints GROUP BY thread_id").fetchall()).get(
        "prospect:p2:workflow:w1", 0) > 0


def test_prune_not_available_on_sqlite(tmp_path):
    from langgraph.checkpoint.sqlite import SqliteSaver
    with SqliteSaver.from_conn_string(str(tmp_path / "cp.db")) as saver:
        with pytest.raises(NotImplementedError):
            saver.prune(["x"])


@pytest.mark.install
@pytest.mark.slow
def test_clean_install_from_lockfile_in_fresh_venv(tmp_path):
    """Reproducibility: a brand-new venv built from this interpreter installs requirements.lock and passes the
    import smoke test. Downloads from PyPI (read-only); runs in a subprocess so the test's network block
    does not apply to pip."""
    env_dir = tmp_path / "venv"
    venv.create(env_dir, with_pip=True, clear=True)
    py = env_dir / "bin" / "python"
    r = subprocess.run([str(py), "-m", "pip", "install", "-q", "-r", str(ROOT / "requirements.lock")],
                       capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr[-2000:]
    smoke = ("from langgraph.graph import StateGraph; from langgraph.checkpoint.sqlite import SqliteSaver; "
             "import mcp, httpx, yaml, jsonschema; import importlib.metadata as m; "
             "print(m.version('langgraph'), m.version('langgraph-checkpoint-sqlite'))")
    r2 = subprocess.run([str(py), "-I", "-c", smoke], capture_output=True, text=True, timeout=120)
    assert r2.returncode == 0, r2.stderr
    assert r2.stdout.split() == ["1.3.6", "3.2.0"]
