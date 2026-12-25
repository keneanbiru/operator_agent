"""The five contract tools (Operator contract v1, plan M1). Transport-free: the HTTP server and the relay both call
Operator.call(tool, args).

Exactly-once design (M1-02, M1-11): for start_session, deliver and stop, the claim, the durable work (session row,
inbox row + queued job, stop latch) and the first answer are written in ONE SQLite transaction (BEGIN IMMEDIATE).
So there is no half-done claim to recover: either nothing happened (a retry does the work) or everything happened
(a retry gets the stored first answer). Concurrent identical retries queue on the write lock and then see the answer.
A repeat whose payload differs from the first is answered with the first answer, does no work, and is recorded in
claim_conflicts.

describe and status never call a model and never take the write lock (WAL readers do not wait for the writer).
"""
import datetime as dt, hashlib, json, os, secrets, sqlite3, time

from . import __version__, db, faults, paths, redact, trace
from .db import canonical, tx

CONTRACT_KINDS = ("tick", "mail.received", "approval.decided", "owner.changed", "call.updated", "delivery.updated")
SUMMARY_MAX = 2000
TOOLS = ("describe", "start_session", "deliver", "status", "stop")


class ToolInputError(ValueError):
    """The request cannot be acted on (answered as a tool error; nothing is recorded as a first answer)."""


class SessionHeld(RuntimeError):
    """A different run arrived while one is open: held, not accepted, not refused (live semantics unverified)."""


def parse_time(s):
    if not isinstance(s, str) or not s:
        raise ValueError("not a time")
    t = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError("time without zone")
    return t


def clip(text, n=SUMMARY_MAX):
    text = str(text)
    return text if len(text) <= n else text[: n - 1] + "…"


def _hash(args):
    return hashlib.sha256(canonical(args).encode()).hexdigest()


class Operator:
    def __init__(self, data_dir=None):
        if data_dir:
            os.environ["OPDESK_DATA_DIR"] = str(data_dir)
        self.dir = paths.data_dir()
        self.db_path = self.dir / "operator.db"
        boot = db.connect(self.db_path)
        db.migrate(boot)
        boot.close()
        self.dbs = db.ThreadLocalDB(self.db_path)

    @property
    def conn(self):
        return self.dbs.get()

    # ---- entry point ----------------------------------------------------------------------------------------------
    def call(self, tool, args):
        if tool not in TOOLS:
            raise ToolInputError(f"unknown tool: {tool}")
        if args is not None and not isinstance(args, dict):
            raise ToolInputError("arguments must be an object")
        return getattr(self, tool)(**{"args": args or {}}) if tool != "describe" and tool != "status" else getattr(self, tool)()

    # ---- describe -------------------------------------------------------------------------------------------------
    def describe(self):
        # Only what is true now. models/products/repo_url are added when they exist and are verified (M2/M3/M7).
        return {"contract": "operator", "contract_version": "1", "name": "operator-desk", "version": __version__,
                "capabilities": ["idempotent-start-deliver-stop", "durable-inbox", "background-jobs",
                                 "restart-recovery", "kill-switch"]}

    # ---- claims ---------------------------------------------------------------------------------------------------
    def _replay(self, tool, key, h):
        row = self.conn.execute("SELECT payload_hash, response_json FROM request_claims WHERE tool=? AND key=?",
                                (tool, key)).fetchone()
        if row is None:
            return None
        if row["payload_hash"] != h:
            self.conn.execute("INSERT INTO claim_conflicts(tool, key, first_hash, other_hash, at) VALUES (?,?,?,?,?)",
                              (tool, key, row["payload_hash"], h, time.time()))
        return json.loads(row["response_json"])

    def _answer(self, tool, key, h, response):
        self.conn.execute("INSERT INTO request_claims(tool, key, payload_hash, response_json, created_at)"
                          " VALUES (?,?,?,?,?)", (tool, key, h, canonical(response), time.time()))
        return response

    # ---- start_session ----------------------------------------------------------------------------------------------
    def start_session(self, args):
        run_id = args.get("run_id")
        if not isinstance(run_id, str) or not run_id.strip():
            raise ToolInputError("run_id is required")
        h = _hash(args)
        with tx(self.conn):                       # a retry of a started run gets its first answer, even if malformed (M7)
            first = self._replay("start_session", run_id, h)
        if first is not None:
            return first
        problems = []
        for f in ("client_name", "brief", "virtual_now"):
            if not isinstance(args.get(f), str):
                problems.append(f)
        goal, world = args.get("goal"), args.get("world")
        if not (isinstance(goal, dict) and isinstance(goal.get("text"), str) and isinstance(goal.get("measure"), str)):
            problems.append("goal{text,measure}")
        if not (isinstance(world, dict) and all(isinstance(world.get(k), str) and world.get(k)
                                                for k in ("mcp_url", "operator_token", "expires_at"))):
            problems.append("world{mcp_url,operator_token,expires_at}")
        try:
            parse_time(args.get("virtual_now"))
        except (ValueError, TypeError):
            problems.append("virtual_now (ISO time with zone)")
        if problems:
            raise ToolInputError("start_session missing or invalid: " + ", ".join(sorted(set(problems))))
        # A unique file per attempt; only the attempt that commits the session is referenced by it (review H2).
        token_ref = f"secrets/run-{hashlib.sha256(run_id.encode()).hexdigest()[:16]}-{secrets.token_hex(6)}.token"
        paths.write_private(self.dir / token_ref, world["operator_token"])
        outcome, other, first = None, None, None
        try:
            with tx(self.conn):
                first = self._replay("start_session", run_id, h)
                if first is None:
                    row = self.conn.execute("SELECT run_id FROM sessions WHERE state='open' AND run_id<>?", (run_id,)).fetchone()
                    if row:
                        other, outcome = row["run_id"], "held"
                        self._hold(run_id, h, other)
                    else:
                        self._open(args, run_id, h, token_ref)
                        outcome = "opened"
        except sqlite3.IntegrityError as e:        # a concurrent start of another run won the single open slot (H1)
            if "sessions" not in str(e) and "UNIQUE" not in str(e):
                raise
            with tx(self.conn):
                first = self._replay("start_session", run_id, h)
                if first is None:
                    row = self.conn.execute("SELECT run_id FROM sessions WHERE state='open'").fetchone()
                    other, outcome = (row["run_id"] if row else "?"), "held"
                    self._hold(run_id, h, other)
        if outcome != "opened":
            paths.remove_private(self.dir / token_ref)
        if first is not None:
            return first
        if outcome == "held":
            # The hold is recorded; no first answer is stored, so after the owner closes the open run a retry can be
            # accepted. The open run is never replaced (M1-10).
            raise SessionHeld(f"another run is open ({other}); this run is held, not started")
        faults.point("start_session:after_commit")
        return {"accepted": True, "message": "session opened"}

    def _hold(self, run_id, h, other):
        self.conn.execute("INSERT INTO held_sessions(run_id, payload_hash, open_run_id, received_at) VALUES (?,?,?,?)"
                          " ON CONFLICT(run_id) DO UPDATE SET times_seen=times_seen+1", (run_id, h, other, time.time()))

    def _open(self, args, run_id, h, token_ref):
        goal, world = args["goal"], args["world"]
        extra = redact.value({k: args[k] for k in ("owner_brief_id", "products", "deadline_at") if k in args})
        self.conn.execute(
            "INSERT INTO sessions(run_id, client_name, brief, goal_json, world_url, token_ref, token_expires_at,"
            " virtual_start, virtual_now, extra_json, state, opened_at) VALUES (?,?,?,?,?,?,?,?,?,?,'open',?)",
            (run_id, args["client_name"], redact.text(args["brief"]), canonical(redact.value(goal)), world["mcp_url"],
             token_ref, world["expires_at"], args["virtual_now"], args["virtual_now"], canonical(extra), time.time()))
        self.conn.execute("INSERT INTO inbox(source, event_id, run_id, kind, virtual_now, payload_json, received_at,"
                          " disposition, note) VALUES ('start_session',?,?,?,?,?,?,?,?)",
                          (run_id, run_id, "start_session", args["virtual_now"], canonical(redact.value(args)),
                           time.time(), "accepted", None))
        trace.record(self.conn, trigger="mcp:start_session", agent="front_door", action="open_session",
                     reason="contract start_session with valid input and no other open run", run_id=run_id,
                     virtual_at=args["virtual_now"], context={"payload_hash": h})
        self._answer("start_session", run_id, h, {"accepted": True, "message": "session opened"})

    # ---- deliver ----------------------------------------------------------------------------------------------------
    def deliver(self, args):
        event_id = args.get("event_id")
        if not isinstance(event_id, str) or not event_id.strip():
            raise ToolInputError("event_id is required")       # without it no answer can be matched to a retry
        h = _hash(args)
        with tx(self.conn):
            first = self._replay("deliver", event_id, h)
            if first is not None:
                return first
            status, note, job_state, run_id = self._classify_event(args)
            kind, vnow, payload = args.get("kind"), args.get("virtual_now"), args.get("payload")
            self.conn.execute(
                "INSERT INTO inbox(source, event_id, run_id, kind, virtual_now, payload_json, received_at, disposition,"
                " note) VALUES ('deliver',?,?,?,?,?,?,?,?)",
                (event_id, run_id, kind if isinstance(kind, str) else None, vnow if isinstance(vnow, str) else None,
                 canonical(redact.value(payload)), time.time(), status, note))
            if job_state:
                now = time.time()
                self.conn.execute(
                    "INSERT INTO jobs(job_key, kind, ref, run_id, state, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                    (f"event:{event_id}", "event", event_id, run_id, job_state, now, now))
                if job_state == "queued":
                    self.conn.execute("UPDATE sessions SET virtual_now=? WHERE run_id=?", (vnow, run_id))
            trace.record(self.conn, trigger="mcp:deliver", agent="front_door", action=f"event_{status}",
                         reason=note, run_id=run_id, source_ids=[event_id],
                         virtual_at=vnow if isinstance(vnow, str) else None, context={"payload_hash": h})
            resp = {"event_id": event_id, "status": status, "summary": clip(note)}
            self._answer("deliver", event_id, h, resp)
        faults.point("deliver:after_commit")
        return resp

    def _classify_event(self, args):
        """(status, note, job_state or None, run_id). Unknown or malformed input is never acted on (N81)."""
        sess = self.conn.execute("SELECT * FROM sessions ORDER BY (state='open') DESC, opened_at DESC LIMIT 1").fetchone()
        if sess is None:
            return "ignored", "no session has been started; event recorded, nothing done", None, None
        run_id = sess["run_id"]
        if sess["state"] != "open":
            return "ignored", f"session is {sess['state']}; event recorded, nothing done", None, run_id
        kind, vnow, payload = args.get("kind"), args.get("virtual_now"), args.get("payload")
        if not isinstance(kind, str) or not kind:
            return "ignored", "malformed event: kind missing; recorded for review, nothing done", None, run_id
        try:
            t = parse_time(vnow)
        except (ValueError, TypeError):
            return "ignored", "malformed event: virtual_now missing or not an ISO time with zone; recorded, nothing done", None, run_id
        if not isinstance(payload, dict):
            return "ignored", "malformed event: payload is not an object; recorded for review, nothing done", None, run_id
        if kind not in CONTRACT_KINDS:
            return "ignored", f"unsupported event kind {kind!r}; recorded for review, nothing done", None, run_id
        if t < parse_time(sess["virtual_now"]):
            return ("deferred", "held: virtual time is earlier than an event already accepted; ordering semantics are"
                    " not verified, so this event waits for review and the business clock is not moved back",
                    "held", run_id)
        return "accepted", f"{kind} recorded and queued for background handling (not yet handled)", "queued", run_id

    # ---- stop -------------------------------------------------------------------------------------------------------
    def stop(self, args):
        """The kill switch never fails on a malformed request: a missing field is recorded, the stop still happens.
        In ONE transaction: open sessions -> stopped; queued/held/claimed jobs -> cancelled; new/waiting/running/held
        workflows -> cancelled; pending approvals -> cancelled. Every writing step re-checks the session inside its own
        transaction (workflow guard), so nothing can commit an effect after this commits (review H3/H4/M3)."""
        stop_id = args.get("stop_id") if isinstance(args.get("stop_id"), str) and args.get("stop_id") else None
        h = _hash(args)
        reason_in = redact.text(str(args.get("reason") or ""))[:500]
        with tx(self.conn):
            if stop_id:
                first = self._replay("stop", stop_id, h)
                if first is not None:
                    return first
            runs = [r["run_id"] for r in self.conn.execute("SELECT run_id FROM sessions WHERE state='open'")]
            now = time.time()
            in_flight = 0
            for run in runs:
                self.conn.execute("UPDATE sessions SET state='stopped', closed_at=?, closed_by='contract stop',"
                                  " close_reason=? WHERE run_id=?", (now, reason_in, run))
                in_flight += self.conn.execute("SELECT COUNT(*) FROM jobs WHERE run_id=? AND state='claimed'",
                                               (run,)).fetchone()[0]
                in_flight += self.conn.execute("SELECT COUNT(*) FROM workflows WHERE run_id=? AND state='running'",
                                               (run,)).fetchone()[0]
                self.conn.execute("UPDATE jobs SET state='cancelled', updated_at=? WHERE run_id=? AND state IN"
                                  " ('queued','held','claimed')", (now, run))
                self.conn.execute("UPDATE approvals SET state='cancelled' WHERE state='pending' AND thread_id IN"
                                  " (SELECT thread_id FROM workflows WHERE run_id=?)", (run,))
                self.conn.execute("UPDATE workflows SET state='cancelled', updated_at=? WHERE run_id=? AND state IN"
                                  " ('new','waiting','held','running')", (now, run))
            missing = [f for f in ("stop_id", "reason", "virtual_now") if not args.get(f)]
            reason = reason_in + (f" [missing: {', '.join(missing)}]" if missing else "")
            self.conn.execute("INSERT INTO stops(stop_id, reason, virtual_now, run_ids, at) VALUES (?,?,?,?,?)",
                              (stop_id or f"no-id:{now}:{secrets.token_hex(4)}", reason[:1000],
                               redact.text(str(args.get("virtual_now") or ""))[:100], json.dumps(runs), now))
            trace.record(self.conn, trigger="mcp:stop", agent="front_door", action="stop_latch",
                         reason=reason or "stop requested", source_ids=[stop_id or "no-id"],
                         context={"runs_stopped": runs, "open_actions": in_flight})
            # open_actions = work that was in progress at the stop; none of it can commit a new effect afterwards.
            resp = {"stopped": True, "open_actions": in_flight}
            if stop_id:
                self._answer("stop", stop_id, h, resp)
        faults.point("stop:after_commit")
        return resp

    # ---- status -----------------------------------------------------------------------------------------------------
    def status(self):
        c = self.conn
        mem = int(c.execute("SELECT value FROM runtime_state WHERE key='memory_version'").fetchone()[0])
        if c.execute("SELECT value FROM runtime_state WHERE key='recovering'").fetchone()[0] == "1":
            state = "restarting"
        else:
            open_run = c.execute("SELECT run_id FROM sessions WHERE state='open' LIMIT 1").fetchone()
            last = c.execute("SELECT state FROM sessions ORDER BY opened_at DESC LIMIT 1").fetchone()
            busy = c.execute("SELECT COUNT(*) FROM jobs WHERE state IN ('queued','claimed')").fetchone()[0] + \
                c.execute("SELECT COUNT(*) FROM workflows WHERE state='running'").fetchone()[0]
            if open_run is None and last is not None and last["state"] == "stopped":
                state = "stopped"
            else:
                state = "working" if busy else "idle"
        rows = c.execute("SELECT job_id, kind, ref, state FROM jobs WHERE state IN ('queued','claimed','held')"
                         " ORDER BY job_id LIMIT 20").fetchall()
        return {"state": state, "in_flight": [dict(r) for r in rows], "memory_version": mem}

    # ---- owner actions (local, authenticated; never reachable from the contract tools) -------------------------------
    def close_session(self, run_id, owner_proof, reason):
        from . import owner
        owner.verify(self.dir, ("close_session", run_id, reason), owner_proof)
        with tx(self.conn):
            n = self.conn.execute("UPDATE sessions SET state='closed', closed_at=?, closed_by='owner', close_reason=?"
                                  " WHERE run_id=? AND state='open'", (time.time(), reason, run_id)).rowcount
            trace.record(self.conn, trigger="owner:close_session", agent="owner", action="close_session",
                         reason=reason, run_id=run_id, result=f"closed={n}")
        return n == 1

    def session_open(self, run_id) -> bool:
        r = self.conn.execute("SELECT state FROM sessions WHERE run_id=?", (run_id,)).fetchone()
        return r is not None and r["state"] == "open"
