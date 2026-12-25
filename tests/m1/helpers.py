"""Shared helpers for M1 tests: start the real operator process, call it over HTTP JSON-RPC, crash drivers."""
import json, os, signal, socket, subprocess, sys, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = sys.executable
WORLD = {"mcp_url": "http://127.0.0.1:9/mcp", "operator_token": "op-token-PLANTED-7f3a9c", "expires_at": "2026-01-12T08:00:00Z"}


def start_args(run_id="run-1", **over):
    a = {"run_id": run_id, "client_name": "Test Client", "brief": "local test brief", "goal": {"text": "g", "measure": "m"},
         "world": dict(WORLD), "virtual_now": "2026-01-05T08:00:00Z"}
    a.update(over)
    return a


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def env_for(data_dir, **extra):
    e = {k: v for k, v in os.environ.items() if not k.startswith("OPDESK_CRASH")}
    e.update({"OPDESK_DATA_DIR": str(data_dir), "OPDESK_MODE": "UNIT_TEST", "PYTHONPATH": str(ROOT / "src")})
    e.update({k: str(v) for k, v in extra.items()})
    return e


class Proc:
    def __init__(self, data_dir, **extra):
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}/mcp"
        self.log = Path(data_dir) / f"server-{self.port}.log"
        self.logf = open(self.log, "w")
        self.p = subprocess.Popen([PY, "-m", "opdesk.server"], cwd=ROOT, env=env_for(data_dir, PORT=self.port, **extra),
                                  stdout=self.logf, stderr=subprocess.STDOUT)
        for _ in range(200):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.port}/healthz", timeout=1).read()
                return
            except OSError:
                if self.p.poll() is not None:
                    raise RuntimeError("server exited: " + self.log.read_text()[-2000:])
                time.sleep(0.05)
        raise RuntimeError("server did not start")

    def kill(self):
        if self.p.poll() is None:
            self.p.send_signal(signal.SIGKILL)
        self.p.wait(10)
        self.logf.close()

    def wait_exit(self, t=20):
        code = self.p.wait(t)
        self.logf.close()
        return code


def rpc(url, method, params=None, timeout=130, headers=None):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).encode()
    req = urllib.request.Request(url, body, {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                                             **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def tool(url, name, args=None, timeout=130):
    r = rpc(url, "tools/call", {"name": name, "arguments": args or {}}, timeout=timeout)["result"]
    if r.get("isError"):
        raise ToolError(r["content"][0]["text"])
    return r["structuredContent"]


class ToolError(RuntimeError):
    pass


def driver(data_dir, script, timeout=60, **extra):
    """Run a short Python script in a NEW process against the same data folder (crash/restart tests)."""
    return subprocess.run([PY, "-c", script], cwd=ROOT, env=env_for(data_dir, **extra), capture_output=True, text=True,
                          timeout=timeout)


def db(data_dir):
    sys.path.insert(0, str(ROOT / "src"))
    from opdesk import db as _db
    return _db.connect(Path(data_dir) / "operator.db")


def wait_for(fn, timeout=30, step=0.05):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    raise AssertionError("condition not reached in time")
