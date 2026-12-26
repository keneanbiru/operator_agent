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

    def __init__(self, data_dir=None, workers=4, extra_handlers=None, executor_factory=None):
        """executor_factory(op) -> (Executor, Outbox) wires the M3 agents; without it (M1 tests) events are recorded
        and handled by nobody."""
        self.op = Operator(data_dir)
        ex, ob = executor_factory(self.op) if executor_factory else (None, None)
        self.runner = WorkflowRunner(self.op, ex, ob)
        self.live_desk = None           # M7 live desk (docs/live-desk.md); main() sets it only with live writes allowed
        self.world = None               # M7 integration: world boundary for the M0-M6 agents (world_agents.Runtime)
        handlers = {"event": self.handle_event, "workflow": self.runner.handle_job, **(extra_handlers or {})}
        self.workers = jobs.Workers(self.op.dbs, handlers, count=workers)

    def handle_event(self, job):
        """Event router (M3 step 3.6). Stable workflow IDs deduplicate event and contact assignments. Only the INTERNAL normalized payloads of contract A6 are mapped;
        live payload fields are mapped in M7 after they are captured. Anything else is recorded, never guessed."""
        slow = os.environ.get("OPDESK_TEST_SLOW_EVENT_S")
        from .mode import Mode, current_mode
        if slow and current_mode() is Mode.UNIT_TEST:
            time.sleep(float(slow))
        c = self.op.conn
        if self.live_desk is not None:
            return self.live_desk.handle(job)
        if self.runner.executor is None:
            with tx(c):
                trace.record(c, trigger="job:event", agent="dispatcher", action="event_recorded_no_handler",
                             reason="no business handler wired; nothing sent", run_id=job["run_id"],
                             source_ids=[job["ref"]])
            return "done"
        row = c.execute("SELECT kind, virtual_now, payload_json, received_at FROM inbox WHERE source='deliver' AND event_id=?",
                        (job["ref"],)).fetchone()
        route, why = self.route(row, job) if row else (None, "inbox row missing")
        if route is None:
            with tx(c):
                trace.record(c, trigger="job:event", agent="dispatcher", action="event_not_routed", reason=why,
                             run_id=job["run_id"], source_ids=[job["ref"]])
            return "done"
        for agent, task, prospect in route:
            self.runner.start(job["run_id"], prospect or "-", f"evt:{job['ref']}:{agent}", {"agent": agent, "task": task},
                              kind="agent_task")
        if row["kind"] in ("tick", "approval.decided"):
            self.runner.wake_settled()
        if row["kind"] == "tick":
            from . import inbound, registry
            owners = {p["id"] for p in self.runner.executor.reg_loader().owner.get("people", [])}
            with tx(c):
                if self._owns_event(c, job):
                    inbound.reconcile(c, job["run_id"], owners)
            self._followups(job["run_id"])
            if getattr(self.runner.executor, "campaign", False):
                from . import campaign
                reg = registry.current(c, job["run_id"], self.runner.executor.reg_loader())
                campaign.plan(self.runner, job["run_id"], reg, self.runner._virtual_now(job["run_id"]))
                from . import dream
                dream.maybe(c, job["run_id"], self.runner._virtual_now(job["run_id"]))
        return "done"

    def _followups(self, run_id):
        """One assignment per unanswered outreach, even across replayed ticks."""
        from . import policy, registry
        c = self.op.conn
        reg = registry.current(c, run_id, self.runner.executor.reg_loader())
        now = self.runner._virtual_now(run_id)
        rows = c.execute(
            "WITH history AS (SELECT *,row_number() OVER (PARTITION BY person_id "
            "ORDER BY julianday(at_v) DESC,id DESC) AS n FROM contact_events WHERE run_id=?) "
            "SELECT h.id,o.proposal_json FROM history h JOIN outbox o ON o.action_key=h.ref "
            "WHERE n=1 AND h.direction='out' AND o.state='sent' AND o.run_id=? "
            "AND o.kind IN ('send_message','follow_up')",
            (run_id, run_id)).fetchall()
        for row in rows:
            prior = policy.Proposal(**json.loads(row["proposal_json"]))
            ref = "act:" + prior.action_id
            prior.source_refs = [ref]  # check the next contact against this send
            # Older delivery notices used the plan default too.
            if prior.basis != "plan" or prior.pilot or policy.check_contact_cadence(c, reg, prior, now):
                continue
            # Retry only completed holds. Replays and concurrent scans choose the same
            # next workflow, while the action identity stays bound to the original send.
            base = f"follow:{row['id']}"
            attempts = c.execute(
                "SELECT w.state,a.result_json FROM workflows w LEFT JOIN agent_runs a "
                "ON a.run_key=w.workflow_id||':outreach-agent' "
                "WHERE w.workflow_id=? OR w.workflow_id GLOB ? ORDER BY w.rowid DESC",
                (base, base + ":retry:*")).fetchall()
            if attempts:
                state, result = attempts[0]
                if state != "completed" or not result or not any(
                        r["kind"] == "follow_up" and r["result"] in ("held", "held_by_checker")
                        for r in json.loads(result)["results"]):
                    continue
            wid = f"{base}:retry:{len(attempts)}" if attempts else base
            task = dict(run_id=run_id, now_v=now, kind="follow_up_due", person_id=prior.person_id,
                        prospect_id=prior.prospect_id,
                        data={"product_id": prior.product_id, "follow_ref": ref})
            self.runner.start(run_id, prior.prospect_id, wid,
                              {"agent": "outreach-agent", "task": task}, kind="agent_task")

    @staticmethod
    def _owns_event(c, job):
        return c.execute(
            "SELECT 1 FROM jobs WHERE job_id=? AND state='claimed' AND lease_owner=? "
            "AND lease_until>=? AND run_id IN (SELECT run_id FROM sessions WHERE state='open')",
            (job["job_id"], job["lease_token"], time.time())).fetchone() is not None

    def route(self, row, job):
        """([(agent_id, task dict, prospect_id)], None) or (None, why). Owner people are known from the owner registry."""
        from . import policy, registry
        run_id, event_id = job["run_id"], job["ref"]
        kind, vnow = row["kind"], row["virtual_now"]
        try:
            payload = json.loads(row["payload_json"])
        except ValueError:
            return None, "payload unreadable"
        base = {"run_id": run_id, "now_v": vnow}
        ev = {"event_id": event_id, "kind": kind, "virtual_now": vnow, "payload": payload}
        if self.world is not None:
            routed = self.world.route(self, run_id, event_id, kind, vnow, payload, base, ev, job)
            if routed is not None:
                return routed
        if kind == "tick":
            from . import goals
            goals.tick(self.runner, job, vnow, self._owns_event)
            return [], None
        if not isinstance(payload, dict):
            return None, "payload is not an object"
        c = self.op.conn
        if kind == "approval.decided":
            aid = payload.get("approval_id")
            if isinstance(aid, str) and c.execute(
                    "SELECT 1 FROM approval_requests WHERE run_id=? AND approval_id=? AND state!='pending'",
                    (run_id, aid)).fetchone():
                return [("lead-agent", {**base, "kind": "heartbeat"}, None)], None
            return None, "no recorded decision"
        if kind == "owner.changed" and {"patch", "why", "who", "proof"} <= payload.keys():
            from .owner import OwnerAuthError
            try:
                with tx(c):
                    if not self._owns_event(c, job):
                        return None, "event lease lost"
                    registry.record_change(c, self.op.dir, run_id, payload["patch"], payload["why"],
                                           payload["who"], self.runner._virtual_now(run_id), payload["proof"],
                                           event_id, base=self.runner.executor.reg_loader())
            except (registry.ChangeRefused, OwnerAuthError, ValueError, TypeError) as exc:
                return None, str(exc)
            return [], None
        if kind == "mail.received":
            frm, body = payload.get("from"), payload.get("body")
            if not (isinstance(frm, str) and frm and isinstance(body, str)):
                return None, "mail.received without from/body in the internal shape; live mapping is M7"
            owners = {p["id"] for p in self.runner.executor.reg_loader().owner.get("people", [])}
            if frm in owners:
                if not isinstance(payload.get("in_reply_to"), str):
                    return None, "owner mail without a question key"
                # EL2: an owner person's mail is an answer only when it replies to a question we sent: in_reply_to is
                # the provider key (outbox action_key) of that question's notice. The front-door kinds stay frozen.
                q = self.op.conn.execute(
                    "SELECT i.question_id,o.dispatched_at_v,o.updated_at FROM outbox o JOIN inquiries i ON i.run_id=o.run_id"
                    " AND i.question_id=json_extract(o.proposal_json,'$.payload.question_id')"
                    " AND json_extract(o.proposal_json,'$.agent')='inquiry-agent'"
                    " WHERE o.action_key=? AND o.run_id=? AND o.kind='owner_notice' AND o.state='sent'"
                    " AND json_extract(o.proposal_json,'$.payload.addressee')=?",
                    (payload.get("in_reply_to"), run_id, frm)).fetchone()
                if (q is None or not q[1] or policy.vtime(q[1]) > policy.vtime(vnow)
                        or q[2] > row["received_at"]):
                    return None, "mail from an owner person that answers no question we asked; nothing guessed"
                ans = {"event_id": event_id, "kind": "owner.answer", "virtual_now": vnow,
                       "payload": {"from": frm, "question_id": q[0], "body": body,
                                   "in_reply_to": payload.get("in_reply_to")}}
                return [("inquiry-agent", {**base, "kind": "owner_answer", "event": ans}, None)], None
            company = payload.get("company") if isinstance(payload.get("company"), str) else None
            return [("conversation-agent", {**base, "kind": "mail_received", "prospect_id": company, "person_id": frm,
                                            "event": ev}, company)], None
        if kind == "delivery.updated":
            if not isinstance(payload.get("order_id"), str) or not isinstance(payload.get("status"), str):
                return None, "delivery.updated without order_id/status in the internal shape; live mapping is M7"
            with tx(c):
                if not self._owns_event(c, job):
                    return None, "event lease lost"
                order = c.execute(
                    "SELECT action_key,proposal_json,state FROM outbox WHERE run_id=? AND kind='pilot_order' "
                    "AND adapter='sandbox-factory' AND ((state='sent' AND provider_ref=?) OR "
                    "((state IN ('claimed','unknown') OR (state='held' AND hold_reason LIKE 'uncertain:%')) "
                    "AND json_extract(payload_json,'$.order_id')=?)) ORDER BY state='sent' DESC LIMIT 1",
                    (run_id, "factory:" + payload["order_id"], payload["order_id"])).fetchone()
                if not order:
                    return None, "no sent order for this run"
                if order["state"] != "sent":
                    # Park under the same lock as the lookup. Success wakes it even
                    # if this worker hasn't returned to jobs.finish yet.
                    c.execute("UPDATE jobs SET state='held',last_error=?,lease_owner=NULL,lease_until=NULL,"
                              "attempts=attempts-1,updated_at=? WHERE job_id=?",
                              ("awaiting:" + order["action_key"], time.time(), job["job_id"]))
                    return [], None
                proposal = json.loads(order["proposal_json"])
                prospect = proposal["prospect_id"]
                if payload["status"] == "failed":
                    c.execute("UPDATE pilots SET state='failed' WHERE action_key=? AND run_id=? "
                              "AND state IN ('ordered','active')", (order["action_key"], run_id))
            ev.update(kind="pilot.status", payload={**payload, "pilot_id": "pil:" + proposal["action_id"]})
            return [("pilot-agent", {**base, "kind": "pilot_status", "event": ev,
                                     "person_id": proposal["person_id"], "prospect_id": prospect,
                                     "data": {"product_id": proposal["product_id"]}}, prospect)], None
        return None, f"{kind}: no business handler until its live payload is captured (M7); nothing done"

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
    from . import world_agents
    if world_agents.enabled():
        # M7 integration (user approval 26 Dec): the M0-M6 agents act in the world through world_agents' boundary
        app = world_agents.make_app(int(os.environ.get("OPDESK_WORKERS") or 4))
    else:
        app = App(workers=int(os.environ.get("OPDESK_WORKERS") or 4))
    app.start()
    secret = take_env("OPDESK_SIGNING_SECRET")
    server = Server(("127.0.0.1", port), make_handler(app, Signing(secret, app.op.dbs) if secret else None))
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
    if os.environ.get("OPDESK_DISCOVERY") == "1":
        # M7 discovery mode: no agents are wired (App above has no executor), so world events are only recorded;
        # the watcher lists the world's tools and makes read-only calls once per run (src/opdesk/discovery.py).
        import threading
        from . import discovery
        from .service import Operator
        assert app.runner.executor is None, "discovery mode must not wire agents"
        stop_discovery = threading.Event()
        threading.Thread(target=discovery.watch, args=(lambda: Operator(app.op.dir), stop_discovery),
                         daemon=True, name="discovery").start()
    elif world_agents.enabled():
        import threading
        stop_watch = threading.Event()
        threading.Thread(target=world_agents.watch, args=(app, stop_watch), daemon=True, name="world-setup").start()
        threading.Thread(target=world_agents.dispatch, args=(app, stop_watch), daemon=True, name="world-outbox").start()
    elif os.environ.get("OPDESK_LIVE_DESK") == "1":
        # M7 live desk: world-facing roles; every world write is gated (src/opdesk/live.py). Only with live writes
        # allowed (SIM_HOURS mode and the user's approval value, set by tools/run_live.sh desk).
        from . import live, mode
        if not mode.live_writes_allowed():
            raise SystemExit("live desk needs OPDESK_MODE=SIM_HOURS and the live-write approval")
        brain = None
        if os.environ.get("OPDESK_LIVE_MODEL", "on") != "off":
            from . import live_ai       # Codex first (user 26 Dec), then the free NVIDIA route; fixed rules last
            brain = live_ai.default_brain()
        app.live_desk = live.LiveDesk(app.op, brain=brain)
        import threading
        stop_watch = threading.Event()
        threading.Thread(target=live.watch, args=(lambda: app.live_desk, stop_watch), daemon=True,
                         name="live-setup").start()
    key = take_env("SIMHOURS_RELAY_KEY")
    if key:
        from .transport.relay import Relay
        Relay(app.op, key, os.environ.get("OPDESK_RELAY_URL") or None).start()
    print(f"operator front door on http://127.0.0.1:{port}/mcp (signing {'on' if secret else 'off'};"
          f" relay {'on' if key else 'off'}; discovery {os.environ.get('OPDESK_DISCOVERY') == '1'}; live desk {app.live_desk is not None}; world agents {app.world is not None}; model {getattr(app.live_desk, 'brain', None) is not None or getattr(app.world, 'brain', None) is not None}; recovered {app.recovered} workflows)", flush=True)
    try:
        server.serve_forever()
    finally:
        app.shutdown()


if __name__ == "__main__":
    main()
