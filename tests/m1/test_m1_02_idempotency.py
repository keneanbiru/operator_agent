"""M1-02: sequential and concurrent duplicates of start_session / deliver / stop return the first answer with ONE
claim and ONE unit of work; a conflicting payload under the same key returns the first answer and does nothing new."""
import concurrent.futures as cf, json

import pytest

from .helpers import Proc, db, start_args, tool

TICK = {"event_id": "ev-dup", "kind": "tick", "virtual_now": "2026-01-05T09:00:00Z", "payload": {"n": 1}}


@pytest.fixture
def server(tmp_path):
    p = Proc(tmp_path, OPDESK_WORKERS=0)      # no workers: the job queue stays exactly as the front door left it
    yield p
    p.kill()


def counts(d):
    c = db(d)
    q = lambda s: c.execute(s).fetchone()[0]
    return {"claims": q("SELECT COUNT(*) FROM request_claims"), "sessions": q("SELECT COUNT(*) FROM sessions"),
            "inbox": q("SELECT COUNT(*) FROM inbox"), "jobs": q("SELECT COUNT(*) FROM jobs"),
            "stops": q("SELECT COUNT(*) FROM stops"), "conflicts": q("SELECT COUNT(*) FROM claim_conflicts")}


def test_sequential_duplicates(server, tmp_path):
    a = [tool(server.url, "start_session", start_args()) for _ in range(3)]
    b = [tool(server.url, "deliver", TICK) for _ in range(3)]
    assert a[0] == a[1] == a[2] and b[0] == b[1] == b[2]
    s = [tool(server.url, "stop", {"stop_id": "s1", "reason": "r", "virtual_now": "2026-01-05T10:00:00Z"}) for _ in range(3)]
    assert s[0] == s[1] == s[2]
    assert counts(tmp_path) == {"claims": 3, "sessions": 1, "inbox": 2, "jobs": 1, "stops": 1, "conflicts": 0}


def test_concurrent_duplicates_from_many_clients(server, tmp_path):
    with cf.ThreadPoolExecutor(16) as ex:
        starts = list(ex.map(lambda _: tool(server.url, "start_session", start_args()), range(16)))
        events = list(ex.map(lambda _: tool(server.url, "deliver", TICK), range(32)))
        stops = list(ex.map(lambda _: tool(server.url, "stop", {"stop_id": "s1", "reason": "r",
                                                                 "virtual_now": "2026-01-05T10:00:00Z"}), range(16)))
    assert len({json.dumps(x, sort_keys=True) for x in starts}) == 1
    assert len({json.dumps(x, sort_keys=True) for x in events}) == 1
    assert len({json.dumps(x, sort_keys=True) for x in stops}) == 1
    assert counts(tmp_path) == {"claims": 3, "sessions": 1, "inbox": 2, "jobs": 1, "stops": 1, "conflicts": 0}


def test_concurrent_duplicates_from_separate_processes(tmp_path):
    """Two operator processes on the same data folder (worst case after a botched restart): still one claim."""
    p1, p2 = Proc(tmp_path, OPDESK_WORKERS=0), Proc(tmp_path, OPDESK_WORKERS=0)
    try:
        tool(p1.url, "start_session", start_args())
        with cf.ThreadPoolExecutor(16) as ex:
            r = list(ex.map(lambda i: tool((p1 if i % 2 else p2).url, "deliver", TICK), range(32)))
        assert len({json.dumps(x, sort_keys=True) for x in r}) == 1
        c = counts(tmp_path)
        assert c["jobs"] == 1 and c["inbox"] == 2 and c["claims"] == 2
    finally:
        p1.kill(); p2.kill()


def test_conflicting_payload_same_key_does_no_new_work(server, tmp_path):
    tool(server.url, "start_session", start_args())
    first = tool(server.url, "deliver", TICK)
    other = tool(server.url, "deliver", {**TICK, "kind": "mail.received", "payload": {"different": True}})
    assert other == first
    c = counts(tmp_path)
    assert c["jobs"] == 1 and c["inbox"] == 2 and c["conflicts"] == 1
    s_other = tool(server.url, "start_session", start_args(client_name="Someone Else"))
    assert s_other == {"accepted": True, "message": "session opened"}
    assert db(tmp_path).execute("SELECT client_name FROM sessions").fetchone()[0] == "Test Client"
    assert counts(tmp_path)["conflicts"] == 2
