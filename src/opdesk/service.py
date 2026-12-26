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
import datetime as dt, hashlib, json, os, re, secrets, sqlite3, threading, time

from . import __version__, approvals, db, faults, outbox, paths, redact, trace
from .mode import Mode, current_mode
from .db import canonical, tx

_TRACE_FAIL_FOR_TEST = [False]      # set only by tests (second review H5 regression)
OPEN_RUN = "(run_id IS NULL OR run_id IN (SELECT run_id FROM sessions WHERE state='open'))"
CONTRACT_KINDS = ("tick", "mail.received", "approval.decided", "owner.changed", "call.updated", "delivery.updated")
SUMMARY_MAX = 2000
TOOLS = ("describe", "start_session", "deliver", "status", "stop")


class ToolInputError(ValueError):
    """The request cannot be acted on (answered as a tool error; nothing is recorded as a first answer)."""


def held_message(other):
    return f"another run is open ({other}); this run is held, not started"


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


_SURROGATE = re.compile("[\ud800-\udfff]")
ID_FIELDS = ("run_id", "event_id", "stop_id")


def idkey(v):
    """Injective storage form of an identity (third review H14). Valid text stays as it is; text holding a lone
    surrogate becomes '~sur:' + its ASCII JSON escape; valid text that already starts with one of the two markers gets
    '~esc:' in front. The three groups cannot overlap, so two different ids never share a key."""
    if not isinstance(v, str):
        return v
    if _SURROGATE.search(v):
        return "~sur:" + json.dumps(v, ensure_ascii=True)[1:-1]
    if v.startswith(("~sur:", "~esc:")):
        return "~esc:" + v
    return v


def clean(x, depth=0):
    """Storable copy of a request for DISPLAY and processing: lone surrogates in values become U+FFFD; dictionary keys
    use idkey so two different keys never merge. The idempotency hash is taken from the RAW request (exact), not from
    this copy (second review N6, third review H14)."""
    if depth > 60:
        return None
    if isinstance(x, str):
        return _SURROGATE.sub("\ufffd", x)
    if isinstance(x, dict):
        return {(idkey(k) if isinstance(k, str) else k): clean(v, depth + 1) for k, v in x.items()}
    if isinstance(x, list):
        return [clean(v, depth + 1) for v in x]
    return x


def _shape(value):
    """Names and types only, never values (M7: a refused input is reported so the caller and the trace can see why)."""
    if not isinstance(value, dict):
        return type(value).__name__
    parts = []
    for k in sorted(value)[:20]:
        v = value[k]
        t = type(v).__name__
        parts.append(f"{redact.text(str(k))[:40]}: {t}{' empty' if v in ('', None) else ''}")
    return "{" + ", ".join(parts) + "}"


class Operator:
    def __init__(self, data_dir=None):
        if data_dir:
            os.environ["OPDESK_DATA_DIR"] = str(data_dir)
        self.dir = paths.data_dir()
        self.db_path = self.dir / "operator.db"
        boot = db.connect(self.db_path)
        from . import forget
        applied = db.migrate(boot)
        forget.initialize(boot, self.dir, "006_m4" in applied)
        boot.close()
        self.dbs = db.ThreadLocalDB(self.db_path)
        self._tl = threading.local()             # per-thread on_answer hook (relay, fourth review H17)
        self._check_identity_version()

    @property
    def conn(self):
        return self.dbs.get()

    # ---- entry point ----------------------------------------------------------------------------------------------
    def call(self, tool, args, on_answer=None):
        """on_answer(conn, reply) is called INSIDE the tool's own transaction with the final reply ({"output": ...}
        or {"error": ...}), so a caller (the relay) can store its reply atomically with the answer: one database
        wait, and no window in which an answer exists but its reply does not (fourth review H12/H17)."""
        self._tl.hook = on_answer
        try:
            out = self._call(tool, args)
        finally:
            self._tl.hook = None
        if tool == "deliver":
            self._settle(out)
        return out

    def _settle(self, out, poll_s=0.2):
        """Live desk only (OPDESK_LIVE_DESK=1): answer a deliver after its event job has finished, at most
        OPDESK_SETTLE_S seconds (default 40; the contract allows 60). Practice runs 2 and 3: the answer went back at
        once, the world closed the phase, and the desk's decline came a virtual day later (docs/live-desk.md, root
        cause p3). The stored first answer is unchanged; only its timing moves."""
        world = os.environ.get("OPDESK_WORLD_AGENTS") == "1"
        if (os.environ.get("OPDESK_LIVE_DESK") != "1" and not world) or not isinstance(out, dict) \
                or out.get("status") != "accepted":
            return
        # world agents: read 15 + write ~10 + checks ~2x8 s measured (26 Dec): 50 s, inside the 60 s deliver default
        limit = time.monotonic() + float(os.environ.get("OPDESK_SETTLE_S") or (50 if world else 40))
        eid = out.get("event_id")
        key = f"event:{eid}"
        while time.monotonic() < limit:
            row = self.conn.execute("SELECT state FROM jobs WHERE job_key=?", (key,)).fetchone()
            busy = row is not None and row["state"] in ("queued", "claimed")
            if world and not busy:
                # M7 integration: also the agents this event started (workflow ids evt:<event>:<agent>) and the
                # world sends they queued; a workflow WAITING for an owner approval is not waited for
                busy = self.conn.execute(
                    "SELECT 1 FROM jobs WHERE kind='workflow' AND ref GLOB ? AND state IN ('queued','claimed')",
                    (f"evt:{eid}:*",)).fetchone() is not None or self.conn.execute(
                    "SELECT 1 FROM outbox WHERE run_id=(SELECT run_id FROM inbox WHERE source='deliver' AND event_id=?)"
                    " AND state IN ('queued','claimed')", (eid,)).fetchone() is not None
            if not busy:
                return
            time.sleep(poll_s)

    def _emit(self, reply):
        hook = getattr(self._tl, "hook", None)
        if hook:
            hook(self.conn, reply)

    def _check_identity_version(self):
        """Fail closed on a database written before ids were stored in injective form (fourth review H15) if it holds
        a key that would now be read differently. No such database exists (none was deployed before 25 Dec)."""
        v = self.conn.execute("SELECT value FROM runtime_state WHERE key='identity_version'").fetchone()
        if v is not None and v[0] == "legacy" and self.conn.execute(
                "SELECT 1 FROM request_claims WHERE key LIKE '~sur:%' OR key LIKE '~esc:%' OR key LIKE '%?%' LIMIT 1").fetchone():
            raise RuntimeError("database holds ids from before identity version 1; refusing to start (see decisions I-29)")

    def _call(self, tool, args):
        if tool not in TOOLS:
            raise ToolInputError(f"unknown tool: {tool}")
        if args is not None and not isinstance(args, dict):
            if tool == "stop":
                args = {}               # the kill switch still works with unusable arguments
            else:
                raise ToolInputError("arguments must be an object")
        if tool in ("describe", "status"):
            return getattr(self, tool)()
        raw = args or {}
        h = _hash(raw)                          # exact: ASCII canonical JSON of the request as received
        safe = clean(raw)
        for f in ID_FIELDS:
            if f in raw:
                safe[f] = idkey(raw[f])
        return getattr(self, tool)(args=safe, h=h)

    # ---- describe -------------------------------------------------------------------------------------------------
    def describe(self):
        # Only what is true now. models/products/repo_url are added when they exist and are verified (M2/M3/M7).
        return {"contract": "operator", "contract_version": "1", "name": "operator-desk", "version": __version__,
                "capabilities": ["idempotent-start-deliver-stop", "durable-inbox", "background-jobs",
                                 "restart-recovery", "kill-switch"]}

    def sweep_token_files(self) -> int:
        """At process start, before any request is served: delete credential files that no session references. They
        come from a crash between writing the file and committing the session (third review N7)."""
        d = self.dir / "secrets"
        if not d.exists():
            return 0
        used = {r[0] for r in self.conn.execute("SELECT token_ref FROM sessions WHERE token_ref IS NOT NULL")}
        n = 0
        for f in d.glob("run-*.token*"):
            if f"secrets/{f.name}" not in used:
                paths.remove_private(f)
                n += 1
        return n

    # ---- claims ---------------------------------------------------------------------------------------------------
    def _replay(self, tool, key, h):
        row = self.conn.execute("SELECT payload_hash, response_json FROM request_claims WHERE tool=? AND key=?",
                                (tool, key)).fetchone()
        if row is None:
            return None
        if row["payload_hash"] != h:
            self.conn.execute("INSERT INTO claim_conflicts(tool, key, first_hash, other_hash, at) VALUES (?,?,?,?,?)",
                              (tool, key, row["payload_hash"], h, time.time()))
        first = json.loads(row["response_json"])
        self._emit({"output": first})
        return first

    def _answer(self, tool, key, h, response):
        self.conn.execute("INSERT INTO request_claims(tool, key, payload_hash, response_json, created_at)"
                          " VALUES (?,?,?,?,?)", (tool, key, h, canonical(response), time.time()))
        self._emit({"output": response})
        return response

    # ---- start_session ----------------------------------------------------------------------------------------------
    def start_session(self, args, h=None):
        run_id = args.get("run_id")
        if not isinstance(run_id, str) or not run_id.strip():
            raise ToolInputError("run_id is required")
        h = h or _hash(args)
        with tx(self.conn):                       # a retry of a started run gets its first answer, even if malformed (M7)
            first = self._replay("start_session", run_id, h)
        if first is not None:
            return first
        problems = []
        for f in ("client_name", "brief", "virtual_now"):
            if not isinstance(args.get(f), str):
                problems.append(f)
        goal, world = args.get("goal"), args.get("world")
        if (isinstance(world, dict) and not world.get("operator_token") and isinstance(world.get("mcp_url"), str)
                and isinstance(world.get("expires_at"), str)):
            # M7 evidence (contract check, 26 Dec): Sim Hours' check sends world without operator_token. Without it the
            # world cannot be reached, so the honest contract answer is accepted:false; no session is opened, and a
            # repeat with the same run_id gets this first answer.
            with tx(self.conn):
                first = self._replay("start_session", run_id, h)
                if first is not None:
                    return first
                self._safe_trace(trigger="mcp:start_session", agent="front_door", action="session_refused",
                                 reason="world.operator_token missing: the world cannot be reached", run_id=run_id)
                return self._answer("start_session", run_id, h, {
                    "accepted": False, "message": "world.operator_token is missing: the world cannot be reached"})
        if not (isinstance(goal, dict) and isinstance(goal.get("text"), str) and isinstance(goal.get("measure"), str)):
            problems.append("goal{text,measure}")
        if not (isinstance(world, dict) and all(isinstance(world.get(k), str) and world.get(k)
                                                for k in ("mcp_url", "operator_token", "expires_at"))):
            problems.append("world{mcp_url,operator_token,expires_at} (got " + _shape(world) + ")")
        try:
            parse_time(args.get("virtual_now"))
        except (ValueError, TypeError):
            problems.append("virtual_now (ISO time with zone)")
        if problems:
            raise ToolInputError("start_session missing or invalid: " + ", ".join(sorted(set(problems))))
        # A unique file per attempt; only the attempt that commits the session is referenced by it (review H2).
        token_ref = f"secrets/run-{hashlib.sha256(run_id.encode()).hexdigest()[:16]}-{secrets.token_hex(6)}.token"
        paths.write_private(self.dir / token_ref, world["operator_token"])
        faults.point("start_session:after_token_file")
        outcome, other, first = None, None, None
        try:
            return self._admit(args, run_id, h, token_ref)
        finally:
            # Remove this attempt's file unless a committed session references it (exception-safe, review N7).
            if not self.conn.execute("SELECT 1 FROM sessions WHERE token_ref=?", (token_ref,)).fetchone():
                paths.remove_private(self.dir / token_ref)

    def _admit(self, args, run_id, h, token_ref):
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
        if first is not None:
            return first
        if outcome == "held":
            # The hold is recorded; no first answer is stored, so after the owner closes the open run a retry can be
            # accepted. The open run is never replaced (M1-10).
            raise SessionHeld(held_message(other))
        faults.point("start_session:after_commit")
        return {"accepted": True, "message": "session opened"}

    def _hold(self, run_id, h, other):
        self._emit({"error": {"code": "session_held", "message": redact.text(held_message(other))[:500]}})
        self.conn.execute("INSERT INTO held_sessions(run_id, payload_hash, open_run_id, received_at) VALUES (?,?,?,?)"
                          " ON CONFLICT(run_id) DO UPDATE SET times_seen=times_seen+1", (run_id, h, other, time.time()))

    def _open(self, args, run_id, h, token_ref):
        goal, world = args["goal"], args["world"]
        extra = redact.value({k: args[k] for k in ("owner_brief_id", "products", "deadline_at") if k in args})
        self.conn.execute(
            "INSERT INTO sessions(run_id, client_name, brief, goal_json, world_url, token_ref, token_expires_at,"
            " virtual_start, virtual_now, extra_json, state, opened_at) VALUES (?,?,?,?,?,?,?,?,?,?,'open',?)",
            (run_id, redact.text(args["client_name"]), redact.text(args["brief"]), canonical(redact.value(goal)),
             redact.text(world["mcp_url"]),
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
    def deliver(self, args, h=None):
        event_id = args.get("event_id")
        if not isinstance(event_id, str) or not event_id.strip():
            raise ToolInputError("event_id is required")       # without it no answer can be matched to a retry
        h = h or _hash(args)
        with tx(self.conn):
            first = self._replay("deliver", event_id, h)
            if first is not None:
                return first
            status, note, job_state, run_id = self._classify_event(args)
            kind, vnow, payload = args.get("kind"), args.get("virtual_now"), args.get("payload")
            from . import world_agents
            if world_agents.enabled():
                payload = world_agents.normalize(kind, payload)     # M7: world fields -> internal fields (kept both)
            from .forget import blocked
            if isinstance(payload, dict) and (blocked(self.conn, run_id, payload.get("company"), event_id)
                                              or blocked(self.conn, run_id, payload.get("from"))):
                status, note, job_state, payload = "ignored", "suppressed", None, {}
            self.conn.execute(
                "INSERT INTO inbox(source, event_id, run_id, kind, virtual_now, payload_json, received_at, disposition,"
                " note) VALUES ('deliver',?,?,?,?,?,?,?,?)",
                (event_id, run_id, redact.text(kind) if isinstance(kind, str) else None,
                 redact.text(vnow) if isinstance(vnow, str) else None,
                 canonical(redact.value(payload)), time.time(), status, note))
            if job_state:
                now = time.time()
                self.conn.execute(
                    "INSERT INTO jobs(job_key, kind, ref, run_id, state, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                    (f"event:{event_id}", "event", event_id, run_id, job_state, now, now))
                cur = self.conn.execute("SELECT virtual_now FROM sessions WHERE run_id=?", (run_id,)).fetchone()
                if job_state == "queued" and (cur is None or not cur[0] or parse_time(vnow) >= parse_time(cur[0])):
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
            return ("ignored", f"unsupported event kind {redact.text(kind)[:80]!r}; recorded for review, nothing done",
                    None, run_id)
        if t < parse_time(sess["virtual_now"]) and kind == "approval.decided" and isinstance(
                payload.get("approval_id"), str) and payload["approval_id"].strip():
            # user 26 Dec fix 3 (practice run 15:49: two owner decisions were deferred and never applied): a decision
            # names its exact approval request, so its order does not matter. It is handled like any other: the
            # world decision re-read and matched by id, once per event id and per request (pending only), and the
            # action admitted later at the CURRENT clock and policy. The business clock is not moved back.
            return ("accepted", "approval.decided recorded and queued by its approval id (its virtual time is earlier"
                    " than the clock; the business clock is not moved back)", "queued", run_id)
        if t < parse_time(sess["virtual_now"]):
            return ("deferred", "held: virtual time is earlier than an event already accepted; ordering semantics are"
                    " not verified, so this event waits for review and the business clock is not moved back",
                    "held", run_id)
        return "accepted", f"{kind} recorded and queued for background handling (not yet handled)", "queued", run_id

    # ---- stop -------------------------------------------------------------------------------------------------------
    def stop(self, args, h=None):
        """The kill switch never fails on a malformed request: a missing field is recorded, the stop still happens.
        ONE minimal transaction does the essential work: replay by stop_id, end every open run (_end_run), store the
        first answer. The audit row and the trace are optional and each sits in its own SAVEPOINT, so they can never
        undo the stop (H5). There is no second "emergency" path: a stop that did not commit raises, and the caller's
        retry with the same stop_id runs the same transaction (third review H11)."""
        stop_id = args.get("stop_id") if isinstance(args.get("stop_id"), str) and args.get("stop_id") else None
        h = h or _hash(args)
        reason_in = redact.text(str(args.get("reason") or ""))[:500]
        with tx(self.conn):
            if stop_id:
                first = self._replay("stop", stop_id, h)
                if first is not None:
                    return first
            runs = [r["run_id"] for r in self.conn.execute("SELECT run_id FROM sessions WHERE state='open'")]
            now = time.time()
            in_flight = sum(self._end_run(run, "stopped", "contract stop", reason_in) for run in runs)
            missing = [f for f in ("stop_id", "reason", "virtual_now") if not args.get(f)]
            reason = reason_in + (f" [missing: {', '.join(missing)}]" if missing else "")
            self._optional("stop_row", lambda: self.conn.execute(
                "INSERT INTO stops(stop_id, reason, virtual_now, run_ids, at) VALUES (?,?,?,?,?)",
                (stop_id or f"no-id:{now}:{secrets.token_hex(4)}", reason[:1000],
                 redact.text(str(args.get("virtual_now") or ""))[:100], json.dumps(runs), now)))
            self._safe_trace(trigger="mcp:stop", agent="front_door", action="stop_latch",
                             reason=reason or "stop requested", source_ids=[stop_id or "no-id"],
                             context={"runs_stopped": runs, "open_actions": in_flight})
            # open_actions = work that was in progress at the stop; none of it can commit a new effect afterwards.
            resp = {"stopped": True, "open_actions": in_flight}
            if stop_id:
                self._answer("stop", stop_id, h, resp)
            else:
                self._emit({"output": resp})
        faults.point("stop:after_commit")
        return resp

    def _optional(self, name, fn):
        """Run fn in a SAVEPOINT; its failure is rolled back alone and never undoes the caller's transaction."""
        self.conn.execute(f"SAVEPOINT {name}")
        try:
            if _TRACE_FAIL_FOR_TEST[0] and current_mode() is Mode.UNIT_TEST:
                raise RuntimeError(f"injected failure in {name} (test)")
            fn()
            self.conn.execute(f"RELEASE {name}")
        except Exception:       # noqa: BLE001
            self.conn.execute(f"ROLLBACK TO {name}")
            self.conn.execute(f"RELEASE {name}")

    def _safe_trace(self, **kw):
        """A trace that can never undo the caller's transaction."""
        self._optional("trace_sp", lambda: trace.record(self.conn, **kw))

    def _end_run(self, run, new_state, closed_by, reason) -> int:
        """Inside the caller's transaction: end one run and everything it had in progress. Returns how many pieces of
        work were in flight. Used by the contract stop and by the owner's close-session (second review N8)."""
        now = time.time()
        in_flight = self.conn.execute("SELECT COUNT(*) FROM jobs WHERE run_id=? AND state='claimed'", (run,)).fetchone()[0]
        in_flight += self.conn.execute("SELECT COUNT(*) FROM workflows WHERE run_id=? AND state='running'",
                                       (run,)).fetchone()[0]
        self.conn.execute("UPDATE sessions SET state=?, closed_at=?, closed_by=?, close_reason=? WHERE run_id=?"
                          " AND state='open'", (new_state, now, closed_by, reason, run))
        self.conn.execute("UPDATE jobs SET state='cancelled', updated_at=? WHERE run_id=? AND state IN"
                          " ('queued','held','claimed')", (now, run))
        self.conn.execute("UPDATE approvals SET state='cancelled' WHERE state='pending' AND thread_id IN"
                          " (SELECT thread_id FROM workflows WHERE run_id=?)", (run,))
        self.conn.execute("UPDATE workflows SET state='cancelled', updated_at=? WHERE run_id=? AND state IN"
                          " ('new','waiting','held','running')", (now, run))
        # M2: outgoing effects. Queued messages never leave; one already handed to the provider is in flight (the
        # sender re-checks the latch before its call; an unclear result is reconciled, never resent). Pending owner
        # approvals of the run are cancelled.
        in_flight += self.conn.execute("SELECT COUNT(*) FROM outbox WHERE run_id=? AND state='claimed'", (run,)).fetchone()[0]
        outbox.cancel_for_run(self.conn, run)
        approvals.cancel_for_run(self.conn, run)
        return in_flight

    # ---- status -----------------------------------------------------------------------------------------------------
    def status(self):
        c = self.conn
        mem = int(c.execute("SELECT value FROM runtime_state WHERE key='memory_version'").fetchone()[0])
        if c.execute("SELECT value FROM runtime_state WHERE key='recovering'").fetchone()[0] == "1":
            state = "restarting"
        else:
            open_run = c.execute("SELECT run_id FROM sessions WHERE state='open' LIMIT 1").fetchone()
            last = c.execute("SELECT state FROM sessions ORDER BY opened_at DESC LIMIT 1").fetchone()
            busy = c.execute(f"SELECT COUNT(*) FROM jobs WHERE state IN ('queued','claimed') AND {OPEN_RUN}").fetchone()[0] + \
                c.execute(f"SELECT COUNT(*) FROM workflows WHERE state='running' AND {OPEN_RUN}").fetchone()[0]
            if open_run is None and last is not None and last["state"] == "stopped":
                state = "stopped"
            else:
                state = "working" if busy else "idle"
        # M7 evidence (contract checks 26 Dec): the status output schema takes memory_version as a STRING (an integer
        # failed output_schema; a string passed). The format of in_flight items is not documented and the check never
        # sees one, so this answer leaves the optional field out; the owner reads it locally with in_flight().
        return {"state": state, "memory_version": str(mem)}

    def in_flight(self):
        """Open work of the open run (local, for the owner and tests; not part of the contract answer)."""
        rows = self.conn.execute("SELECT job_id, kind, ref, state FROM jobs WHERE state IN ('queued','claimed','held')"
                                 f" AND {OPEN_RUN} ORDER BY job_id LIMIT 20").fetchall()
        return [dict(r) for r in rows]

    # ---- owner actions (local, authenticated; never reachable from the contract tools) -------------------------------
    def close_session(self, run_id, owner_proof, reason):
        from . import owner
        nonce = owner.verify(self.dir, ("close_session", run_id, reason), owner_proof)
        with tx(self.conn):
            owner.consume(self.conn, nonce, f"close_session {run_id}")
            was_open = self.session_open(run_id)
            if was_open:
                self._end_run(run_id, "closed", "owner", redact.text(reason)[:500])
            self._safe_trace(trigger="owner:close_session", agent="owner", action="close_session",
                             reason=reason, run_id=run_id, result=f"closed={int(was_open)}")
        return was_open

    def session_open(self, run_id) -> bool:
        r = self.conn.execute("SELECT state FROM sessions WHERE run_id=?", (run_id,)).fetchone()
        return r is not None and r["state"] == "open"
