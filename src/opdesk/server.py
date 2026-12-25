"""The operator process: MCP front door over streamable HTTP (JSON answers), background workers, restart recovery and,
when a relay key is given, the relay transport.

HTTP handling follows the Week 2 server that passed Sim Hours' contract check (delivery-harness/harness/server.py @
ffb229d): initialize / ping / tools/list / tools/call; notifications get 202. Standard Webhooks signing is checked
when a signing secret is configured (HTTPS endpoints only; the relay is unsigned per the contract), with a 5-minute
timestamp window and webhook-id de-duplication. Run: python -m opdesk.server  (PORT, OPDESK_DATA_DIR).
"""
import base64, hashlib, hmac, json, os, signal, sys, threading, time, traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__, jobs, redact, trace
from .db import tx
from .service import CONTRACT_KINDS, Operator, SessionHeld, ToolInputError
from .workflow import WorkflowRunner

TOOLS = [
    {"name": "describe", "description": "Health check: contract, version, capabilities. Answers within 5 s.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "start_session", "description": "Open a run (once, at Day 0). Same run_id again returns the first answer.",
     "inputSchema": {"type": "object", "required": ["run_id", "client_name", "brief", "goal", "world", "virtual_now"],
                     "properties": {"run_id": {"type": "string"}, "client_name": {"type": "string"},
                                    "brief": {"type": "string"},
                                    "goal": {"type": "object", "required": ["text", "measure"],
                                             "properties": {"text": {"type": "string"}, "measure": {"type": "string"}}},
                                    "world": {"type": "object", "required": ["mcp_url", "operator_token", "expires_at"],
                                              "properties": {"mcp_url": {"type": "string"},
                                                             "operator_token": {"type": "string"},
                                                             "expires_at": {"type": "string"}}},
                                    "virtual_now": {"type": "string"}, "owner_brief_id": {"type": "string"},
                                    "products": {}, "deadline_at": {"type": "string"}}}},
    {"name": "deliver", "description": "One event in virtual time. Same event_id again returns the first answer.",
     "inputSchema": {"type": "object", "required": ["event_id", "kind", "virtual_now", "payload"],
                     "properties": {"event_id": {"type": "string"}, "kind": {"type": "string", "examples": list(CONTRACT_KINDS)},
                                    "virtual_now": {"type": "string"}, "payload": {"type": "object"}}}},
    {"name": "status", "description": "State: working, idle, stopped or restarting. Answers within 5 s.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "stop", "description": "Owner kill switch. No world writes after it. Same stop_id returns the first answer.",
     "inputSchema": {"type": "object", "required": ["stop_id", "reason", "virtual_now"],
                     "properties": {"stop_id": {"type": "string"}, "reason": {"type": "string"},
                                    "virtual_now": {"type": "string"}}}},
]




class App:
    """Everything one operator process runs. Recovery happens before workers start; status says 'restarting' meanwhile."""

    def __init__(self, data_dir=None, workers=4, extra_handlers=None):
        self.op = Operator(data_dir)
        self.runner = WorkflowRunner(self.op)
        handlers = {"event": self.handle_event, "workflow": self.runner.handle_job, **(extra_handlers or {})}
        self.workers = jobs.Workers(self.op.dbs, handlers, count=workers)

    def handle_event(self, job):
        """M1: events are recorded and acknowledged as handled-by-nobody. Normalized business handling arrives in M3,
        and live payload fields are mapped only after they are captured (M7). No payload field is guessed here."""
        slow = os.environ.get("OPDESK_TEST_SLOW_EVENT_S")
        from .mode import Mode, current_mode
        if slow and current_mode() is Mode.UNIT_TEST:
            time.sleep(float(slow))
        c = self.op.conn
        with tx(c):
            trace.record(c, trigger=f"job:event", agent="dispatcher", action="event_recorded_no_handler",
                         reason="no business handler before M3; nothing sent", run_id=job["run_id"], source_ids=[job["ref"]])
        return "done"

    def start(self):
        from . import paths
        self._dir_lock = paths.lock_data_dir()      # before sweeping or recovering anything (fourth review H16)
        c = self.op.conn
        with tx(c):
            c.execute("UPDATE runtime_state SET value='1' WHERE key='recovering'")
        try:
            self.swept = self.op.sweep_token_files()
            self.recovered = self.runner.recover()
        finally:
            with tx(c):
                c.execute("UPDATE runtime_state SET value='0' WHERE key='recovering'")
        self.workers.start()

    def shutdown(self):
        self.workers.shutdown()


# ---- Standard Webhooks (HTTPS only) -------------------------------------------------------------------------------------
class Signing:
    def __init__(self, secret, dbs):
        raw = secret.removeprefix("whsec_")
        self.key = base64.b64decode(raw)
        self.dbs = dbs
        c = dbs.get()
        c.execute("CREATE TABLE IF NOT EXISTS webhook_ids(id TEXT PRIMARY KEY, at REAL NOT NULL)")

    def check(self, headers, body: bytes, now=None):
        wid, ts, sig = headers.get("webhook-id"), headers.get("webhook-timestamp"), headers.get("webhook-signature")
        if not (wid and ts and sig):
            return "missing signature headers"
        try:
            t = int(ts)
        except ValueError:
            return "bad timestamp"
        if abs((now or time.time()) - t) > 300:
            return "timestamp more than 5 minutes off"
        good = base64.b64encode(hmac.new(self.key, f"{wid}.{ts}.".encode() + body, hashlib.sha256).digest()).decode()
        if not any(hmac.compare_digest(good, s.split(",", 1)[1]) for s in sig.split() if s.startswith("v1,")):
            return "bad signature"
        return None

    def first_time(self, wid) -> bool:
        c = self.dbs.get()
        with tx(c):
            return c.execute("INSERT OR IGNORE INTO webhook_ids(id, at) VALUES (?,?)", (wid, time.time())).rowcount == 1


def make_handler(app, signing=None):
    op = app.op

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 330

        def log_message(self, *a):
            pass

        def out(self, code, obj=None, extra=None):
            b = json.dumps(obj).encode() if obj is not None else b""
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            self.out(200, {"ok": True}) if self.path == "/healthz" else self.out(405, {"error": "use POST /mcp"})

        def do_DELETE(self):
            self.out(200, {})

        def do_POST(self):
            size = int(self.headers.get("Content-Length") or 0)
            if size > 5_000_000:
                self.close_connection = True
                return self.out(413, {"error": "too large"})
            raw = self.rfile.read(size)
            if self.path.split("?")[0].rstrip("/") not in ("", "/mcp"):
                return self.out(404, {"error": "not found"})
            if signing:
                why = signing.check(self.headers, raw)
                if why:
                    return self.out(401, {"jsonrpc": "2.0", "id": None, "error": {"code": -32001, "message": why}})
            try:
                msg = json.loads(raw)
            except ValueError:
                return self.out(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "not JSON"}})
            if not isinstance(msg, dict):
                return self.out(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "one message per request"}})
            if "id" not in msg:
                return self.out(202)
            if signing and msg.get("method") == "tools/call" and (msg.get("params") or {}).get("name") in ("start_session", "deliver"):
                # Audit record only, for start_session/deliver. Not for describe/status (no write lock, review M1) and not
                # for stop, whose ONLY database wait must be its own transaction (third review H13). It can never block
                # the call: a repeated webhook-id cannot act twice anyway, the ledger replays the first answer.
                try:
                    signing.first_time(self.headers["webhook-id"])
                except Exception:       # noqa: BLE001
                    pass
            sid = {"Mcp-Session-Id": "opdesk"} if msg.get("method") == "initialize" else None
            self.out(200, {"jsonrpc": "2.0", "id": msg["id"], **self.rpc(msg.get("method"), msg.get("params") or {})}, sid)

        def rpc(self, method, params):
            if method == "initialize":
                return {"result": {"protocolVersion": params.get("protocolVersion") or "2025-06-18",
                                   "capabilities": {"tools": {}},
                                   "serverInfo": {"name": "operator-desk", "version": __version__}}}
            if method == "ping":
                return {"result": {}}
            if method == "tools/list":
                return {"result": {"tools": TOOLS}}
            if method != "tools/call":
                return {"error": {"code": -32601, "message": "unknown method"}}
            name = params.get("name")
            if name not in {t["name"] for t in TOOLS}:
                return {"error": {"code": -32602, "message": "unknown tool"}}
            try:
                r = op.call(name, params.get("arguments") or {})
                return {"result": {"content": [{"type": "text", "text": json.dumps(r)}], "structuredContent": r, "isError": False}}
            except (ToolInputError, SessionHeld) as e:
                return {"result": {"content": [{"type": "text", "text": redact.text(f"{type(e).__name__}: {e}")[:1000]}],
                                   "isError": True}}
            except Exception as e:      # noqa: BLE001
                redact.print_exc()
                return {"result": {"content": [{"type": "text", "text": f"internal error: {type(e).__name__}"}], "isError": True}}
    return Handler


def take_env(name):
    """Read a secret from the environment and remove it, so no child process inherits it."""
    return os.environ.pop(name, "").strip()


class Server(ThreadingHTTPServer):
    daemon_threads, request_queue_size = True, 512

    def handle_error(self, request, client_address):
        """The standard library prints raw tracebacks here; ours are redacted (fourth review H10)."""
        redact.print_exc()


def main():
    port = int(os.environ.get("PORT") or 8090)
    app = App(workers=int(os.environ.get("OPDESK_WORKERS") or 4))
    app.start()
    secret = take_env("OPDESK_SIGNING_SECRET")
    server = Server(("127.0.0.1", port), make_handler(app, Signing(secret, app.op.dbs) if secret else None))
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
    key = take_env("SIMHOURS_RELAY_KEY")
    if key:
        from .transport.relay import Relay
        Relay(app.op, key, os.environ.get("OPDESK_RELAY_URL") or None).start()
    print(f"operator front door on http://127.0.0.1:{port}/mcp (signing {'on' if secret else 'off'};"
          f" relay {'on' if key else 'off'}; recovered {app.recovered} workflows)", flush=True)
    try:
        server.serve_forever()
    finally:
        app.shutdown()


if __name__ == "__main__":
    main()
