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


# Cost classes (user clarification 5, 25 Dec): what KIND of cost a model step had. cost_status (kept from M1) says how
# certain the dollar figure is. No dollar amount is ever invented: subscription and unknown carry none.
COST_CLASSES = {"actual": "actual", "free": "actual", "estimated": "estimated", "subscription": "unknown",
                "unknown": "unknown"}


def record(conn, *, trigger, agent, action, reason, context=None, model="n/a", cost_usd=None, cost_status=None,
           cost_class=None, prospect_id=None, run_id=None, workflow_id=None, action_id=None, source_ids=(),
           policy_version=None, context_version=None, result=None, error=None, virtual_at=None) -> int:
    for name in REQUIRED:
        if not locals()[name]:
            raise TraceError(f"trace field missing: {name}")
    if model == "n/a":
        if cost_status not in (None, "none") or cost_usd not in (None, 0, 0.0) or cost_class not in (None, "none"):
            raise TraceError("a step without a model call has no model cost")
        cost_status, cost_usd, cost_class = "none", 0.0, "none"
    else:
        if cost_class is None and cost_status in ("actual", "estimated", "unknown"):
            cost_class = cost_status               # M1 callers: their status is their class
        if cost_class not in COST_CLASSES:
            raise TraceError("a model step must give its cost class: actual, free, subscription, estimated or unknown")
        if cost_status is not None and cost_status != COST_CLASSES[cost_class]:
            raise TraceError(f"cost status {cost_status!r} contradicts cost class {cost_class!r}")
        cost_status = COST_CLASSES[cost_class]
        if cost_class == "free":
            if cost_usd not in (None, 0, 0.0):
                raise TraceError("a free call costs 0")
            cost_usd = 0.0
        elif cost_class in ("subscription", "unknown"):
            cost_usd = None                        # M1 rule kept: a figure given here is dropped, never stored
        elif cost_usd is None or cost_usd < 0:
            raise TraceError("actual/estimated cost needs a non-negative number")
    ctx = canonical(redact.value(context or {}))
    action, reason = redact.text(str(action)), redact.text(str(reason))
    result = None if result is None else redact.text(str(result))
    error = None if error is None else redact.text(str(error))
    cur = conn.execute(
        "INSERT INTO trace_steps(run_id, workflow_id, action_id, trigger, agent, context_json, model, cost_usd,"
        " cost_status, action, reason, source_ids, policy_version, context_version, result, error, real_at, virtual_at,"
        " cost_class, prospect_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (redact.text(run_id), redact.text(workflow_id), redact.text(action_id), redact.text(trigger), redact.text(agent),
         ctx, redact.text(model), cost_usd, cost_status, action, reason,
         json.dumps([redact.text(str(x)) for x in source_ids]), redact.text(policy_version),
         redact.text(context_version),
         None if result is None else str(result)[:2000], None if error is None else str(error)[:2000],
         time.time(), redact.text(virtual_at), cost_class, redact.text(prospect_id)))
    return cur.lastrowid
