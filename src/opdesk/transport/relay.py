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

Changed after the independent review (25 Dec, evidence/m1/codex-review-1.txt):
  - H8: an item is answered (and, for start_session/deliver/stop, committed to the ledger) BEFORE it is acked; the
    reply is then sent while the ack goes out (still one round trip, the Week 2 19-Dec lesson). A crash before the
    ack leaves the item to be offered again; a crash after it leaves the answer in the ledger for Sim Hours' retry.
  - H9: the tool and its arguments are read ONLY from the item's top-level "tool" and "args" fields (the shape in our
    Week 2 relay log, data/relay.jsonl of 19 Dec), and only for kinds "call" and "health". Nested data is never
    searched for something that looks like a tool name.
  - M2: describe/status/stop replies use their own small pool, so slow replies cannot hold them up.
  - M9: no "in progress" marker that a failed attempt could leave behind; the ledger makes re-answering safe.
"""
import concurrent.futures as cf, json, re, threading, time, traceback, random, urllib.parse

from .. import faults, paths, redact
from ..mode import Mode, current_mode
from ..service import SessionHeld, ToolInputError
from .mcp_client import McpClient, WorldError

URL = "https://simhours.10academy.org/api/mcp/relay"
CALLS = ("describe", "start_session", "deliver", "status", "stop")


class RelayRefused(RuntimeError):
    pass


FAST = ("describe", "status", "stop")


def read_call(item):
    """(tool, args) from the documented envelope only; (None, None) if this item is not a contract call."""
    if not isinstance(item, dict) or item.get("kind") not in ("call", "health"):
        return None, None
    tool, args = item.get("tool"), item.get("args", {})
    if tool not in CALLS:
        return None, None
    return tool, args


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
        self.pool = cf.ThreadPoolExecutor(32)
        self.fast_pool = cf.ThreadPoolExecutor(8)
        self.lock = threading.Lock()
        self.log = op.dir / "relay.jsonl"
        self.stopping = threading.Event()

    def start(self, pollers=3, warmers=3):
        for _ in range(pollers):
            threading.Thread(target=self.poll, daemon=True).start()
        for _ in range(warmers):
            threading.Thread(target=self.warm, daemon=True).start()

    def warm(self):
        while not self.stopping.wait(10):
            self.client.ping()

    def note(self, what, **kw):
        with self.lock:
            paths.append_line(self.log, json.dumps({"at": time.time(), "what": what, **kw}))

    def poll(self):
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
                    t0 = time.monotonic()
                    out = self.answer(item)                     # durable first (H8); our tools answer in milliseconds
                    faults.point("relay:after_answer")          # answered and committed, not yet replied or acked
                    tool, _ = read_call(item)
                    (self.fast_pool if tool in FAST or item.get("kind") == "health" else self.pool).submit(
                        self.reply, item, out, t0)
                    self.client.call("endpoint_inbox_ack", {"message_id": item["message_id"]})
                    faults.point("relay:after_ack")
            except Exception as e:      # noqa: BLE001
                why = str(e)[:200]
                if why != said:
                    said = why
                    print(f"relay: {redact.text(why)}", flush=True)
                after = re.search(r"retry[- _]?after\D{0,5}(\d+)", why, re.I)
                self.stopping.wait(max(wait, float(after[1]) if after else 0) * random.uniform(0.8, 1.2))
                wait = min(wait * 2, 30)

    def reply(self, item, out, t0):
        mid = item.get("message_id")
        try:
            r = self.client.call("endpoint_reply", {"message_id": mid, **out})
            if isinstance(r, dict) and r.get("status") == "unknown":
                time.sleep(0.5)
                r = self.client.call("endpoint_reply", {"message_id": mid, **out})
        except WorldError as e:
            r = {"status": f"not sent: {e.message[:200]}"}
        try:
            self.note("reply", message_id=mid, kind=item.get("kind"), item=redact.value(item), sent=redact.value(out),
                      result=redact.value(r), seconds=round(time.monotonic() - t0, 2))
        except Exception:       # noqa: BLE001 - the log is diagnostic only; it never blocks an answer (M9)
            traceback.print_exc()

    def answer(self, item):
        kind = item.get("kind") if isinstance(item, dict) else None
        try:
            tool, args = read_call(item)
            if tool:
                if not isinstance(args, dict):
                    return {"error": {"code": "bad_request", "message": "args must be an object"}}
                return {"output": self.op.call(tool, args)}
            if kind == "health":
                return {"output": self.op.describe()}
            if kind == "probe":
                return {"output": {"ok": True}}
            return {"error": {"code": "unsupported", "message": f"item kind {kind!r} is not part of operator contract v1"}}
        except ToolInputError as e:
            return {"error": {"code": "bad_request", "message": redact.text(str(e))[:500]}}
        except SessionHeld as e:
            return {"error": {"code": "session_held", "message": str(e)[:500]}}
        except Exception as e:      # noqa: BLE001
            traceback.print_exc()
            return {"error": {"code": "internal_error", "message": type(e).__name__}}
