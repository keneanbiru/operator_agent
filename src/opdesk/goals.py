"""Virtual daily reports use the existing local UTC day identity."""
from datetime import timedelta
from . import policy, registry
from .agents.pipeline import goal_report
from .db import canonical, tx


def tick(runner, job, stamp, owns):
    c, run = runner.op.conn, job["run_id"]
    now = policy.vtime(policy.utc_iso(stamp))
    with tx(c):
        if not owns(c, job):
            return
        row = c.execute("SELECT * FROM goals WHERE run_id=? AND goal_id='campaign'", (run,)).fetchone()
        if row and (row["state"] != "active" or now < policy.vtime(row["due_v"])):
            return
        goal = registry.current(c, run, runner.executor.reg_loader()).owner["goal"]
        start = c.execute("SELECT virtual_start FROM sessions WHERE run_id=?", (run,)).fetchone()[0]
        end = policy.vtime(start) + timedelta(days=goal["horizon_days"])
        report = goal_report(c, run, {**goal, "now_v": stamp})
        state = "met" if report["achieved"] >= goal["target"] else "expired" if now >= end else "active"
        due = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        c.execute("INSERT OR REPLACE INTO goals VALUES(?,'campaign',NULL,?,?,?,?,?,?,?,?,?)",
                  (run, goal["text"], canonical(goal), "heartbeat", min(due,end).isoformat(),
                   end.isoformat(), canonical(report), "target, deadline or session stop", stamp, state))
        task = dict(kind="heartbeat", run_id=run, now_v=stamp)
        runner.start(run, "-", f"goal:{run}:{now.date()}", {"agent":"lead-agent", "task":task},
                     kind="agent_task", atomic=True)
