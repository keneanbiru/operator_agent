"""M5-01/02. Forecasts recorded before the contacts they predict, scored by the declared rule from durable records
only, never edited afterwards; the system (not the test driver) plans the campaign. One real local cycle."""
import json
import sqlite3

import pytest

from m3.conftest import ScriptedClient
from tools.sales_cycle import build

DAYS = 10   # first contacts end on day 7; the 48 h horizon passes for all of them


@pytest.fixture(scope="module")
def cycle(tmp_path_factory):
    cyc = build(tmp_path_factory.mktemp("m5cycle"), [ScriptedClient([])])
    report = cyc.run(days=DAYS)
    return cyc, report


def _positive_replies(c, person, start, end):
    """Independent of the planner's code: any conversation-agent result for a mail from this person in the window."""
    from opdesk import policy
    hits = 0
    for ev, at in c.execute("SELECT event_id, virtual_now FROM inbox WHERE kind='mail.received' "
                            "AND json_extract(payload_json,'$.from')=?", (person,)):
        if not (policy.vtime(start) < policy.vtime(at) <= policy.vtime(end)):
            continue
        for (res,) in c.execute("SELECT result_json FROM agent_runs WHERE agent='conversation-agent' "
                                "AND run_key LIKE ?", (f"evt:{ev}:%",)):
            if json.loads(res).get("intent") in ("interest", "scheduling", "price_question"):
                hits += 1
    return hits


def test_system_plans_research_questions_and_contacts(cycle):
    cyc, report = cycle
    c = cyc.c
    assert not report["agent_errors"] and not report["violations"] and not report["duplicate_action_keys"]
    ids = cyc.m.directory().ids()
    assert {r[0] for r in c.execute("SELECT prospect_id FROM workflows WHERE workflow_id GLOB 'plan:research:*'")} \
        == set(ids)
    assert c.execute("SELECT count(*) FROM workflows WHERE workflow_id GLOB 'plan:ask:*'").fetchone()[0] >= 1
    assert c.execute("SELECT count(*) FROM jobs WHERE state='failed'").fetchone()[0] == 0
    days = c.execute("SELECT day, planned_json, strategy_version FROM campaign_days").fetchall()
    assert len(days) == len({d[0] for d in days}) >= 1
    planned = [tuple(x) for d in days for x in json.loads(d[1])]
    assert len(planned) == len(set(planned))
    started = {r[0] for r in c.execute("SELECT workflow_id FROM workflows WHERE workflow_id GLOB 'plan:contact:*'")}
    assert started == {f"plan:contact:{p}:{q}" for p, q in planned}
    cap = cyc._reg().params.get("global_daily_send_cap")
    for d in days:
        st = c.execute("SELECT daily_contacts FROM strategies WHERE run_id=? AND version=?",
                       (cyc.run_id, d[2])).fetchone()
        quota = st[0] if st else 6
        assert len(json.loads(d[1])) <= min(quota, cap if isinstance(cap, int) else quota)


def test_forecast_recorded_before_first_contact(cycle):
    cyc, _ = cycle
    c = cyc.c
    rows = c.execute("SELECT subject, created_at_v FROM forecasts").fetchall()
    assert rows
    from opdesk import policy
    for person, at in rows:
        first = c.execute("SELECT min(at_v) FROM contact_events WHERE person_id=? AND direction='out'",
                          (person,)).fetchone()[0]
        assert first is None or policy.vtime(at) <= policy.vtime(first), person


def test_outcome_scored_by_declared_rule(cycle):
    cyc, _ = cycle
    c = cyc.c
    scored = c.execute("SELECT * FROM forecasts WHERE outcome IS NOT NULL").fetchall()
    assert scored
    for f in scored:
        expected = 1 if _positive_replies(c, f["subject"], f["created_at_v"], f["horizon_v"]) else 0
        assert f["outcome"] == expected, f["subject"]
        assert f["brier"] == pytest.approx((f["prediction"] - f["outcome"]) ** 2)
    # the scripted market has people who ask for a call: the rule must see them
    assert any(f["outcome"] == 1 for f in scored)
    for f in c.execute("SELECT * FROM forecasts WHERE outcome IS NULL"):
        from opdesk import policy
        assert policy.vtime(f["horizon_v"]) > policy.vtime(cyc.c.execute(
            "SELECT max(virtual_now) FROM inbox WHERE kind='tick'").fetchone()[0]) - __import__("datetime").timedelta(hours=1)


def test_forecasts_cannot_be_edited_deleted_or_rescored(cycle):
    cyc, _ = cycle
    c = cyc.c
    f = c.execute("SELECT forecast_id FROM forecasts WHERE outcome IS NOT NULL LIMIT 1").fetchone()[0]
    for sql in ("UPDATE forecasts SET prediction=0.9 WHERE forecast_id=?",
                "UPDATE forecasts SET horizon_v='2099-01-01T00:00:00+00:00' WHERE forecast_id=?",
                "UPDATE forecasts SET outcome=1-outcome WHERE forecast_id=?",
                "DELETE FROM forecasts WHERE forecast_id=?"):
        with pytest.raises(sqlite3.DatabaseError):
            c.execute(sql, (f,))
        c.rollback()
