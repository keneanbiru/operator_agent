"""Relay transport (decision D11 / 9): adapted COPY of ~/trp2-week2-lab/delivery-harness/harness/relay.py @ ffb229d
(sha256 99fb3e30753f95ee590596019156aeb0f169ded12256d9eed629a4d205a332f7). The original is never edited.

Changes from Week 2, and only these:
  - CALLS: the five operator tools replace the Factory tools;
  - answers come from the operator front door (Operator.call); webhook items are not part of the operator contract and
    are answered with an 'unsupported' error (recorded);
  - the log goes through paths.append_line (data folder only) with secret-looking fields hidden;
  - a relay URL that is not loopback is refused unless OPDESK_MODE=SIM_HOURS (no accidental live connection);
  - typed errors: bad input -> bad_request, held second run -> session_held.
Kept unchanged: long-poll inbox, growing randomized back-off with retry-after, warm connections for the 5-second tools.

Changed after the two independent reviews (25 Dec, evidence/m1/codex-review-1.txt and -2.txt):
  - Pollers only take items in. Each item runs in a lane with its own threads: read (describe/status/health),
    stop, write (start_session/deliver), so a slow write can never delay a health check or a stop.
  - Order inside a lane: answer (for writes: committed in the ledger) -> reply stored in relay_replies -> ack ->
    reply sent -> marked sent. A crash before the ack: the relay offers the item again and the ledger replays the
    answer. A crash after the ack: the stored reply is re-sent by the next process (resend_pending).
  - A transient failure (e.g. database busy) is neither answered nor acked, so the relay offers the item again.
    Only permanent errors (bad input, held run, unsupported item) are answered as errors.
  - The tool and its arguments are read ONLY from the item's top-level "tool" and "args" (the shape in our Week 2
    relay log of 19 Dec). Kind "call" may carry any of the five tools; kind "health" only describe. Nested data is
    never searched for something that looks like a tool name.
"""
import concurrent.futures as cf, contextlib, json, re, threading, time, traceback, random, urllib.parse

from .. import faults, paths, redact
from ..db import canonical, tx
from ..mode import Mode, current_mode
from ..service import SessionHeld, ToolInputError
from .mcp_client import McpClient, WorldError

URL = "https://simhours.10academy.org/api/mcp/relay"
CALLS = ("describe", "start_session", "deliver", "status", "stop")


class RelayRefused(RuntimeError):
    pass


READ_ONLY = ("describe", "status")
MAX_REPLY_ATTEMPTS = 8
RESEND_EVERY_S = 2.0


class Retryable(RuntimeError):
    """Not answered and not acked: the relay offers the item again (second review N4)."""


def read_call(item):
    """(tool, args) from the documented envelope only; (None, None) if this item is not an allowed contract call.
    Dispatch matrix (second review N10): kind 'call' may carry any of the five tools; kind 'health' only describe."""
    if not isinstance(item, dict):
        return None, None
    tool, args = item.get("tool"), item.get("args", {})
    if item.get("kind") == "call" and tool in CALLS:
        return tool, args
    if item.get("kind") == "health" and tool in (None, "describe"):
        return "describe", {}
    return None, None


def check_url(url):
    host = urllib.parse.urlsplit(url).hostname or ""
    if host not in ("127.0.0.1", "localhost", "::1") and current_mode() is not Mode.SIM_HOURS:
        raise RelayRefused(f"relay to {host} needs OPDESK_MODE=SIM_HOURS (set only by the user for a live run)")


class Relay:
    def __init__(self, op, key, url=None):
        url = url or URL
        check_url(url)
        self.op = op
        self.client = McpClient(url, key, timeout=40, retry_for=20)
        # Separate capacity so health and stop never wait behind writes (second review N5 / M2).
        self.pools = {"read": cf.ThreadPoolExecutor(6), "stop": cf.ThreadPoolExecutor(3), "write": cf.ThreadPoolExecutor(16)}
        self.lock = threading.Lock()
        self.log = op.dir / "relay.jsonl"
        self.stopping = threading.Event()
        self._msg_locks = {}

    def start(self, pollers=3, warmers=3):
        threading.Thread(target=self.resend_pending, daemon=True).start()
        for _ in range(pollers):
            threading.Thread(target=self.poll, daemon=True).start()
        for _ in range(warmers):
            threading.Thread(target=self.warm, daemon=True).start()

    def warm(self):
        while not self.stopping.wait(10):
            self.client.ping()

    def note(self, what, **kw):
        try:
            with self.lock:
                paths.append_line(self.log, json.dumps(redact.value({"at": time.time(), "what": what, **kw})))
        except Exception:       # noqa: BLE001 - the log is diagnostic only; it never blocks an answer
            redact.print_exc()

    def poll(self):
        """Intake only: never runs a tool here, so a slow write cannot delay a health check."""
        said, wait = None, 1.0
        while not self.stopping.is_set():
            try:
                got = self.client.call("endpoint_inbox_next", {"wait_s": 20})
                wait = 1.0
                if said != "ok":
                    said = "ok"
                    print("relay: connected, waiting for Sim Hours", flush=True)
                item = got.get("item") if isinstance(got, dict) else None
                if item:
                    tool, _ = read_call(item)
                    lane = "read" if tool in READ_ONLY else ("stop" if tool == "stop" else "write")
                    self.pools[lane].submit(self.process, item, lane, time.monotonic())
            except Exception as e:      # noqa: BLE001
                why = redact.text(str(e))[:200]
                if why != said:
                    said = why
                    print(f"relay: {why}", flush=True)
                after = re.search(r"retry[- _]?after\D{0,5}(\d+)", why, re.I)
                self.stopping.wait(max(wait, float(after[1]) if after else 0) * random.uniform(0.8, 1.2))
                wait = min(wait * 2, 30)

    def process(self, item, lane, t0):
        mid = item.get("message_id")
        with self._msg_guard(mid):          # one message is handled by one thread at a time (third review H12)
            if lane == "read":
                self._process_read(item, mid, t0)
                return
            out = self._stored(mid)
            if out is None:                 # a message that already has an answer is NEVER executed again (H12)
                try:
                    out = self.answer(item, record=lambda c, reply: self._record(c, mid, reply))
                except Retryable as e:
                    self.note("not_answered", message_id=mid, why=str(e)[:300])
                    return                          # no reply, no ack: offered again
                faults.point("relay:after_answer")
                if self._stored(mid) is None:       # answers made outside a tool transaction (input errors, no stop_id)
                    with tx(self.op.conn):
                        self._record(self.op.conn, mid, out)
                out = self._stored(mid)             # always send the stored, authoritative answer
            try:
                self.client.call("endpoint_inbox_ack", {"message_id": mid})
            except Exception as e:      # noqa: BLE001 - not acked: offered again; the stored answer is replayed
                self.note("ack_failed", message_id=mid, why=str(e)[:300])
            faults.point("relay:after_ack")
            self.reply(mid, out, lane, t0, item.get("kind"))

    def _process_read(self, item, mid, t0):
        """describe/status/health: nothing is stored. Reply FIRST, then ack: a crash before the ack only means the
        item is offered again and answered again (reads are safe to repeat; fourth review N4)."""
        try:
            out = self.answer(item)
        except Retryable as e:
            self.note("not_answered", message_id=mid, why=str(e)[:300])
            return
        self.reply(mid, out, "read", t0, item.get("kind"))
        try:
            self.client.call("endpoint_inbox_ack", {"message_id": mid})
        except Exception as e:      # noqa: BLE001
            self.note("ack_failed", message_id=mid, why=str(e)[:300])

    @staticmethod
    def _record(c, mid, reply):
        c.execute("INSERT OR IGNORE INTO relay_replies(message_id, reply_json, state, created_at, updated_at)"
                  " VALUES (?,?, 'pending', ?, ?)", (mid, canonical(reply), time.time(), time.time()))

    @contextlib.contextmanager
    def _msg_guard(self, mid):
        """Per-message mutual exclusion; the entry is removed when nobody holds or waits (bounded; fourth review M12)."""
        with self.lock:
            ent = self._msg_locks.setdefault(mid, [threading.Lock(), 0])
            ent[1] += 1
        try:
            with ent[0]:
                yield
        finally:
            with self.lock:
                ent[1] -= 1
                if ent[1] == 0:
                    self._msg_locks.pop(mid, None)

    def _stored(self, mid):
        r = self.op.conn.execute("SELECT reply_json FROM relay_replies WHERE message_id=?", (mid,)).fetchone()
        return json.loads(r["reply_json"]) if r else None

    def reply(self, mid, out, lane, t0, kind=None):
        """Sent ONLY when the relay says 'accepted' (seen in our Week 2 relay log). 'expired' is final: the deadline
        passed, re-sending cannot help. Anything else stays pending for the retry loop (third review M8)."""
        try:
            r = self.client.call("endpoint_reply", {"message_id": mid, **out})
            status = r.get("status") if isinstance(r, dict) and isinstance(r.get("status"), str) else None
        except WorldError as e:
            r, status = {"status": f"not sent: {e.message[:200]}"}, None
        if lane != "read":
            new = {"accepted": "sent", "expired": "failed"}.get(status, "pending")
            c = self.op.conn
            with tx(c):
                c.execute("UPDATE relay_replies SET state=CASE WHEN ?='pending' AND attempts+1>=? THEN 'failed' ELSE ? END,"
                          " attempts=attempts+1, updated_at=? WHERE message_id=? AND state='pending'",
                          (new, MAX_REPLY_ATTEMPTS, new, time.time(), mid))
        self.note("reply", message_id=mid, kind=kind, sent=out, result=r, seconds=round(time.monotonic() - t0, 2))

    def resend_pending(self):
        """Runs for the life of the process: stored replies not yet accepted are re-sent with back-off, after a
        restart too (second review N4, third review M8). A reply that fails MAX_REPLY_ATTEMPTS times is marked
        'failed' and stays visible in the database and relay.jsonl."""
        while not self.stopping.is_set():
            try:
                self.resend_once()
            except Exception:       # noqa: BLE001
                redact.print_exc()
            self.stopping.wait(RESEND_EVERY_S)

    def resend_once(self):
        c = self.op.dbs.get()
        now = time.time()
        rows = c.execute("SELECT message_id, reply_json, attempts FROM relay_replies WHERE state='pending'"
                         " AND updated_at <= ? - ? * (1 << MIN(attempts, 4))", (now, RESEND_EVERY_S)).fetchall()
        for r in rows:
            try:                            # one bad row never blocks the others (fourth review M11)
                with self._msg_guard(r["message_id"]):
                    self.reply(r["message_id"], json.loads(r["reply_json"]), "write", time.monotonic(), "resend")
            except Exception:       # noqa: BLE001
                redact.print_exc()
                with tx(c):         # count the attempt so the back-off and the attempt limit still apply
                    c.execute("UPDATE relay_replies SET attempts=attempts+1, updated_at=?, state=CASE WHEN attempts+1>=?"
                              " THEN 'failed' ELSE state END WHERE message_id=? AND state='pending'",
                              (time.time(), MAX_REPLY_ATTEMPTS, r["message_id"]))
        return len(rows)

    def webhook(self, item, record=None):
        """A world webhook (relay guide, factory-contract-v1 section 9): {type, webhook_id, target, body: {type,
        timestamp, data}}. It becomes one deliver event, so the front door's ledger acts once per webhook_id. The
        session's own virtual clock is used: the body's timestamp may be wall time (unverified) and must not move
        the business clock. Reply {} once taken (the guide). Practice runs 2 and 3: refused before, see
        docs/live-desk.md "Root cause: world webhooks were refused"."""
        body = item.get("body") if isinstance(item.get("body"), dict) else {}
        typ = item.get("type") if isinstance(item.get("type"), str) else body.get("type")
        wid = item.get("webhook_id") if isinstance(item.get("webhook_id"), str) else item.get("message_id")
        data = body.get("data")
        self.note("webhook", message_id=item.get("message_id"), type=typ, webhook_id=wid,
                  data_keys=sorted(data) if isinstance(data, dict) else None, data=data)
        if not (isinstance(typ, str) and typ and isinstance(wid, str) and wid and isinstance(data, dict)):
            return {"error": {"code": "bad_request", "message": "webhook needs type, webhook_id and body.data"}}
        sess = self.op.dbs.get().execute(
            "SELECT virtual_now FROM sessions ORDER BY (state='open') DESC, opened_at DESC LIMIT 1").fetchone()
        vnow = sess["virtual_now"] if sess is not None else None
        taken = (lambda c, _reply: record(c, {"output": {}})) if record else None   # stored with the event, atomically
        out = self.op.call("deliver", {"event_id": f"webhook:{wid}", "kind": typ, "virtual_now": vnow or "",
                                       "payload": data}, on_answer=taken)
        self.note("webhook_taken", webhook_id=wid, status=out.get("status") if isinstance(out, dict) else None)
        return {"output": {}}

    def answer(self, item, record=None):
        """A final answer (output or a PERMANENT error), or Retryable for a transient failure."""
        kind = item.get("kind") if isinstance(item, dict) else None
        try:
            tool, args = read_call(item)
            if tool:
                if not isinstance(args, dict):
                    return {"error": {"code": "bad_request", "message": "args must be an object"}}
                return {"output": self.op.call(tool, args, on_answer=record)}
            if kind == "probe":
                return {"output": {"ok": True}}
            if kind == "webhook":
                return self.webhook(item, record)
            return {"error": {"code": "unsupported",
                              "message": f"item kind {redact.text(str(kind))[:60]!r} with this tool is not accepted"}}
        except ToolInputError as e:
            return {"error": {"code": "bad_request", "message": redact.text(str(e))[:500]}}
        except SessionHeld as e:
            return {"error": {"code": "session_held", "message": redact.text(str(e))[:500]}}
        except Exception as e:      # noqa: BLE001 - e.g. database busy: transient, never acked as an answer
            redact.print_exc()
            raise Retryable(f"{type(e).__name__}: {redact.text(str(e))}"[:300]) from e
