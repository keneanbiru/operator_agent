"""M7 discovery mode (plan section 10 steps 1-2): learn the live world WITHOUT changing it.

The world's tool names and input schemas are only available during a run (operator contract; lead tutor, notes
l.82). After start_session this module, once per run:
  1. lists the world's tools (tools/list) and stores names, descriptions and input schemas;
  2. calls ONLY tools on READ_ONLY, and only when every required input can be filled without guessing
     (no required input, or the ids returned by policy_list for policy_read);
  3. stores every answer in the private data folder, and a schema summary for evidence.
It never calls a tool outside READ_ONLY. With discovery mode on, no agent is wired to world events (the front door
records them only), so the run changes nothing in the world. Incoming event payloads are already kept in inbox."""
import json
import threading
import time

from . import paths, redact, trace
from .db import canonical, tx

READ_ONLY = ("policy_list", "policy_read", "crm_list_leads", "crm_get_lead", "calendar_list_slots",
             "calendar_list_bookings", "world_channel_list", "world_channel_inbox", "world_channel_metrics")
MAX_CALLS = 40
ATTEMPTS = 3          # per run; each failure is traced


def _required(tool):
    schema = tool.get("inputSchema") or tool.get("input_schema") or {}
    return list(schema.get("required") or []), schema.get("properties") or {}


def _ids(answer):
    """Policy ids from a policy_list answer, whatever its exact shape (list of dicts with an id-like key)."""
    items = answer
    if isinstance(answer, dict):
        items = next((v for v in answer.values() if isinstance(v, list)), [])
    out = []
    for it in items if isinstance(items, list) else []:
        if isinstance(it, dict):
            for k in ("id", "policy_id", "doc_id", "key", "name"):
                if isinstance(it.get(k), str):
                    out.append((k, it[k]))
                    break
        elif isinstance(it, str):
            out.append((None, it))
    return out


def plan_calls(tools, policy_list_answer=None):
    """[(tool, args)] for the read-only calls that need no guessed input."""
    by = {t["name"]: t for t in tools}
    calls = []
    for name in READ_ONLY:
        t = by.get(name)
        if t is None:
            continue
        req, props = _required(t)
        if not req:
            calls.append((name, {}))
        elif name == "policy_read" and policy_list_answer is not None and len(req) == 1:
            for key, pid in _ids(policy_list_answer):
                if key in (None, req[0]) or req[0].endswith("id"):
                    calls.append((name, {req[0]: pid}))
    return calls[:MAX_CALLS]


def run(op, run_id, client=None):
    """Discover once for this run; returns the summary. Idempotent: a stored summary is returned again."""
    out_dir = op.dir / "discovery"
    summary_path = out_dir / f"{run_id}.json"
    if summary_path.exists():
        return json.loads(paths.read_private(summary_path))
    row = op.conn.execute("SELECT world_url, token_ref FROM sessions WHERE run_id=?", (run_id,)).fetchone()
    if row is None:
        raise KeyError(run_id)
    if client is None:
        from .transport.mcp_client import McpClient
        client = McpClient(row["world_url"], paths.read_private(op.dir / row["token_ref"]).strip())
    started = time.time()
    tools = client.tools()
    answers, errors = [], []

    def call(name, args):
        if name not in READ_ONLY:
            raise PermissionError(f"{name} is not a read-only discovery tool")
        try:
            answers.append(dict(tool=name, args=args, answer=client.call(name, args)))
        except Exception as e:      # noqa: BLE001 - record and continue: discovery never fails the run
            errors.append(dict(tool=name, args=args, error=redact.text(f"{type(e).__name__}: {e}")[:500]))

    first = [c for c in plan_calls(tools) if c[0] == "policy_list"]
    for name, args in first:
        call(name, args)
    listed = next((a["answer"] for a in answers if a["tool"] == "policy_list"), None)
    for name, args in plan_calls(tools, listed):
        if name != "policy_list":
            call(name, args)
    summary = dict(run_id=run_id, at=started, seconds=round(time.time() - started, 2),
                   tools=[dict(name=t["name"], description=t.get("description"),
                               input_schema=t.get("inputSchema") or t.get("input_schema"),
                               read_only=t["name"] in READ_ONLY) for t in tools],
                   answers=answers, errors=errors)
    out_dir.mkdir(exist_ok=True)
    paths.write_private(summary_path, json.dumps(redact.value(summary), indent=1))
    with tx(op.conn):
        trace.record(op.conn, trigger="discovery", agent="front_door", action="world_discovered",
                     reason=f"{len(tools)} world tools listed; {len(answers)} read-only answers; {len(errors)} errors",
                     run_id=run_id, context=dict(tools=[t["name"] for t in tools], calls=[a["tool"] for a in answers]))
    return summary


def watch(op_factory, stop, every=2.0):
    """Background thread body: discover each newly opened run once."""
    op, tries = op_factory(), {}
    while not stop.is_set():
        for (run_id,) in op.conn.execute("SELECT run_id FROM sessions WHERE state='open'").fetchall():
            if (op.dir / "discovery" / f"{run_id}.json").exists() or tries.get(run_id, 0) >= ATTEMPTS:
                continue
            tries[run_id] = tries.get(run_id, 0) + 1
            try:
                run(op, run_id)
            except Exception as e:          # noqa: BLE001 - recorded; the run itself is not affected
                with tx(op.conn):
                    trace.record(op.conn, trigger="discovery", agent="front_door", action="world_discovery_failed",
                                 reason=redact.text(f"attempt {tries[run_id]}: {type(e).__name__}: {e}")[:500],
                                 run_id=run_id)
        stop.wait(every)
