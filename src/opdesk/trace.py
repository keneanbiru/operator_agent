"""Step traces (plan §2, F10; test M2-12 later). Every step records trigger, agent, context, model, cost, action, reason.

Rules enforced here, not left to callers:
  - a step with no model call says model "n/a" and cost_status "none" (cost 0.0);
  - a model step must name the model; its cost is "actual", "estimated" or "unknown" (unknown cost is NOT zero);
  - the context field holds a manifest (ids, hashes, token counts), never secrets: values that look like keys or
    tokens are refused.
"""
import json, re, time

from .db import canonical

SECRETISH = re.compile(r"(sk-[A-Za-z0-9_-]{16,}|whsec_[A-Za-z0-9+/=]{8,}|Bearer\s+\S{12,}|ghp_[A-Za-z0-9]{20,}|"
                       r"AIza[0-9A-Za-z_-]{20,}|nvapi-[A-Za-z0-9_-]{20,})")
REQUIRED = ("trigger", "agent", "action", "reason")


class TraceError(ValueError):
    pass


def record(conn, *, trigger, agent, action, reason, context=None, model="n/a", cost_usd=None, cost_status=None,
           run_id=None, workflow_id=None, action_id=None, source_ids=(), policy_version=None, context_version=None,
           result=None, error=None, virtual_at=None) -> int:
    for name in REQUIRED:
        if not locals()[name]:
            raise TraceError(f"trace field missing: {name}")
    if model == "n/a":
        if cost_status not in (None, "none") or cost_usd not in (None, 0, 0.0):
            raise TraceError("a step without a model call has no model cost")
        cost_status, cost_usd = "none", 0.0
    else:
        if cost_status not in ("actual", "estimated", "unknown"):
            raise TraceError("a model step must say whether its cost is actual, estimated or unknown")
        if cost_status == "unknown":
            cost_usd = None
        elif cost_usd is None:
            raise TraceError("actual/estimated cost needs a number")
    ctx = canonical(context or {})
    blob = " ".join(str(x) for x in (ctx, action, reason, result, error))
    if SECRETISH.search(blob):
        raise TraceError("trace refused: looks like it contains a secret")
    cur = conn.execute(
        "INSERT INTO trace_steps(run_id, workflow_id, action_id, trigger, agent, context_json, model, cost_usd,"
        " cost_status, action, reason, source_ids, policy_version, context_version, result, error, real_at, virtual_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (run_id, workflow_id, action_id, trigger, agent, ctx, model, cost_usd, cost_status, action, reason,
         json.dumps(list(source_ids)), policy_version, context_version,
         None if result is None else str(result)[:2000], None if error is None else str(error)[:2000],
         time.time(), virtual_at))
    return cur.lastrowid
