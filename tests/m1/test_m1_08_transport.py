"""M1-08: local transport boundary and credential isolation. The actual Sim Hours relay connection is W7 (live,
user-run); here a loopback stand-in relay is used. Signing (Standard Webhooks) is tested on the HTTP front door; it
applies only if an HTTPS endpoint is ever used (contract: relay is unsigned)."""
import base64, hashlib, hmac, json, os, stat, time, urllib.error

import pytest

from .fake_relay import FakeRelay
from .helpers import Proc, db, rpc, start_args, tool, wait_for

KEY = "relay-key-PLANTED-91b2"
TOKEN = start_args()["world"]["operator_token"]


@pytest.fixture
def relay_setup(tmp_path):
    fr = FakeRelay(KEY)
    p = Proc(tmp_path, SIMHOURS_RELAY_KEY=KEY, OPDESK_RELAY_URL=fr.url, OPDESK_WORKERS=1)
    yield fr, p, tmp_path
    p.kill(); fr.close()


def test_relay_answers_all_five_tools_and_replays_redelivered_items(relay_setup):
    fr, p, d = relay_setup
    fr.push("m1", "health", "describe")
    fr.push("m2", "call", "start_session", start_args())
    fr.wait_answer("m2")                      # Sim Hours opens the run and gets the answer before any event
    fr.push("m3", "call", "deliver", {"event_id": "e1", "kind": "tick", "virtual_now": "2026-01-05T09:00:00Z", "payload": {}})
    fr.wait_answer("m3")              # each call is answered before the next (stop has its own lane and may overtake)
    fr.push("m4", "call", "status")
    fr.wait_answer("m4")
    fr.push("m5", "call", "stop", {"stop_id": "s1", "reason": "r", "virtual_now": "2026-01-05T10:00:00Z"})
    ans = {m: fr.wait_answer(m)[0] for m in ("m1", "m2", "m3", "m4", "m5")}
    assert ans["m1"]["output"]["contract"] == "operator"
    assert ans["m2"]["output"] == {"accepted": True, "message": "session opened"}
    assert ans["m3"]["output"]["status"] == "accepted"
    assert ans["m4"]["output"]["state"] in ("working", "idle")
    assert ans["m5"]["output"]["stopped"] is True
    # Sim Hours retry of the same event under a NEW relay message id: same first answer, still one job
    fr.push("m6", "call", "deliver", {"event_id": "e1", "kind": "tick", "virtual_now": "2026-01-05T09:00:00Z", "payload": {}})
    assert fr.wait_answer("m6")[0] == ans["m3"]
    assert db(d).execute("SELECT COUNT(*) FROM jobs WHERE ref='e1'").fetchone()[0] == 1
    fr.push("m7", "call", "start_session", {"run_id": ""})
    assert fr.wait_answer("m7")[0]["error"]["code"] == "bad_request"
    fr.push("m8", "webhook")                  # a webhook without type/body is malformed (the relay guide's shape)
    assert fr.wait_answer("m8")[0]["error"]["code"] == "bad_request"
    fr.push("m9", "probe-x")
    assert fr.wait_answer("m9")[0]["error"]["code"] == "unsupported"


def _hook(n, typ="approval.decided", data=None):
    """A world webhook exactly as the relay guide (factory-contract-v1 section 9) describes it; the message id
    changes per attempt (.a1, .a2: seen in practice run 3), the webhook_id does not."""
    wid = "msg_0123abcd_evt_1"
    return dict(type=typ, webhook_id=wid, target="webhook_url",
                body={"type": typ, "timestamp": "2026-12-26T05:00:00Z", "data": data or {"approval_id": "ap_1"}})


def test_world_webhook_becomes_one_event_on_the_session_clock(relay_setup):
    """Practice runs 2 and 3: four world webhooks (evt_1.a1..a4) were answered 'unsupported', so the event never
    reached the desk (docs/live-desk.md, root cause). Now: taken ({}), one deliver event per webhook_id, kind =
    its type, payload = data, virtual_now = the session's clock (the body's wall-time stamp never moves it)."""
    fr, p, d = relay_setup
    fr.push("s", "call", "start_session", start_args())
    fr.wait_answer("s")
    vnow = db(d).execute("SELECT virtual_now FROM sessions").fetchone()[0]
    fr.push("w.a1", "webhook", **_hook(1))
    fr.push("w.a2", "webhook", **_hook(2))     # the world's retry: new message id, same webhook_id
    assert fr.wait_answer("w.a1")[0] == {"output": {}}
    assert fr.wait_answer("w.a2")[0] == {"output": {}}
    rows = db(d).execute("SELECT event_id, kind, virtual_now, payload_json FROM inbox WHERE source='deliver'"
                         " AND event_id LIKE 'webhook:%'").fetchall()
    assert [tuple(r[:3]) for r in rows] == [("webhook:msg_0123abcd_evt_1", "approval.decided", vnow)]
    assert json.loads(rows[0][3]) == {"approval_id": "ap_1"}
    assert db(d).execute("SELECT COUNT(*) FROM jobs WHERE ref='webhook:msg_0123abcd_evt_1'").fetchone()[0] == 1
    assert db(d).execute("SELECT virtual_now FROM sessions").fetchone()[0] == vnow
    log = [json.loads(x) for x in (d / "relay.jsonl").read_text().splitlines()]
    assert any(e["what"] == "webhook" and e["type"] == "approval.decided" for e in log)


def test_credentials_stay_where_they_belong(relay_setup):
    fr, p, d = relay_setup
    fr.push("m2", "call", "start_session", start_args())
    fr.wait_answer("m2")
    # the relay key is only ever sent to the relay; the world token is never sent to the relay
    assert set(fr.seen_auth) == {"Bearer " + KEY}
    # the world token is stored once, in a private file, and nowhere else in the data folder
    hits = []
    for f in d.rglob("*"):
        if f.is_file() and TOKEN.encode() in f.read_bytes():
            hits.append(f)
    assert len(hits) == 1 and hits[0].parent.name == "secrets", hits
    assert stat.S_IMODE(hits[0].stat().st_mode) == 0o600
    assert KEY.encode() not in b"".join(f.read_bytes() for f in d.rglob("*") if f.is_file() and f.suffix != ".log")


def test_secret_env_is_taken_out_of_the_environment(monkeypatch):
    """Children of the operator cannot inherit the relay key or signing secret. (Limit, documented in
    docs/decisions.md I-14: /proc/<pid>/environ keeps the start value for the same OS user, see OI-16.)"""
    from opdesk.server import take_env
    monkeypatch.setenv("SIMHOURS_RELAY_KEY", " k1 ")
    assert take_env("SIMHOURS_RELAY_KEY") == "k1" and "SIMHOURS_RELAY_KEY" not in os.environ
    assert take_env("SIMHOURS_RELAY_KEY") == ""


def test_relay_to_non_loopback_refused_outside_sim_hours_mode():
    from opdesk.transport.relay import RelayRefused, check_url
    with pytest.raises(RelayRefused):
        check_url("https://simhours.10academy.org/api/mcp/relay")
    check_url("http://127.0.0.1:5/relay")


def _sign(secret_b64, wid, ts, body):
    return "v1," + base64.b64encode(hmac.new(base64.b64decode(secret_b64), f"{wid}.{ts}.".encode() + body,
                                             hashlib.sha256).digest()).decode()


@pytest.fixture
def signed(tmp_path):
    secret = base64.b64encode(b"k" * 32).decode()
    p = Proc(tmp_path, OPDESK_SIGNING_SECRET="whsec_" + secret)
    yield p, secret
    p.kill()


def test_signing_accepts_valid_and_rejects_bad_stale_missing(signed):
    p, secret = signed
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "describe", "arguments": {}}}).encode()

    def post(headers):
        import urllib.request
        req = urllib.request.Request(p.url, body, {"Content-Type": "application/json", **headers})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code
    ts = str(int(time.time()))
    assert post({"webhook-id": "w1", "webhook-timestamp": ts, "webhook-signature": _sign(secret, "w1", ts, body)}) == 200
    assert post({"webhook-id": "w2", "webhook-timestamp": ts, "webhook-signature": "v1,AAAA"}) == 401
    old = str(int(time.time()) - 400)
    assert post({"webhook-id": "w3", "webhook-timestamp": old, "webhook-signature": _sign(secret, "w3", old, body)}) == 401
    assert post({}) == 401


def test_signing_matches_published_standard_webhooks_vector(tmp_path, monkeypatch):
    """Independent check: the example from the Standard Webhooks / Svix documentation (secret, id, timestamp, body,
    expected v1 signature). Our implementation must accept it and reject a one-byte change."""
    monkeypatch.setenv("OPDESK_DATA_DIR", str(tmp_path))
    from opdesk.server import Signing
    from opdesk.service import Operator
    s = Signing("whsec_MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSw", Operator(tmp_path).dbs)
    h = {"webhook-id": "msg_p5jXN8AQM9LWM0D4loKWxJek", "webhook-timestamp": "1614265330",
         "webhook-signature": "v1,g0hM9SsE+OTPJTGt/tmIKtSyZlE3uFJELVlNIOLJ1OE="}
    assert s.check(h, b'{"test": 2432232314}', now=1614265330) is None
    assert s.check(h, b'{"test": 2432232315}', now=1614265330) == "bad signature"
    assert s.check(h, b'{"test": 2432232314}', now=1614265330 + 301) == "timestamp more than 5 minutes off"
