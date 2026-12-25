"""M5 planner unit checks: owner cap, opted-out people, replayed ticks, small samples."""
import json
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
NOW = "2027-01-05T07:00:00+00:00"


class Runner:
    """Records starts; the planner's own transaction and rows are real."""
    def __init__(self, env):
        from market.sim import PublicDirectory
        self.op = env.op
        self.executor = SimpleNamespace(directory=PublicDirectory(ROOT / "market"))
        self.started = []

    def start(self, run, prospect, wid, saved, kind="skeleton", atomic=False):
        self.started.append(wid)


def _ready(env, cap):
    from market.sim import PublicDirectory
    env.change([{"op": "set", "path": "params.global_daily_send_cap", "value": cap}], why="cap")
    env.set_call_hours()
    d = PublicDirectory(ROOT / "market")
    for pid in d.ids():
        env.c.execute("INSERT INTO workflows(workflow_id, run_id, prospect_id, thread_id, kind, saved_input_json, state,"
                      " created_at, updated_at) VALUES (?,?,?,?,'agent_task','{}','completed',0,0)",
                      (f"plan:research:{pid}", env.run, pid, f"t:{pid}"))
    env.c.commit()
    return d


def test_cap_opt_out_and_replay(env):
    from opdesk import campaign
    d = _ready(env, cap=2)
    first = [p["person_id"] for p in d.company(d.ids()[0])["people"]][0]
    env.c.execute("INSERT INTO people(person_id, run_id, company, opted_out_at_v, opt_out_source, updated_at) "
                  "VALUES (?,?,?,?, 'test', 0)", (first, env.run, d.ids()[0], NOW))
    env.c.commit()
    r = Runner(env)
    out = campaign.plan(r, env.run, env.reg(), NOW)
    assert len(out["contacts"]) == 2 and first not in [p for _c, p in out["contacts"]]
    assert len(out["forecasts"]) == 2
    again = campaign.plan(r, env.run, env.reg(), "2027-01-05T09:00:00+00:00")      # replayed / later tick, same day
    assert again["contacts"] == [] and again["forecasts"] == []
    assert env.c.execute("SELECT count(*) FROM campaign_days").fetchone()[0] == 1
    assert len([w for w in r.started if w.startswith("plan:contact:")]) == 2


def test_small_sample_changes_nothing(env):
    from opdesk import campaign
    for i in range(campaign.MIN_SCORED - 1):
        env.c.execute("INSERT INTO forecasts(forecast_id, run_id, subject, metric, prediction, outcome_rule, "
                      "created_at_v, horizon_v, strategy_version, evidence, outcome, scored_at_v, brier) "
                      "VALUES (?,?,?,?,0.5,'r',?,?,0,'{}',0,?,0.25)", (f"fc{i}", env.run, f"p{i}", campaign.METRIC,
                                                                      NOW, NOW, NOW))
    env.c.commit()
    assert campaign.learn(env.c, env.run, env.reg(), NOW) is None
    assert campaign.strategy(env.c, env.run)["version"] == 0
