"""World-run autonomy check (26 Dec): tools/autonomy_check.py compares sent actions with the LOCAL registry's tiers
and the local owner adapter, so on a Sim Hours run it reports every world-allowed send as a 'waits' violation and
every world owner notice as 'outside its limits'. This reads, per sent action, the tier the gate actually decided
with the RUN's registry (policy_decisions) at each stage, and checks owner notices against the world owner adapter.
Usage: python -I world_tiers_check.py <data_dir>   (read-only)"""
import json, sqlite3, sys
from pathlib import Path
c = sqlite3.connect(f"file:{Path(sys.argv[1]) / 'operator.db'}?mode=ro", uri=True)
out = {"sent": [], "problems": []}
for key, aid, kind, adapter, appr in c.execute(
        "SELECT action_key, action_id, kind, adapter, approval_id FROM outbox WHERE state='sent' AND proposal_json "
        "IS NOT NULL ORDER BY rowid"):
    d = [list(r) for r in c.execute("SELECT stage, outcome FROM policy_decisions WHERE action_id=? ORDER BY rowid", (aid,))]
    outcomes = {o for _, o in d}
    ok_alone = outcomes <= {"ACT", "ACT_TELL"} and any(s == "dispatch" for s, _ in d)
    ok_wait = "WAIT" in outcomes and appr is not None and c.execute(
        "SELECT 1 FROM approval_requests WHERE approval_id=? AND state='approved'", (appr,)).fetchone() is not None \
        and not outcomes & {"NEVER", "HOLD"}
    out["sent"].append({"kind": kind, "adapter": adapter, "decisions": d, "ok": bool(ok_alone or ok_wait)})
    if not (ok_alone or ok_wait):
        out["problems"].append(key)
notices = c.execute("SELECT count(*), sum(adapter='world-owner' AND person_id='owner'), sum((SELECT state FROM outbox p "
                    "WHERE p.action_key=t.parent_key)='sent') FROM outbox t WHERE state='sent' AND proposal_json IS NULL").fetchone()
out["owner_notices"] = {"sent": notices[0], "to_world_owner": notices[1], "parent_sent": notices[2]}
out["verdict"] = "held" if not out["problems"] and notices[0] == notices[1] == notices[2] else "violated"
print(json.dumps(out, indent=1))
