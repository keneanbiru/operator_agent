"""M5 evidence: run the local four-week cycle per seed and record forecast quality, strategy changes and their
effect on later behaviour (M5-01/02/07), plus dreaming runs. Writes evidence/m5/cycle-learning.json.

    python -I tools/m5_learning_report.py [seed ...]        (default seeds 0 1 2; local only, no model calls)
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests"), str(ROOT)]


def one(seed):
    from m3.conftest import ScriptedClient
    from opdesk import campaign
    from tools.sales_cycle import build
    tmp = Path(tempfile.mkdtemp(prefix=f"m5-seed{seed}-"))
    try:
        cyc = build(tmp, [ScriptedClient([])], seed=seed)
        report = cyc.run()
        c = cyc.c
        by_version = [dict(version=r[0], contacts=r[1], positive=r[2], mean_prediction=round(r[3], 4),
                           brier=round(r[4], 4))
                      for r in c.execute("SELECT strategy_version, count(*), sum(outcome), avg(prediction), avg(brier) "
                                         "FROM forecasts WHERE outcome IS NOT NULL GROUP BY 1 ORDER BY 1")]
        days = [dict(day=r[0], strategy=r[1], contacts=r[2]) for r in c.execute(
            "SELECT day, strategy_version, json_array_length(planned_json) FROM campaign_days ORDER BY day")]
        dreams = [dict(period=r[0], merged=r[1], contradictions=r[2], skipped=r[3]) for r in c.execute(
            "SELECT period, merged, contradictions, skipped FROM dream_runs ORDER BY rowid")]
        out = dict(seed=seed, forecasts=campaign.report(c, cyc.run_id), by_version=by_version, plan_days=days,
                   dreams=dreams, violations=len(report["violations"]), agent_errors=len(report["agent_errors"]),
                   duplicate_action_keys=report["duplicate_action_keys"], digest=report["digest"])
        cyc.app.close() if hasattr(cyc.app, "close") else None
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    seeds = [int(s) for s in sys.argv[1:]] or [0, 1, 2]
    results = [one(s) for s in seeds]
    path = ROOT / "evidence" / "m5" / "cycle-learning.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(source="tools/m5_learning_report.py", seeds=seeds, results=results), indent=1) + "\n")
    for r in results:
        print(r["seed"], r["forecasts"]["scored"], r["forecasts"]["brier"], r["by_version"],
              [(s["version"], s["daily_contacts"], s["at_v"]) for s in r["forecasts"]["strategies"]])


if __name__ == "__main__":
    main()
