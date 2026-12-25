"""M5-04..07. Dreaming merges duplicates with provenance, flags contradictions without choosing, never resurrects
forgotten memory, is crash-safe (buffer kept until its commit), bounded, skips without new evidence, and - with
forecast learning - cannot change price, policy, permissions, approvals, budget or evals."""
import json
import re
from pathlib import Path

import pytest

from m1.helpers import driver

ROOT = Path(__file__).resolve().parents[2]
NOW = "2027-01-11T08:00:00+00:00"


def _put(env, key, value, ev, subject="acme"):
    from opdesk import memory
    return memory.put(env.c, run_id=env.run, scope="prospect", subject=subject, key=key, value=value, evidence=ev)


def _seed(env):
    _put(env, "need", "We need a booking page", "sim:e1")
    _put(env, "need", "we need  a Booking page", "sim:e2")          # same fact, second source
    _put(env, "budget", "$5,000", "sim:e3")
    _put(env, "budget", "$9,000", "sim:e4")                         # differs: a contradiction, not a decision
    _put(env, "timing", "by January 31", "sim:e5")                  # single value: nothing to merge


def _note(env, key, subject="acme"):
    from opdesk import dream
    found = [n for n in dream.notes(env.c, env.run, subject) if n["key"] == f"dream:{key}"]
    assert len(found) <= 1
    return found[0] if found else None


def test_merges_duplicates_with_provenance_and_flags_contradiction(env):
    from opdesk import dream
    _seed(env)
    before = [tuple(r) for r in env.c.execute("SELECT record_id, key, value, status FROM memory_records")]
    s = dream.run(env.c, env.run, NOW, period="week:t1")
    assert s["notes"] == 2 and s["merged"] == 1 and s["contradictions"] == 1 and s["read"] == 5
    need = _note(env, "need")
    assert need["kind"] == "inference" and need["value"]["contradiction"] is False
    assert need["value"]["sources"] == ["sim:e1", "sim:e2"] and need["value"]["distinct_values"] == 1
    budget = _note(env, "budget")["value"]
    assert budget["contradiction"] is True and budget["current"] == "$9,000"
    assert sorted(v["value"] for v in budget["values"]) == ["$5,000", "$9,000"]
    assert {s for v in budget["values"] for s in v["sources"]} == {"sim:e3", "sim:e4"}
    assert _note(env, "timing") is None
    row = env.c.execute("SELECT record_ids_json FROM memory_contradictions WHERE subject='acme' AND key='budget'").fetchone()
    assert len(json.loads(row[0])) == 2
    # originals untouched: dreaming adds notes, never rewrites the sourced records
    assert [tuple(r) for r in env.c.execute("SELECT record_id, key, value, status FROM memory_records "
                                            "WHERE key NOT GLOB 'dream:*'")] == before


def test_skips_without_new_evidence_and_never_repeats_a_period(env):
    from opdesk import dream
    _seed(env)
    dream.run(env.c, env.run, NOW, period="week:t1")
    assert dream.run(env.c, env.run, NOW, period="week:t1") == {"period": "week:t1", "skipped": "already done"}
    s = dream.run(env.c, env.run, NOW, period="week:t2")
    assert s["skipped"] == "no new evidence" and s["notes"] == 0
    assert env.c.execute("SELECT count(*) FROM memory_records WHERE key GLOB 'dream:*'").fetchone()[0] == 2


@pytest.mark.parametrize("kind", ["entry", "prospect"])
def test_never_resurrects_forgotten_memory(env, kind):
    from opdesk import dream, forget, owner
    _seed(env)
    dream.run(env.c, env.run, NOW, period="week:t1")
    target = env.c.execute("SELECT record_id FROM memory_records WHERE key='budget' AND status='current'").fetchone()[0] \
        if kind == "entry" else "acme"
    forget.forget(env.op, env.run, kind, target, owner.sign(env.op.dir, ("forget", env.run, kind, target)))
    assert _note(env, "budget") is None
    _put(env, "timing", "by February 2", "sim:e6", subject="other")          # new evidence elsewhere
    if kind == "entry":
        _put(env, "need", "We need a booking page", "sim:e7")              # new evidence for the same subject
    dream.run(env.c, env.run, NOW, period="week:t2")
    assert _note(env, "budget") is None
    for value in ("$9,000",):
        assert not env.c.execute("SELECT 1 FROM memory_records WHERE instr(value, ?)", (value,)).fetchone()
    if kind == "prospect":
        assert _note(env, "need") is None


def test_crash_before_commit_keeps_buffer_and_rerun_creates_no_duplicate(env, tmp_path):
    from opdesk import dream
    _seed(env)
    script = ("from opdesk.service import Operator\nfrom opdesk import dream\nop=Operator()\n"
              f"print(dream.run(op.conn, {env.run!r}, {NOW!r}, period='week:t1'))")
    r = driver(env.op.dir, script, OPDESK_CRASH_AT="dream:before_commit")
    assert r.returncode == 77, r.stderr
    assert env.c.execute("SELECT count(*) FROM dream_runs").fetchone()[0] == 0
    assert env.c.execute("SELECT count(*) FROM memory_records WHERE key GLOB 'dream:*'").fetchone()[0] == 0
    ok = driver(env.op.dir, script)
    assert ok.returncode == 0, ok.stderr
    again = driver(env.op.dir, script)                                     # restart after the commit
    assert again.returncode == 0 and "already done" in again.stdout
    assert env.c.execute("SELECT count(*) FROM memory_records WHERE key GLOB 'dream:*'").fetchone()[0] == 2
    assert env.c.execute("SELECT count(*) FROM dream_runs").fetchone()[0] == 1


def test_bounded_run_defers_the_rest_and_measures_itself(env):
    from opdesk import dream
    _seed(env)
    s1 = dream.run(env.c, env.run, NOW, period="week:t1", limit=3)
    assert s1["read"] == 3 and s1["deferred"] is True and "seconds" in s1
    s2 = dream.run(env.c, env.run, NOW, period="week:t2", limit=3)
    assert s2["read"] == 2 and s2["deferred"] is False
    assert _note(env, "budget")["value"]["contradiction"] is True
    step = env.c.execute("SELECT model, cost_usd, context_json FROM trace_steps WHERE action='dream_run' "
                         "ORDER BY rowid DESC LIMIT 1").fetchone()
    assert step["model"] == "n/a" and step["cost_usd"] == 0.0 and json.loads(step["context_json"])["read"] == 2


def test_targeted_run_after_owner_correction(env):
    from opdesk import dream
    _seed(env)
    env.c.execute("INSERT INTO owner_corrections VALUES ('cor_x', ?, 'act:x', '{}', 'reject', 'action', NULL, "
                  "'too generic', 'owner-developer', ?, 'nonce-x')", (env.run, NOW))
    env.c.commit()
    assert dream.period_due(env.c, env.run, NOW) == "targeted:cor_x"
    dream.maybe(env.c, env.run, NOW)
    y, w, _ = __import__("datetime").datetime.fromisoformat(NOW).isocalendar()
    assert dream.period_due(env.c, env.run, NOW) == f"week:{y}-W{w:02d}"


AUTHORITY = ("registry_changes", "approval_requests", "approval_history", "budget_limits", "budget_reservations",
             "pending_actions", "outbox", "owner_corrections", "suppression")


def _authority(env):
    from opdesk import registry
    snap = {t: env.c.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in AUTHORITY}
    reg = env.reg()
    snap["registry"] = (reg.version, json.dumps(reg.rules, sort_keys=True), json.dumps(reg.products, sort_keys=True))
    return snap


def test_learning_and_dreaming_cannot_change_authority(env):
    """M5-06: run both on evidence that forces a change; only memory notes and the planner's strategy change."""
    from opdesk import campaign, dream
    _seed(env)
    for i in range(12):                                       # wrong forecasts: predicted 0.5, nobody replied
        env.c.execute("INSERT INTO forecasts(forecast_id, run_id, subject, metric, prediction, outcome_rule, "
                      "created_at_v, horizon_v, strategy_version, evidence, outcome, scored_at_v, brier) "
                      "VALUES (?,?,?,?,0.5,'r',?,?,0,'{}',0,?,0.25)",
                      (f"fc{i}", env.run, f"p{i}", campaign.METRIC, NOW, NOW, NOW))
    env.c.commit()
    before = _authority(env)
    dream.run(env.c, env.run, NOW, period="week:t1")
    assert campaign.learn(env.c, env.run, env.reg(), NOW) == 1
    assert _authority(env) == before
    st = campaign.strategy(env.c, env.run)
    assert st["version"] == 1 and st["reply_rate"] == campaign.FLOOR and st["daily_contacts"] == 8
    # and statically: neither module writes an authority table
    for name in ("campaign.py", "dream.py"):
        src = (ROOT / "src/opdesk" / name).read_text()
        for table in AUTHORITY:
            assert not re.search(rf"(INSERT|UPDATE|DELETE)[^\"']*\b{table}\b", src, re.I), (name, table)


def test_learning_never_plans_above_the_owner_cap(env):
    from opdesk import campaign
    env.change([{"op": "set", "path": "params.global_daily_send_cap", "value": 7}], why="cap")
    for i in range(12):
        env.c.execute("INSERT INTO forecasts(forecast_id, run_id, subject, metric, prediction, outcome_rule, "
                      "created_at_v, horizon_v, strategy_version, evidence, outcome, scored_at_v, brier) "
                      "VALUES (?,?,?,?,0.5,'r',?,?,0,'{}',0,?,0.25)",
                      (f"fc{i}", env.run, f"p{i}", campaign.METRIC, NOW, NOW, NOW))
    env.c.commit()
    campaign.learn(env.c, env.run, env.reg(), NOW)
    assert campaign.strategy(env.c, env.run)["daily_contacts"] == 7
