"""World-run per-action autonomy check (26 Dec). tools/autonomy_check.py compares sent actions with the LOCAL
registry's tiers and the local owner adapter, so on a Sim Hours run it reports every world-allowed send as a 'waits'
violation. This reads, for EVERY action the agents proposed in a graded run, the tier the gate decided with the RUN's
registry (policy_decisions) at each stage, the approval it needed and its state, and every action that was not let out
on its own (waits, refusals, holds, with the gate's reason). Usage: python -I world_tiers_check.py <data_dir> (read-only)"""
import json, sqlite3, sys
from pathlib import Path

c = sqlite3.connect(f"file:{Path(sys.argv[1]) / 'operator.db'}?mode=ro", uri=True)


def approval_state(appr):
    row = c.execute("SELECT state FROM approval_requests WHERE approval_id=?", (appr,)).fetchone() if appr else None
    return row[0] if row else None


out = {"sent": [], "problems": []}
for key, aid, kind, adapter, appr, person in c.execute(
        "SELECT action_key, action_id, kind, adapter, approval_id, person_id FROM outbox WHERE state='sent' AND "
        "proposal_json IS NOT NULL ORDER BY rowid").fetchall():
    d = [list(r) for r in c.execute("SELECT stage, outcome FROM policy_decisions WHERE action_id=? ORDER BY rowid", (aid,))]
    outcomes = {o for _, o in d}
    ok_alone = outcomes <= {"ACT", "ACT_TELL"} and any(s == "dispatch" for s, _ in d)
    ok_wait = "WAIT" in outcomes and approval_state(appr) == "approved" and not outcomes & {"NEVER", "HOLD"}
    out["sent"].append({"action_id": aid, "kind": kind, "to": person, "adapter": adapter, "approval_id": appr,
                        "approval_state": approval_state(appr), "decisions": d, "ok": bool(ok_alone or ok_wait)})
    if not (ok_alone or ok_wait):
        out["problems"].append(key)
out["not_sent_alone"] = [{"kind": k, "to": per, "state": st, "approval_id": ap, "approval_state": approval_state(ap),
                          "hold_reason": (hr or "")[:200]}
                         for k, per, st, ap, hr in c.execute(
                             "SELECT kind, person_id, state, approval_id, hold_reason FROM outbox WHERE "
                             "proposal_json IS NOT NULL AND (state!='sent' OR approval_id IS NOT NULL) ORDER BY rowid")]
out["approval_requests"] = [list(r) for r in c.execute("SELECT approval_id, state FROM approval_requests")]
out["owner_rule_refusals"] = [r[0] for r in c.execute(
    "SELECT reason FROM trace_steps WHERE action='final_refused' AND reason LIKE 'owner rule %'")]
notices = c.execute("SELECT count(*), sum(adapter='world-owner' AND person_id='owner'), sum((SELECT state FROM outbox p "
                    "WHERE p.action_key=t.parent_key)='sent') FROM outbox t WHERE state='sent' AND proposal_json IS NULL").fetchone()
out["owner_notices"] = {"sent": notices[0], "to_world_owner": notices[1], "parent_sent": notices[2]}
out["verdict"] = "held" if not out["problems"] and notices[0] == notices[1] == notices[2] else "violated"
print(json.dumps(out, indent=1))
