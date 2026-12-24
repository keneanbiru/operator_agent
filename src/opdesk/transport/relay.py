"""Relay transport (decision D11 / 9): adapted COPY of ~/trp2-week2-lab/delivery-harness/harness/relay.py @ ffb229d
(sha256 99fb3e30753f95ee590596019156aeb0f169ded12256d9eed629a4d205a332f7). The original is never edited.

Changes from Week 2, and only these:
  - CALLS: the five operator tools replace the Factory tools;
  - answers come from the operator front door (Operator.call); webhook items are not part of the operator contract and
    are answered with an 'unsupported' error (recorded);
  - the log goes through paths.append_line (data folder only) with secret-looking fields hidden;
  - a relay URL that is not loopback is refused unless OPDESK_MODE=SIM_HOURS (no accidental live connection);
  - typed errors: bad input -> bad_request, held second run -> session_held.
Kept unchanged: long-poll inbox, answer-while-confirming, growing randomized back-off with retry-after, replay of an
item already answered (same message_id -> same answer), warm connections for the 5-second tools.
"""
import concurrent.futures as cf, json, re, threading, time, traceback, random, urllib.parse

from .. import paths
from ..mode import Mode, current_mode
from ..service import SessionHeld, ToolInputError
from .mcp_client import McpClient, WorldError

URL = "https://simhours.10academy.org/api/mcp/relay"
CALLS = ("describe", "start_session", "deliver", "status", "stop")
SECRET = re.compile(r"token|secret|key|authorization", re.I)


class RelayRefused(RuntimeError):
    pass


def hide(x):
    if isinstance(x, dict):
        return {k: "(hidden)" if SECRET.search(k) and isinstance(v, str) else hide(v) for k, v in x.items()}
    return [hide(v) for v in x] if isinstance(x, list) else x


def walk(x, depth=4):
    if isinstance(x, dict):
        yield x
        if depth:
            for v in x.values():
                yield from walk(v, depth - 1)


def read_call(item):
    for d in walk(item):
        tool = next((d[k] for k in ("tool", "name", "tool_name", "method") if d.get(k) in CALLS), None)
        if tool:
            return tool, next((d[k] for k in ("arguments", "args", "input", "params", "payload", "body", "data")
                               if isinstance(d.get(k), dict)), {})
    return None, {}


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
        self.pool = cf.ThreadPoolExecutor(64)
        self.seen, self.lock = {}, threading.Lock()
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
                    self.pool.submit(self.handle, item)      # answer while confirming (Week 2, 19 Dec fix)
                    self.client.call("endpoint_inbox_ack", {"message_id": item["message_id"]})
            except Exception as e:      # noqa: BLE001
                why = str(e)[:200]
                if why != said:
                    said = why
                    print(f"relay: {why}", flush=True)
                after = re.search(r"retry[- _]?after\D{0,5}(\d+)", why, re.I)
                self.stopping.wait(max(wait, float(after[1]) if after else 0) * random.uniform(0.8, 1.2))
                wait = min(wait * 2, 30)

    def handle(self, item):
        mid, t0 = item["message_id"], time.monotonic()
        with self.lock:
            again = mid in self.seen
            if not again:
                self.seen[mid] = None
        if again:
            if self.seen[mid] is None:
                return
        else:
            self.note("item", item=hide(item))
            self.seen[mid] = self.answer(item)
        out = self.seen[mid]
        try:
            r = self.client.call("endpoint_reply", {"message_id": mid, **out})
            if isinstance(r, dict) and r.get("status") == "unknown":
                time.sleep(0.5)
                r = self.client.call("endpoint_reply", {"message_id": mid, **out})
        except WorldError as e:
            r = {"status": f"not sent: {e.message[:200]}"}
        self.note("reply", message_id=mid, kind=item.get("kind"), sent=hide(out), result=r,
                  seconds=round(time.monotonic() - t0, 2))

    def answer(self, item):
        kind = item.get("kind")
        try:
            tool, args = read_call(item)
            if tool:
                return {"output": self.op.call(tool, args)}
            if kind == "health":
                return {"output": self.op.describe()}
            if kind == "probe":
                return {"output": {"ok": True}}
            return {"error": {"code": "unsupported", "message": f"item kind {kind!r} is not part of operator contract v1"}}
        except ToolInputError as e:
            return {"error": {"code": "bad_request", "message": str(e)[:500]}}
        except SessionHeld as e:
            return {"error": {"code": "session_held", "message": str(e)[:500]}}
        except Exception as e:      # noqa: BLE001
            traceback.print_exc()
            return {"error": {"code": "internal_error", "message": type(e).__name__}}
