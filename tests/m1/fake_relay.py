"""A local stand-in for the Sim Hours relay (loopback only), shaped like the Week 2 test relay
(delivery-harness/tests/run_fake_sim.py: endpoint_inbox_next / endpoint_inbox_ack / endpoint_reply) and the item
fields seen in our Week 2 relay log (message_id, kind, tool, args, delivery). Unacked items are offered again."""
import json, queue, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class FakeRelay:
    def __init__(self, key="relay-key-PLANTED-91b2"):
        self.key, self.inbox, self.unacked, self.answers, self.seen_auth = key, queue.Queue(), {}, {}, []
        self.reply_statuses = []        # test control: next endpoint_reply results (e.g. "unknown", "expired")
        self.lock = threading.Lock()
        fr = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_POST(self):
                m = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
                fr.seen_auth.append(self.headers.get("Authorization"))
                if "id" not in m:
                    return self.send(202, None)
                if self.headers.get("Authorization") != "Bearer " + fr.key:
                    return self.send(401, {"error": "no"})
                p, out = m.get("params") or {}, {}
                a, t = p.get("arguments") or {}, p.get("name")
                if m["method"] == "initialize":
                    return self.send(200, {"jsonrpc": "2.0", "id": m["id"], "result": {"protocolVersion": "2025-06-18",
                                     "capabilities": {}, "serverInfo": {"name": "relay", "version": "1"}}})
                if m["method"] == "ping":
                    return self.send(200, {"jsonrpc": "2.0", "id": m["id"], "result": {}})
                if t == "endpoint_inbox_next":
                    with fr.lock:
                        for mid, (at, item) in list(fr.unacked.items()):
                            if time.time() - at > 2:
                                fr.unacked.pop(mid)
                                fr.inbox.put(dict(item, delivery=item.get("delivery", 1) + 1))
                    try:
                        item = fr.inbox.get(timeout=min(a.get("wait_s", 1), 1))
                        with fr.lock:
                            fr.unacked[item["message_id"]] = (time.time(), item)
                        out = {"item": item}
                    except queue.Empty:
                        out = {"item": None}
                elif t == "endpoint_inbox_ack":
                    with fr.lock:
                        out = {"acked": fr.unacked.pop(a["message_id"], None) is not None}
                elif t == "endpoint_reply":
                    with fr.lock:
                        fr.answers.setdefault(a["message_id"], []).append({k: v for k, v in a.items() if k != "message_id"})
                    with fr.lock:
                        out = {"status": fr.reply_statuses.pop(0) if fr.reply_statuses else "accepted"}
                self.send(200, {"jsonrpc": "2.0", "id": m["id"], "result": {"content": [{"type": "text", "text": json.dumps(out)}],
                                                                            "structuredContent": out}})

            def send(self, code, obj):
                b = json.dumps(obj).encode() if obj is not None else b""
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/relay"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def push(self, mid, kind, tool=None, args=None, run_id=None, **extra):
        item = {"message_id": mid, "run_id": run_id, "kind": kind, "delivery": 1, **extra}
        if tool:
            item.update({"tool": tool, "args": args or {}})
        self.inbox.put(item)

    def wait_answer(self, mid, n=1, timeout=20):
        end = time.time() + timeout
        while time.time() < end:
            with self.lock:
                if len(self.answers.get(mid, [])) >= n:
                    return self.answers[mid]
            time.sleep(0.05)
        raise AssertionError(f"no answer for {mid}")

    def close(self):
        self.httpd.shutdown()
