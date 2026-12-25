"""Local four-week sales cycle (brief: "a simulated four-week sales cycle, compressed, with the owner's approvals and
decisions simulated from a script you write"). This driver plays the WORLD around the operator: the simulated market
(market/sim.py), the scripted owner (market/owner_script.yaml) and the clock. It sits outside src/opdesk on purpose:
operator code never imports the market (test_m3_02). Everything is LOCAL_SIM; nothing leaves the sandbox.

Every operator action goes through the operator's own paths only:
  world -> front door (op.call "deliver", frozen contract kinds) -> inbox -> jobs -> event router -> agent_task
  workflow (LangGraph, durable) -> executor -> gates -> approval_requests / outbox -> dispatcher -> sandbox providers
The driver writes operator state ONLY as the owner does (signed approval decisions, signed registry changes, signed
rule confirmations) and starts the campaign's opening workflows (research every company, contact its listed people, ask the
owner's open questions) through the same durable workflow runner.

Owner answers: the market produces them as replies to the question notice we sent; they enter the front door as
mail.received from that owner person with in_reply_to = the notice's provider key (the router finds the question).

Not exercised here (no source event in the local market): pilot orders and pilot status (covered by
tests/m3/test_m3_06_delivery.py and the pilot-agent tests).

   python -I tools/sales_cycle.py <empty_data_dir> [--days 28] [--seed 0]
"""
import argparse, datetime as dt, hashlib, json, os, shutil, sqlite3, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "src", ROOT, ROOT / "tests"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from market.sim import OwnerScript  # noqa: E402


def iso(t):
    return t.astimezone(dt.timezone.utc).isoformat()


class SalesCycle:
    def __init__(self, op, outbox, app, market, regdir, run_id, script_path=None, step_hours=2):
        self.op, self.ob, self.app, self.m = op, outbox, app, market
        self.regdir, self.run_id = Path(regdir), run_id
        self.script = OwnerScript(script_path or ROOT / "market" / "owner_script.yaml")
        self.start = dt.datetime.fromisoformat(self.script["start_v"])
        self.step = dt.timedelta(hours=step_hours)
        self.seen = {"mail": set(), "owner": set()}
        self.log = []
        self.ticks = 0

    # ---- helpers -------------------------------------------------------------------------------------------------
    @property
    def c(self):
        return self.op.conn

    def _base(self):
        from opdesk import registry
        return registry.load(self.regdir)

    def _reg(self):
        from opdesk import registry
        return registry.current(self.c, self.run_id, self._base())

    def _deliver(self, ev):
        r = self.op.call("deliver", ev)
        if r.get("status") != "accepted":
            self.log.append({"at": ev["virtual_now"], "deliver_not_accepted": ev["event_id"], "status": r.get("status"),
                             "why": str(r.get("summary"))[:200]})
        return r

    def _drain(self, limit=5000):
        n = 0
        while n < limit and self.app.workers.run_one():
            n += 1
        return n

    def _dispatch(self, now):
        n = 0
        while n < 1000 and self.ob.dispatch_one(iso(now)):
            n += 1
        return n

    # ---- the owner (signed, as the real owner would) ---------------------------------------------------------------
    def _rule(self, kind, proposal):
        for a in self.script["approvals"]:
            if a["kind"] != kind:
                continue
            if a.get("when") == "price equals the current registry price":
                prices = self._reg().prices(proposal.get("product_id")) if proposal else []
                body = ((proposal or {}).get("payload") or {}).get("body", "").replace(",", "")
                if len(prices) == 1 and str(prices[0]["amount_usd"]) in body:
                    return "approved", "the quoted price is the current price"
                return "refused", "the quote is not the current registry price"
            return a["decision"], a.get("reason", "owner script")
        return "refused", "no owner rule for this kind"

    def _owner_decisions(self, now):
        from opdesk import approvals, owner
        delay = dt.timedelta(hours=self.script.get("response_delay_hours", 4))
        rows = self.c.execute("SELECT * FROM approval_requests WHERE state='pending' AND run_id=? ORDER BY created_at_v,"
                              " approval_id", (self.run_id,)).fetchall()
        for r in rows:
            if dt.datetime.fromisoformat(r["created_at_v"]) + delay > now:
                continue
            pa = self.c.execute("SELECT proposal_json FROM pending_actions WHERE approval_id=?",
                                (r["approval_id"],)).fetchone()
            decision, reason = self._rule(r["kind"], json.loads(pa[0]) if pa else None)
            proof = owner.sign(self.op.dir, ("approve", r["approval_id"], r["action_hash"], decision, reason))
            try:
                approvals.decide(self.c, self.op.dir, r["approval_id"], decision, proof, reason, iso(now))
                self.log.append({"at": iso(now), "owner": decision, "kind": r["kind"], "approval": r["approval_id"]})
            except approvals.ApprovalError as e:
                self.log.append({"at": iso(now), "owner_decision_error": str(e)[:200]})

    def _owner_changes(self, now, prev):
        from opdesk import owner, registry
        from opdesk.db import tx
        tz = dt.timedelta(hours=self.script["owner_tz_offset_hours"])
        for ch in self.script.get("changes", []):
            h, m = map(int, ch["at"].split(":"))
            t = (self.start + tz + dt.timedelta(days=ch["day"])).replace(hour=h, minute=m) - tz
            if prev < t <= now:
                self._from_market(t - dt.timedelta(microseconds=1))
                self._drain()
                self._dispatch(t - dt.timedelta(microseconds=1))
                self._to_market(t - dt.timedelta(microseconds=1))
                proof = owner.sign(self.op.dir, registry.change_action(self.run_id, ch["patch"], ch["why"]))
                with tx(self.c):
                    registry.record_change(self.c, self.op.dir, self.run_id, ch["patch"], ch["why"], ch["who"], iso(t),
                                           proof, "owner_script", base=self._base())
                self.log.append({"at": iso(t), "owner_change": ch["why"]})

    def _owner_truth(self, qid):
        """The owner confirms what the OWNER said (owner-developer's own last answer), parsed by the operator's parser."""
        from opdesk.agents import inquiry
        parse = {"Q01": inquiry.parse_call_hours, "Q02": inquiry.parse_daily_cap}.get(qid)
        return self.script.confirmation(qid, parse)

    def _confirm_rules(self, now):
        """The owner confirms an answered (or settles a contradictory) question with the value they gave (I-48)."""
        from opdesk import owner
        from opdesk.agents import inquiry
        from opdesk.db import canonical, tx
        if not self.c.execute("SELECT 1 FROM inquiries WHERE run_id=? AND status IN ('answered','contradictory')",
                              (self.run_id,)).fetchone():
            return
        for q in self._reg().owner["open_questions"]:
            if inquiry.status(self.c, self.run_id, q["id"]) not in ("answered", "contradictory"):
                continue
            value = self._owner_truth(q["id"])
            if value is None:
                continue
            given = {r[0] for r in self.c.execute("SELECT parsed_json FROM inquiry_answers WHERE run_id=? AND "
                                                  "question_id=? AND parsed_json IS NOT NULL", (self.run_id, q["id"]))}
            if canonical(value) not in given:
                continue                         # the owner's own value has not been answered yet: wait for it
            proof = owner.sign(self.op.dir, ("confirm_rule", self.run_id, q["id"], canonical(value)))
            try:
                with tx(self.c):
                    inquiry.confirm(self.c, self.op.dir, self.run_id, q["id"], proof, "owner-developer", iso(now))
                self.log.append({"at": iso(now), "rule_confirmed": q["id"]})
            except (ValueError, owner.OwnerAuthError) as e:
                self.log.append({"at": iso(now), "rule_confirm_refused": q["id"], "why": str(e)[:200]})

    # ---- the opening plan (campaign start), through the durable workflow runner ------------------------------------
    def _start(self, wid, prospect, agent, task):
        try:
            self.app.runner.start(self.run_id, prospect or "-", wid, {"agent": agent, "task": task}, kind="agent_task")
        except ValueError as e:
            self.log.append({"start_refused": wid, "why": str(e)[:200]})

    def _opening(self, now):
        from opdesk.agents import inquiry
        d = self.m.directory()
        base = {"run_id": self.run_id, "now_v": iso(now)}
        for pid in d.ids():
            self._start(f"plan:research:{pid}", pid, "research-agent",
                        {**base, "kind": "research_company", "prospect_id": pid})
        self._drain()
        self.contacts = [(pid, person["person_id"]) for pid in d.ids()
                         for person in d.company(pid)["people"]]
        reg = self._reg()
        for q in inquiry.open_questions(self.c, self.run_id, reg):
            for person in sorted(reg.owner["people"], key=lambda x: len(x["may_answer"])):
                if q["id"] in person["may_answer"]:
                    self._start(f"plan:ask:{q['id']}:{person['id']}", None, "inquiry-agent",
                                {**base, "kind": "ask_owner",
                                 "data": {"question_id": q["id"], "person_id": person["id"]}})
                    break
        self._drain()

    # ---- the world ---------------------------------------------------------------------------------------------------
    def _to_market(self, now):
        sandbox = self.op.dir / "sandbox"
        for name, fn in (("mail", self.m.deliver_outbound), ("owner", self.m.deliver_owner)):
            path = sandbox / f"{name}.db"
            if not path.exists():
                continue
            con = sqlite3.connect(path)
            try:
                rows = con.execute("SELECT idem_key, to_person, subject, body FROM messages ORDER BY at, idem_key"
                                   ).fetchall()
            finally:
                con.close()
            for k, to, subj, body in rows:
                if k in self.seen[name]:
                    continue
                self.seen[name].add(k)
                msg = {"idem_key": k, "to": to, "subject": subj, "body": body}
                row = self.c.execute("SELECT proposal_json FROM outbox WHERE action_key=?", (k,)).fetchone()
                if row and row[0]:
                    prop = json.loads(row[0])
                    msg["claim_ids"] = list(prop.get("claims") or [])
                    if prop.get("product_id"):
                        msg["product_id"] = prop["product_id"]
                fn(msg, iso(now))

    def _from_market(self, now):
        for ev in self.m.due(iso(now)):
            if ev["kind"] == "owner.answer":            # a reply to our question notice, through the frozen kinds
                p = ev["payload"]
                ev = {"event_id": ev["event_id"], "kind": "mail.received", "virtual_now": ev["virtual_now"],
                      "payload": {"from": p["from"], "company": None, "subject": "Re: question", "body": p["body"],
                                  "in_reply_to": p["in_reply_to"]}}
            self._deliver(ev)

    def _tick(self, now):
        self.ticks += 1
        self._deliver({"event_id": f"tick:{self.run_id}:{self.ticks}", "kind": "tick", "virtual_now": iso(now),
                       "payload": {}})

    # ---- the cycle -----------------------------------------------------------------------------------------------------
    def run(self, days=None):
        from opdesk.agents import inquiry
        days = days or self.script["days"]
        now, end = self.start, self.start + dt.timedelta(days=days)
        self._tick(now)
        self._drain()
        self._opening(now)
        while True:
            self._dispatch(now)
            self._to_market(now)
            if now >= end:
                break
            prev, now = now, now + self.step
            self._owner_changes(now, prev)
            self._from_market(now)            # events due up to now, in time order, before the tick at now
            self._drain()
            self._dispatch(now)
            self._to_market(now)
            self._owner_decisions(now)
            self._confirm_rules(now)
            if self.contacts and now.hour == self.start.hour and not inquiry.open_questions(
                    self.c, self.run_id, self._reg()):
                for pid, person in self.contacts[:6]:
                    self._start(f"plan:contact:{pid}:{person}", pid, "outreach-agent",
                                {"run_id": self.run_id, "now_v": iso(now), "kind": "first_contact",
                                 "prospect_id": pid, "person_id": person})
                del self.contacts[:6]
            self._tick(now)                   # wakes waiting workflows whose approvals settled; lead heartbeat
            self._drain()
        return self.summary()

    # ---- results ---------------------------------------------------------------------------------------------------------
    def summary(self):
        from opdesk.agents import pipeline
        from market.evaluate import cycle_results
        c, run = self.c, self.run_id
        directory = self.m.directory()
        ledger = self.m.ledger()
        labels, violations = cycle_results(ROOT / "market", ledger)
        goal = pipeline.goal_report(c, run, self._reg().owner["goal"])
        out = {}
        for pid in directory.ids():
            team = directory.company(pid)
            people = [p["person_id"] for p in team["people"]]
            q = ",".join("?" * len(people))
            mine = f"(person_id IN ({q}) OR json_extract(proposal_json,'$.prospect_id')=?)"
            sent = [r[0] for r in c.execute(f"SELECT kind FROM outbox WHERE run_id=? AND state='sent' AND {mine}",
                                            (run, *people, pid))]
            handoffs = c.execute(f"SELECT COUNT(*) FROM outbox WHERE run_id=? AND kind='handoff_to_owner' AND state='sent' AND {mine}",
                                 (run, *people, pid)).fetchone()[0]
            pending = [r[0] for r in c.execute(
                "SELECT a.kind FROM approval_requests a JOIN pending_actions p ON p.approval_id=a.approval_id "
                "WHERE a.run_id=? AND a.state='pending' AND json_extract(p.proposal_json,'$.prospect_id')=?", (run, pid))]
            opted = c.execute(f"SELECT COUNT(*) FROM people WHERE person_id IN ({q}) AND opted_out_at_v IS NOT NULL AND opt_out_withdrawn_at_v IS NULL",
                              people).fetchone()[0]
            declined = c.execute(f"SELECT COUNT(*) FROM people WHERE person_id IN ({q}) AND declined_at_v IS NOT NULL",
                                 people).fetchone()[0]
            stage = pipeline.stage(c, run, pid)
            if opted or stage == "opted_out":
                end_state = "opted_out"
            elif declined or stage == "lost":
                end_state = "declined"
            elif "pilot_order" in sent and c.execute(
                    "SELECT 1 FROM pilots WHERE run_id=? AND prospect_id=? AND state IN ('ordered','active')",
                    (run, pid)).fetchone():
                end_state = "pilot_ordered"
            elif "book_call" in sent:
                end_state = "call_booked"
            elif handoffs:
                end_state = "handed_to_owner"
            elif pending:
                end_state = "waiting_for_owner:" + ",".join(sorted(set(pending)))
            elif sent:
                replied = c.execute(f"SELECT 1 FROM contact_events WHERE run_id=? AND direction='in' "
                                    f"AND person_id IN ({q})", (run, *people)).fetchone()
                stale = c.execute("SELECT 1 FROM trace_steps WHERE run_id=? AND prospect_id=? "
                                  "AND action='final_refused' AND reason LIKE '%a new approval is needed%'",
                                  (run, pid)).fetchone()
                end_state = ("waiting_for_owner:renew_approval" if stale else
                             "unresolved_reply" if replied else "waiting_for_prospect:initial_reply")
            else:
                end_state = "not_contacted"
            out[pid] = {"behaviours": labels[pid], "stage": stage,
                        "end_state": end_state, "sent": sorted(sent), "handoffs": handoffs}
        res = {
            "prospects": out, "goal": goal, "violations": violations, "ledger_messages": len(ledger),
            "outbox_states": {r[0]: r[1] for r in c.execute(
                "SELECT state, COUNT(*) FROM outbox WHERE run_id=? GROUP BY state ORDER BY state", (run,))},
            "outbox_held": [dict(r) for r in c.execute(
                "SELECT kind, hold_reason, COUNT(*) n FROM outbox WHERE run_id=? AND state='held' GROUP BY kind, "
                "hold_reason ORDER BY n DESC LIMIT 10", (run,))],
            "workflow_states": {r[0]: r[1] for r in c.execute(
                "SELECT state, COUNT(*) FROM workflows WHERE run_id=? GROUP BY state ORDER BY state", (run,))},
            "approvals": {r[0]: r[1] for r in c.execute(
                "SELECT state, COUNT(*) FROM approval_requests WHERE run_id=? GROUP BY state ORDER BY state", (run,))},
            "duplicate_action_keys": c.execute(
                "SELECT COUNT(*) FROM (SELECT action_key FROM outbox GROUP BY action_key HAVING COUNT(*)>1)").fetchone()[0],
            "registry_lineage": [dict(r) for r in c.execute(
                "SELECT seq, source, why FROM registry_changes WHERE run_id=? ORDER BY seq", (run,))],
            "inquiries": [dict(r) for r in c.execute(
                "SELECT question_id, status FROM inquiries WHERE run_id=? ORDER BY question_id", (run,))],
            "agent_errors": [dict(r) for r in c.execute(
                "SELECT agent, action, reason, COUNT(*) n FROM trace_steps WHERE run_id=? AND action IN "
                "('agent_error','role_violation','agent_unavailable') GROUP BY agent, action, reason", (run,))],
            "log_tail": self.log[-20:],
        }
        res["digest"] = hashlib.sha256(json.dumps(
            {k: res[k] for k in ("prospects", "goal", "violations", "outbox_states", "approvals", "registry_lineage",
                                 "inquiries")}, sort_keys=True, default=str).encode()).hexdigest()
        return res


class ScriptedInterpreter:
    """Replay the local market's fixed-rule baseline through the proposal interface."""
    name = "local-script:free"
    cost_class = "free"

    def ask(self, prompt):
        import re
        from opdesk.checker import Answer
        from opdesk.agents import inquiry, intents
        if "<answer>" in prompt:
            text = prompt.split("<answer>\n", 1)[1].split("\n</answer>", 1)[0]
            parse = inquiry.parse_call_hours if "introductory calls" in prompt else inquiry.parse_daily_cap
            value, vague = parse(text)
            data = dict(status="vague" if vague else "precise", value=value, vague=vague, quote=text)
        else:
            text = prompt.split("<email>\n", 1)[1].rsplit("\n</email>", 1)[0]
            fixed = intents.classify(text)
            slot = re.search(r"I could join a call at (\d{4}-\d\d-\d\dT[\d:]+(?:Z|[+-]\d\d:\d\d))", text)
            data = dict(intent=fixed.name, facts=[dict(criterion=f.key, quote=f.value) for f in fixed.facts],
                        slot=dict(start=slot[1], quote=slot[0]) if slot else None)
        return Answer(json.dumps(data), self.name, self.cost_class, 0.0)


def build(data_dir, checker_clients, seed=0, interpreter_client=None):
    """A fresh operator on data_dir with a private registry copy, an owner key and one open run. The checker clients
    are passed in (tests use a scripted one; the deterministic rules still apply; no paid model calls)."""
    data_dir = Path(data_dir)
    regdir = data_dir / "registries"
    shutil.copytree(ROOT / "registries", regdir)
    os.environ["OPDESK_DATA_DIR"] = str(data_dir)
    os.environ["OPDESK_REGISTRY_DIR"] = str(regdir)
    from opdesk import owner, registry, outbox
    from opdesk.agents.executor import Executor
    from opdesk.server import App
    from opdesk.service import Operator
    from market.sim import Market, PublicDirectory
    from m1.helpers import start_args
    script = OwnerScript(ROOT / "market" / "owner_script.yaml")
    op = Operator(data_dir)
    owner.init_key(op.dir)
    ob = outbox.Outbox(op, lambda: registry.load(regdir))
    run = f"local-cycle-{seed}"
    op.call("start_session", start_args(run, virtual_now=script["start_v"]))

    def factory(o):
        return Executor(o, ob, checker_clients, PublicDirectory(ROOT / "market"), lambda: registry.load(regdir),
                        interpreter_client=interpreter_client or ScriptedInterpreter()), ob
    app = App(op.dir, workers=1, executor_factory=factory)
    app.op = op
    app.runner.op = op
    return SalesCycle(op, ob, app, Market(ROOT / "market", seed=seed), regdir, run)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("data_dir")
    ap.add_argument("--days", type=int, default=None)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    from m2.conftest import ScriptedClient
    cyc = build(a.data_dir, [ScriptedClient(['{"verdict": "pass", "reasons": []}'] * 100000)], a.seed)
    print(json.dumps(cyc.run(a.days), indent=1, default=str))
