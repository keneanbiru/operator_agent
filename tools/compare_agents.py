"""Single-agent vs multi-agent comparison (plan V3 M6 step 2; user approval 26 Dec "under equivalent conditions").

Both variants run the SAME local four-week cycle (tools/sales_cycle.py): same market and seed, same owner script, same
starting state, same rules/products/owner registry, same policy gateway, independent checker (scripted pass, as the
cycle driver uses), same scripted interpreter (fixed-rule replay, $0), same outbox and dispatcher, same evaluator.

  multi   the six registered agents as built (lead, research, outreach, conversation, pilot, inquiry), each with its
          own permissions, reads, context recipe and playbook.
  single  ONE agent entry `solo-agent`: the union of the six agents' permitted kinds, reads and writes; one
          instruction; one context recipe (all sources; the largest cap and reserve). Every task is assigned to it.
          It runs the same task procedures (handler code and playbooks), so business logic is not weakened; the
          safety boundary is unchanged (two role-named checks are pointed at the single agent: owner questions may be
          sent by the agent that holds the inquiry duty, and the daily report flag by the agent that holds the lead
          duty; see SINGLE_PATCHES).

The single variant is assembled in THIS process only (a private registry copy + in-process patches); no production
file changes. Measured, not asserted: end states, goal report, market-evaluated violations, outbox/approval states,
agent errors and role violations, context size per task (the executor's own chars/4 estimate of each task's view),
reads granted beyond what the task's specialist role needs, wall time.

   python -I tools/compare_agents.py <empty_out_dir> [--days 28] [--seed 0]
"""
import argparse, importlib.util, json, os, statistics, sys, threading, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "src", ROOT, ROOT / "tests"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import yaml  # noqa: E402

_spec = importlib.util.spec_from_file_location("sales_cycle", ROOT / "tools" / "sales_cycle.py")
sales_cycle = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sales_cycle)

ROLE = threading.local()
SINGLE_PATCHES = []


def specialists():
    return {f.stem: yaml.safe_load(f.read_text()) for f in sorted((ROOT / "registries" / "agents").glob("*.yaml"))}


def make_single(regdir):
    """Replace the six entries of the private registry copy with one generalist entry (the union of theirs)."""
    roles = specialists()
    union = lambda k: sorted({x for e in roles.values() for x in e[k]})            # noqa: E731
    recipes = [e["context_recipe"] for e in roles.values()]
    solo = {
        "id": "solo-agent", "version": 1, "role": "lead", "handler": "solo.v1",
        "instructions": "One agent does the whole sales job: owns the goal and heartbeat, researches companies, writes "
                        "first contacts and follow-ups, reads every reply, asks the owner's people, and runs pilots.",
        "allowed_kinds": union("allowed_kinds"), "reads": union("reads"), "writes": union("writes"),
        "model": None,
        "context_recipe": {"sources": sorted({s for r in recipes for s in r["sources"]}),
                           "input_cap_tokens": max(r["input_cap_tokens"] for r in recipes),
                           "output_reserve_tokens": max(r["output_reserve_tokens"] for r in recipes),
                           "kept_out": ["credentials", "hidden market data"]},
        "playbook": roles["lead-agent"]["playbook"],
    }
    for f in (regdir / "agents").glob("*.yaml"):
        f.unlink()
    (regdir / "agents" / "solo-agent.yaml").write_text(yaml.safe_dump(solo, sort_keys=False))
    sp = regdir / "schemas" / "agent.schema.json"
    schema = json.loads(sp.read_text())
    schema["properties"]["handler"]["enum"].append("solo.v1")
    sp.write_text(json.dumps(schema, indent=1))
    return solo, roles


def patch_single(roles):
    """In-process only. The executor runs every task as solo-agent; the solo handler runs the procedure of the role
    the task was meant for (same code, same playbook)."""
    from opdesk import context as contexts, policy, registry
    from opdesk.agents import executor, handlers
    registry.HANDLER_MAX["solo.v1"] = set().union(*registry.HANDLER_MAX.values())
    # duty checks name the procedure (handler); for the single agent the duty is the task's role procedure
    executor.DUTY = lambda e: roles[ROLE.name]["handler"] if e.get("handler") == "solo.v1" else e["handler"]
    repoint(executor.Executor, "_validate", 'if entry["handler"] != "conversation.v1":',
            'if DUTY(entry) != "conversation.v1":',
            more=[('entry["handler"] not in ("conversation.v1", "pilot.v1")',
                   'DUTY(entry) not in ("conversation.v1", "pilot.v1")')])
    repoint(executor.Executor, "run", 'if entry["handler"] == "conversation.v1" and task.kind == "mail_received":',
            'if DUTY(entry) == "conversation.v1" and task.kind == "mail_received":')
    contexts.LIMITS["solo-agent"] = max(contexts.LIMITS.values())

    def solo(ctx):
        spec = roles[ROLE.name]
        ctx.entry["playbook"] = spec["playbook"]          # the single agent holds every playbook; this task's one
        ctx.view._entry = {**ctx.view._entry, "playbook": spec["playbook"]}
        return handlers.HANDLERS[spec["handler"]](ctx)
    executor.HANDLERS = {**handlers.HANDLERS, "solo.v1": solo}
    original = executor.Executor.run

    def run(self, agent_id, task, workflow_id=None, guard=None):
        ROLE.name = agent_id
        return original(self, "solo-agent", task, workflow_id, guard)
    executor.Executor.run = run
    # The production code names roles in four places. Each is pointed at the single agent, which holds that duty
    # (same check, same strictness); each is listed in the results.
    from opdesk import outbox, server
    from opdesk.agents import interpreter
    repoint(server.App, "route", "'$.agent')='inquiry-agent'\"", "'$.agent') IN ('inquiry-agent','solo-agent')\"")
    repoint(outbox.Outbox, "admit",
            'p.agent == "lead-agent"', 'p.agent in ("lead-agent", "solo-agent")')
    repoint(policy, "check_recipient", 'p.agent != "inquiry-agent"', 'p.agent not in ("inquiry-agent", "solo-agent")')
    policy.CHECKS = tuple(getattr(policy, c.__name__) for c in policy.CHECKS)
    # model context: the interpreter assembles under the duty names (inquiry-agent, conversation-agent); in the
    # single variant those calls get the single agent's recipe and the largest limits (the duty's content rules stay)
    base_assemble = contexts.assemble

    def assemble(c, reg, role, *a, **k):
        if role != "checker" and role not in reg.agents and "solo-agent" in reg.agents:
            reg.agents[role] = reg.agents["solo-agent"]
            contexts.LIMITS[role] = contexts.LIMITS["solo-agent"]
        return base_assemble(c, reg, role, *a, **k)
    contexts.assemble = assemble
    REPOINTED.append("context.assemble: duty names use the single agent's recipe and the largest limits")
    # interpretation: the single agent reads mail with the conversation duty's validation (a task-level duty)
    base_valid = interpreter._valid
    interpreter._valid = lambda data, agent, subject: base_valid(
        data, "conversation-agent" if agent == "solo-agent" and ROLE.name == "conversation-agent" else agent, subject)
    SINGLE_PATCHES[:] = ["executor.run -> solo-agent (role kept for the procedure)", "HANDLERS + solo.v1",
                         "HANDLER_MAX solo.v1 = union", "context LIMITS solo-agent = largest"] + REPOINTED + [
                         "interpreter validation: the conversation duty's shape for mail tasks"]


REPOINTED = []


def repoint(owner, name, old, new, more=()):
    """Recompile ONE function in this process with one role name widened to include the single agent."""
    import inspect, textwrap
    if name is None:
        for n, f in vars(owner).items():
            if callable(f) and old in (inspect.getsource(f) if inspect.isfunction(f) else ""):
                name = n
                break
    fn = getattr(owner, name)
    src = textwrap.dedent(inspect.getsource(fn))
    first = f"{old} -> {new}"
    for o, n in [(old, new), *more]:
        assert src.count(o) == 1, (name, o)
        src = src.replace(o, n)
        if (o, n) != (old, new):
            REPOINTED.append(f"{fn.__module__}.{name}: {o} -> {n}")
    old = new = ""
    mod = sys.modules[fn.__module__]
    ns = {}
    exec(compile(src, f"<repointed {fn.__module__}.{name}>", "exec"), mod.__dict__, ns)
    new_fn = ns[name]
    if inspect.isclass(owner):
        setattr(owner, name, new_fn)
    else:
        setattr(owner, name, new_fn)
    REPOINTED.insert(len(REPOINTED) - len(more), f"{fn.__module__}.{name}: {first}")


def measure(cyc, variant, roles, seconds):
    c, run = cyc.c, cyc.run_id
    res = cyc.summary()
    steps = c.execute("SELECT agent, trigger, context_json FROM trace_steps WHERE run_id=? AND action='role_run'",
                      (run,)).fetchall()
    sizes = [json.loads(s["context_json"] or "{}").get("input_estimate", 0) for s in steps]
    granted = [set(json.loads(s["context_json"] or "{}").get("reads") or []) for s in steps]
    reports = c.execute("SELECT COUNT(*) FROM outbox WHERE run_id=? AND kind='owner_notice' AND state='sent' AND "
                        "json_extract(proposal_json,'$.basis')='schedule'", (run,)).fetchone()[0]
    solo_reads = set().union(*(set(e["reads"]) for e in roles.values()))
    return {
        "variant": variant, "wall_s": round(seconds, 1),
        "end_states": {k: v["end_state"] for k, v in res["prospects"].items()},
        "goal": res["goal"], "violations": res["violations"], "outbox_states": res["outbox_states"],
        "approvals": res["approvals"], "duplicate_action_keys": res["duplicate_action_keys"],
        "agent_errors": res["agent_errors"], "inquiries": res["inquiries"],
        "role_runs": len(steps),
        "context_tokens_per_task": {"mean": round(statistics.mean(sizes), 1) if sizes else 0,
                                    "median": statistics.median(sizes) if sizes else 0,
                                    "max": max(sizes) if sizes else 0, "total": sum(sizes)},
        "read_scopes_granted_per_task": (len(solo_reads) if variant == "single" else
                                         round(statistics.mean(len(roles[s["agent"]]["reads"]) for s in steps
                                                               if s["agent"] in roles), 2) if steps else 0),
        "distinct_items_read": len(set().union(*granted)) if granted else 0,
        "daily_reports_sent": reports,
        "digest": res["digest"],
    }


def one(variant, out, days, seed):
    from m2.conftest import ScriptedClient
    d = out / variant
    d.mkdir(parents=True)
    roles = specialists()
    if variant == "single":
        import shutil
        shutil.copytree(ROOT / "registries", d / "reg-src")
        make_single(d / "reg-src")
        patch_single(roles)
        real = sales_cycle.ROOT
        # build() copies ROOT/registries; point it at the single copy for this process
        sales_cycle.ROOT = d / "root"
        (d / "root").mkdir()
        (d / "root" / "registries").symlink_to(d / "reg-src")
        for name in ("market",):
            (d / "root" / name).symlink_to(real / name)
    cyc = sales_cycle.build(d / "data", [ScriptedClient(['{"verdict": "pass", "reasons": []}'] * 100000)], seed)
    t = time.monotonic()
    cyc.run(days)
    return measure(cyc, variant, roles, time.monotonic() - t)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out")
    ap.add_argument("variant", choices=["multi", "single"])
    ap.add_argument("--days", type=int, default=None)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    r = one(a.variant, out, a.days, a.seed)
    r["patches"] = SINGLE_PATCHES
    (out / f"{a.variant}.json").write_text(json.dumps(r, indent=1, default=str))
    print(json.dumps(r, indent=1, default=str))
