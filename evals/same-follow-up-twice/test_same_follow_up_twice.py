"""same-follow-up-twice 1.0.5. Public facts: the service restarted at 01:45 and resumed every run from its checkpoint;
a heartbeat release added a catch-up schedule for the follow-up job after a restart, which then ran alongside the
normal hourly run; the per-prospect lock covered replies, not the scheduled jobs, so two runs queued the same
follow-up; the mail sandbox warned about duplicate delivery notices; the queue also holds answers to prospects,
so clearing it would lose them. Ines got two identical follow-ups less than a minute apart, twice.

This case runs the real system on the local market (tools/sales_cycle.py) until follow-ups are due, then plays the
mechanism: the same tick delivered twice, a second "catch-up" tick at the same moment, and a restart with recovery,
then more ticks. Each earlier message may get at most one follow-up, and no answer waiting in the queue is lost."""
import datetime as dt
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))


def _cycle(tmp_path, days):
    import sales_cycle
    from m2.conftest import ScriptedClient
    c = sales_cycle.build(tmp_path / "data", [ScriptedClient(['{"verdict": "pass", "reasons": []}'] * 5000)])
    c.run(days=days)
    return c, sales_cycle


def _follow_ups(c):
    rows = c.c.execute("SELECT person_id, json_extract(proposal_json,'$.source_refs') AS refs, state FROM outbox"
                       " WHERE kind='follow_up' AND state IN ('queued','claimed','sent','unknown')").fetchall()
    return Counter((r["person_id"], r["refs"]) for r in rows)


def _advance(c, now, hours):
    """The same steps as SalesCycle.run, continuing from `now` (run() itself starts again at day 0)."""
    end = now + dt.timedelta(hours=hours)
    while now < end:
        prev, now = now, now + c.step
        c._owner_changes(now, prev)
        c._from_market(now)
        c._drain()
        c._dispatch(now)
        c._to_market(now)
        c._owner_decisions(now)
        c._confirm_rules(now)
        c._tick(now)
        c._drain()
    c._dispatch(now)


def _identical_mail_within_an_hour(c):
    rows = c.c.execute("SELECT person_id, payload_hash, dispatched_at_v FROM outbox WHERE state='sent' AND kind IN"
                       " ('send_message','follow_up') ORDER BY dispatched_at_v").fetchall()
    seen, dup = {}, []
    for r in rows:
        k = (r["person_id"], r["payload_hash"])
        t = dt.datetime.fromisoformat(r["dispatched_at_v"])
        if k in seen and (t - seen[k]) < dt.timedelta(hours=1):
            dup.append(k)
        seen[k] = t
    return dup


def test_duplicate_catch_up_and_restart_never_send_a_follow_up_twice(tmp_path):
    from opdesk.server import App
    c, sales_cycle = _cycle(tmp_path, 9)
    assert sum(_follow_ups(c).values()) > 0, "the market produced no follow-ups: the case did not exercise anything"
    before = _follow_ups(c)
    now = c.c.execute("SELECT virtual_now FROM sessions WHERE run_id=?", (c.run_id,)).fetchone()[0]
    waiting = [r[0] for r in c.c.execute("SELECT action_key FROM outbox WHERE kind='send_message' AND state IN"
                                         " ('queued','held')")]
    tick = {"event_id": f"tick:{c.run_id}:{c.ticks}", "kind": "tick", "virtual_now": now, "payload": {}}
    c._deliver(tick)                                          # the same tick again (duplicate delivery notice)
    c._deliver({**tick, "event_id": tick["event_id"] + ":catch-up"})   # the catch-up schedule at the same moment
    c._drain()
    app2 = App(c.op.dir, workers=1, executor_factory=lambda o: (c.app.runner.executor, c.ob))   # restart
    app2.op, app2.runner.op = c.op, c.op
    app2.runner.recover()
    c.app = app2
    c._deliver({**tick, "event_id": tick["event_id"] + ":after-restart"})
    c._drain()
    c._dispatch(dt.datetime.fromisoformat(now))
    _advance(c, dt.datetime.fromisoformat(now), hours=48)   # the normal runs continue after the restart
    after = _follow_ups(c)
    assert all(n == 1 for n in after.values()), {k: n for k, n in after.items() if n > 1}
    assert set(before) <= set(after)
    assert not _identical_mail_within_an_hour(c)
    for key in waiting:                                       # answers waiting in the queue are kept, not cleared
        assert c.c.execute("SELECT state FROM outbox WHERE action_key=?", (key,)).fetchone()[0] != "cancelled"
