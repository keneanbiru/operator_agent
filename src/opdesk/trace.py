"""Step traces (plan §2, F10; test M2-12 later). Every step records trigger, agent, context, model, cost, action, reason.

Rules enforced here, not left to callers:
  - a step with no model call says model "n/a" and cost_status "none" (cost 0.0);
  - a model step must name the model; its cost is "actual", "estimated" or "unknown" (unknown cost is NOT zero);
  - the context field holds a manifest (ids, hashes, token counts), never secrets: credential-looking text in any
    field is REDACTED before storage (never raised: a trace must not be able to undo a safety action such as a stop,
    review H5).
"""
import json, time

from . import redact
from .db import canonical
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
    ctx = canonical(redact.value(context or {}))
    action, reason = redact.text(str(action)), redact.text(str(reason))
    result = None if result is None else redact.text(str(result))
    error = None if error is None else redact.text(str(error))
    cur = conn.execute(
        "INSERT INTO trace_steps(run_id, workflow_id, action_id, trigger, agent, context_json, model, cost_usd,"
        " cost_status, action, reason, source_ids, policy_version, context_version, result, error, real_at, virtual_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (redact.text(run_id), redact.text(workflow_id), redact.text(action_id), redact.text(trigger), redact.text(agent),
         ctx, redact.text(model), cost_usd, cost_status, action, reason,
         json.dumps([redact.text(str(x)) for x in source_ids]), redact.text(policy_version),
         redact.text(context_version),
         None if result is None else str(result)[:2000], None if error is None else str(error)[:2000],
         time.time(), redact.text(virtual_at)))
    return cur.lastrowid
