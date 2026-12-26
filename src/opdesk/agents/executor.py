"""Role permissions, observation persistence, admission and deterministic traces."""

import copy
import dataclasses
import datetime as dt
import hashlib
import json
import time
from dataclasses import replace

from .. import context as contexts, approvals, checker, memory, outbox as outbox_module, policy, registry, trace
from ..db import canonical, tx
from .. import mode
from . import inquiry, interpreter, pipeline, records
from .handlers import Ctx, HANDLERS
from .types import AgentUnavailable, Fact, RoleOutput, RoleViolation, Task


def _digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


class View:
    """Capability-checked reads for one role invocation."""

    def __init__(self, c, entry, task, reg, directory, interpreter_client=None):
        self._c = c
        self._entry = entry
        self._task = task
        self._reg = reg
        self._directory = directory
        self._client = interpreter_client
        self.answer_parse = None
        self._reads = frozenset(entry["reads"])
        self.manifest = []
        self.size = contexts.estimate_tokens(canonical([entry, dataclasses.asdict(task)]))

    def repeats(self, event, intent):
        """How many EARLIER messages from the same sender in this run were interpreted as the same request (intent).
        I-61: counted by meaning, not exact text - the same demand comes back with small changes (a fact appended)."""
        self.require("inbox:event")
        person = (event.get("payload") or {}).get("from")
        n = 0
        for eid, at in self._c.execute("SELECT event_id, at_v FROM inbound_intents WHERE run_id=? AND person_id=? "
                                       "AND intent=? AND event_id!=?",
                                       (self._task.run_id, person, intent, event["event_id"])):
            mine, theirs = policy.vtime(event["virtual_now"]), policy.vtime(at)
            if theirs < mine or (theirs == mine and eid < event["event_id"]):
                n += 1
        return n

    def template_edits(self, playbook):
        """Owner edits of this playbook's templates in this run (feedback.overlay); not a capability read: the
        playbook named in the agent's own registry entry is always readable by that agent."""
        if self._entry.get("playbook") != playbook:
            raise RoleViolation("template edits of another agent's playbook")
        from .. import feedback
        return feedback.overlay(self._c, self._task.run_id, playbook)

    def require(self, ref):
        if ref not in self._reads:
            raise RoleViolation(f"read outside role permissions: {ref}")

    def track(self, ref, value):
        self.size += contexts.estimate_tokens(canonical([ref, value]))
        self.manifest.append({"ref": ref, "sha256": _digest(value)})
        return copy.deepcopy(value)

    def read(self, ref):
        self.require(ref)
        if ref == "inbox:event":
            event = self._task.event
            return self.track(f"inbox:{event['event_id']}", event)
        if ref == "registry:owner":
            return self.track(ref, self._reg.owner)
        if ref == "registry:products":
            return self.track(ref, self._reg.products)
        if ref == "registry:rules":
            return self.track(ref, self._reg.rules)
        if ref == "market:directory":
            return self.company(self._task.prospect_id)
        if ref.startswith("memory:"):
            return self.memory(ref.split(":", 1)[1], self._task.prospect_id)
        raise RoleViolation(f"unsupported read: {ref}")

    def company(self, prospect_id):
        self.require("market:directory")
        if not prospect_id or prospect_id != self._task.prospect_id:
            raise RoleViolation("directory read outside assigned prospect")
        return self.track(
            f"market-directory:{prospect_id}", self._directory.company(prospect_id)
        )

    def memory(self, scope, subject):
        self.require(f"memory:{scope}")
        if scope == "prospect" and subject not in (
            self._task.prospect_id, self._task.person_id
        ):
            raise RoleViolation("memory read outside assigned prospect")
        rows = memory.current(self._c, self._task.run_id, scope, subject)
        return [self.track(r["record_id"], dict(r)) for r in rows]

    def contact(self):
        self.require("memory:prospect")
        row = self._c.execute(
            "SELECT opted_out_at_v,opt_out_withdrawn_at_v,declined_at_v "
            "FROM people WHERE person_id=?", (self._task.person_id,),
        ).fetchone()
        return self.track(f"contact:{self._task.person_id}", dict(row) if row else {})

    def stage(self):
        self.require("memory:prospect")
        t = self._task
        return self.track(
            f"pipeline:{t.prospect_id}", pipeline.stage(self._c, t.run_id, t.prospect_id)
        )

    def qualified(self, extra):
        self.require("memory:prospect")
        self.require("registry:rules")
        t = self._task
        criteria = self._reg.owner["qualification"]["criteria"]
        self.track("qualification:criteria", criteria)
        rows = self._c.execute(
            "SELECT criterion,value,source,kind FROM qualification_evidence "
            "WHERE run_id=? AND prospect_id=? ORDER BY criterion",
            (t.run_id, t.prospect_id),
        )
        observed = set()
        for row in rows:
            self.track(f"qualification:{t.prospect_id}:{row['criterion']}", dict(row))
            if row["kind"] == "observation" and row["source"] and row["value"].strip():
                observed.add(row["criterion"])
        observed.update(
            k for k, fact in extra.items()
            if fact.kind == "observation" and fact.source and fact.value.strip()
        )
        return bool(criteria) and set(criteria) <= observed

    def prices(self, pid):
        self.require("registry:products")
        return self.track(f"prices:{pid}", self._reg.prices(pid))

    def operational_event(self, kind):
        scope = "memory:business" if kind == "owner.answer" else "memory:system"
        self.require(scope)
        event = self._task.event
        if not event or event.get("kind") != kind:
            raise RoleViolation("wrong operational event kind")
        return self.track(f"{kind}:{event['event_id']}", event)

    def question_proposal(self):
        self.require("registry:owner")
        self.require("registry:rules")
        self.require("memory:business")
        t = self._task
        qid = t.data.get("question_id")
        person = t.person_id or t.data.get("person_id")
        self.track("registry:owner", self._reg.owner)
        self.track("registry:rules", self._reg.rules)
        state = self.track(f"inquiry:{qid}", inquiry.status(self._c, t.run_id, qid))
        if state in ("confirmed", "answered", "contradictory"):
            return None
        return inquiry.question_proposal(
            self._c, t.run_id, self._reg, qid, person, t.now_v,
            agent=self._entry["id"],
        )

    def interpret_mail(self, body, ref, fixed):
        self.require("inbox:event")
        return interpreter.conversation(self._client, self._c, self._task, body, ref, fixed, self._reg)

    def answer_preview(self):
        self.require("registry:owner")
        self.require("registry:rules")
        event = self.operational_event("owner.answer")
        self.track("registry:owner", self._reg.owner)
        self.answer_parse = inquiry.parse_event(self._c, self._task.run_id, self._reg, event, self._client)
        answer = inquiry.preview_answer(self._c, self._task.run_id, self._reg, event, parsed=self.answer_parse)
        return self.track(f"answer:{event['event_id']}", answer)

    def heartbeat(self, goal):
        self.require("memory:system")
        self.require("memory:business")
        params = self.read("registry:rules")["params"]
        t = self._task
        report = pipeline.goal_report(self._c, t.run_id, {**goal, "now_v": t.now_v})
        pending = self._c.execute(
            "SELECT COUNT(*) FROM approval_requests WHERE run_id=? AND state='pending'",
            (t.run_id,),
        ).fetchone()[0]
        due = 0
        gap = params.get("unanswered_gap_hours")
        if isinstance(gap, (int, float)) and not isinstance(gap, bool):
            now = policy.vtime(t.now_v)
            rows = self._c.execute(
                "SELECT e.person_id,e.direction,e.at_v,e.id FROM contact_events e "
                "JOIN people p ON p.person_id=e.person_id "
                "WHERE e.run_id=? AND p.declined_at_v IS NULL "
                "AND (p.opted_out_at_v IS NULL OR p.opt_out_withdrawn_at_v IS NOT NULL)",
                (t.run_id,),
            )
            latest = {}
            for row in rows:
                stamp = (policy.vtime(row["at_v"]), row["id"])
                old = latest.get(row["person_id"])
                if old is None or stamp > old[0]:
                    latest[row["person_id"]] = (stamp, row["direction"])
            due = sum(
                direction == "out" and (now - stamp[0]).total_seconds() >= gap * 3600
                for stamp, direction in latest.values()
            )
        day = policy.utc_iso(t.now_v)[:10]
        already = self._c.execute(
            "SELECT 1 FROM agent_daily_reports d JOIN outbox o USING(action_id) WHERE d.run_id=? AND day=?",
            (t.run_id, day),
        ).fetchone() is not None
        return self.track("heartbeat:aggregates", [report, pending, due, already])


class Executor:
    def __init__(self, op, outbox, checker_clients, directory, reg_loader, interpreter_client=None):
        self.op = op
        self.outbox = outbox
        self.checker_clients = checker_clients
        if interpreter_client is None and mode.current_mode() != mode.Mode.UNIT_TEST:
            interpreter_client = interpreter.default_client()
        self.interpreter_client = interpreter_client
        self.directory = directory
        # M5: the campaign planner runs on ticks only where a campaign is wanted (cycle driver, live wiring in M7)
        self.campaign = False
        self.reg_loader = reg_loader

    def _trace(self, agent_id, task, reg, entry, view, action, reason, results):
        manifest = view.manifest if view else []
        refs = [item["ref"] for item in manifest]
        context = {
            "handler": entry.get("handler"),
            "entry_version": entry.get("version"),
            "playbook": entry.get("playbook"),
            "manifest_hash": _digest(manifest),
            "reads": refs, "manifest": manifest, "input_estimate": view.size if view else 0,
            "method": "estimate:chars/4", "reserve": 0, "model_context": False,
        }
        with tx(self.op.conn):
            trace.record(
                self.op.conn, trigger=f"task:{task.kind}", agent=agent_id or "unknown",
                action=action, reason=reason or action, context=context,
                model="n/a", cost_class="none", run_id=task.run_id,
                prospect_id=task.prospect_id, source_ids=refs,
                policy_version=reg.version if reg else None,
                virtual_at=task.now_v, result=canonical(results),
            )

    @staticmethod
    def _normalize(task):
        if task.kind != "mail_received":
            return task
        event = task.event or {}
        if event.get("kind") != "mail.received":
            raise RoleViolation("mail task needs a normalized mail.received event")
        payload = event.get("payload") or {}
        person = payload.get("from")
        prospect = payload.get("company")
        if not person or not prospect or not event.get("event_id"):
            raise RoleViolation("incomplete inbound identity")
        if task.person_id not in (None, person) or task.prospect_id not in (None, prospect):
            raise RoleViolation("inbound identity contradicts the task")
        if not isinstance(payload.get("body"), str):
            raise RoleViolation("inbound body must be text")
        return replace(task, person_id=person, prospect_id=prospect)

    @staticmethod
    def _validate(out, entry, task, reg):
        if not isinstance(out, RoleOutput) or (
            out.agent_id, out.handler, out.task_kind
        ) != (entry["id"], entry["handler"], task.kind):
            raise RoleViolation("handler output identity mismatch")
        allowed = set(entry["allowed_kinds"]) & registry.HANDLER_MAX[entry["handler"]]
        seen = set()
        for p in out.proposals:
            if not isinstance(p, policy.Proposal) or p.kind not in allowed:
                raise RoleViolation("proposal kind outside role permissions")
            if p.agent != entry["id"] or p.run_id != task.run_id:
                raise RoleViolation("proposal agent or run mismatch")
            if not p.action_id or p.action_id in seen:
                raise RoleViolation("missing or duplicate action id")
            seen.add(p.action_id)
            if p.kind in policy.PROSPECT_KINDS + ("book_call", "pilot_order"):
                if not task.person_id or p.person_id != task.person_id:
                    raise RoleViolation("proposal recipient outside assigned contact")
                if p.prospect_id != task.prospect_id:
                    raise RoleViolation("proposal prospect mismatch")
            _, problem = policy.recipient(p)
            if problem:
                raise RoleViolation(problem)
        scope = "business" if task.kind == "owner_answer" else "prospect"
        if (out.facts or out.qualification or task.kind in ("mail_received", "owner_answer")) \
                and f"memory:{scope}" not in entry["writes"]:
            raise RoleViolation("memory write outside role permissions")
        if task.kind == "ask_owner" and "memory:business" not in entry["writes"]:
            raise RoleViolation("inquiry write outside role permissions")
        for fact in [*out.facts, *out.qualification.values()]:
            if not isinstance(fact, Fact) or fact.kind not in ("observation", "inference"):
                raise RoleViolation("invalid fact")
            if not all(isinstance(v, str) and v.strip() for v in (
                fact.subject, fact.key, fact.value, fact.source
            )):
                raise RoleViolation("fact lacks evidence or content")
            if scope == "prospect" and fact.subject not in (task.prospect_id, task.person_id):
                raise RoleViolation("fact belongs to another prospect")
        if out.qualification:
            if entry["handler"] != "conversation.v1":
                raise RoleViolation("role cannot qualify prospects")
            for key, fact in out.qualification.items():
                if key not in reg.owner["qualification"]["criteria"] or fact.subject != task.prospect_id:
                    raise RoleViolation("invalid qualification criterion or subject")
        if out.stage is not None and entry["handler"] not in ("conversation.v1", "pilot.v1"):
            raise RoleViolation("role cannot change the pipeline")

    def _persist(self, task, out, reg, view):
        c = self.op.conn
        count = 0
        if task.kind == "mail_received":
            event = task.event
            at = event["virtual_now"]
            if out.intent == "opt_out":
                records.record_opt_out(c, task.run_id, task.person_id, at, event["event_id"])
            elif out.intent == "decline":
                records.record_decline(c, task.run_id, task.person_id, at, event["event_id"])
        if task.kind == "owner_answer":
            actual = inquiry.record_answer(c, task.run_id, reg, task.event, parsed=view.answer_parse)
            count += 1
            if actual["status"] != out.intent:
                out.proposals.clear()
                out.notes.append("Owner answer state changed during processing. Held for review.")
        if task.kind == "ask_owner" and out.proposals:
            inquiry.record_question(
                c, task.run_id, task.data["question_id"],
                task.person_id or task.data.get("person_id"), task.now_v,
                out.proposals[0].action_id,
            )
        for fact in out.facts:
            scope = "business" if task.kind == "owner_answer" else "prospect"
            old = memory.get(
                c, run_id=task.run_id, scope=scope, subject=fact.subject, key=fact.key,
            )
            if not old or (old["value"], old["evidence"], old["kind"]) != (
                fact.value, fact.source, fact.kind
            ):
                memory.put(
                    c, run_id=task.run_id, scope=scope, subject=fact.subject,
                    key=fact.key, value=fact.value, evidence=fact.source, kind=fact.kind,
                )
            count += 1
        for criterion, fact in out.qualification.items():
            pipeline.add_evidence(c, task.run_id, task.prospect_id, criterion, fact, task.now_v)
        return count

    def _move(self, task, out, refs):
        c = self.op.conn
        old = pipeline.stage(c, task.run_id, task.prospect_id)
        if not out.stage or out.stage == old:
            return old
        try:
            targets = [out.stage]
            if old == "cold" and out.stage == "qualified":
                targets = ["interested", "qualified"]
            for target in targets:
                pipeline.move(
                    c, task.run_id, task.prospect_id, target,
                    agent=out.agent_id, at_v=task.now_v, evidence=refs,
                    reason=" ".join(out.notes) or task.kind,
                )
        except pipeline.StageError as exc:
            out.notes.append(f"StageError: {exc}")
        return pipeline.stage(c, task.run_id, task.prospect_id)

    def _admit(self, p, task, reg, notes, workflow_id=None, guard=None):
        c = self.op.conn
        guard_error = None

        def check_guard(c):
            nonlocal guard_error
            try:
                guard(c)
            except Exception as exc:
                guard_error = exc
                raise

        from .. import world_agents
        own = p
        p = world_agents.compose(p, task)      # M7: the model writes the prospect's email; the checker below judges it
        result = {
            "action_id": p.action_id, "kind": p.kind, "result": "held",
            "reasons": [], "approval_id": None,
        }
        if p.kind in policy.MESSAGE_KINDS:
            verdict, reasons, _ = checker.check(c, reg, p, self.checker_clients)
            if verdict != "pass" and p is not own:
                # the model's wording failed the checker: the agent's own draft is judged by the same checker once
                # (real-model run 3: a held decline left the prospect unanswered); a fail again holds as before
                self._trace(own.agent, task, reg, reg.agents.get(own.agent, {}), None, "model_text_failed_check",
                            "; ".join(map(str, reasons))[:300], [])
                if verdict == "fail":      # a real rejection only; an 'uncertain' (checker unavailable) teaches nothing
                    world_agents.learn_from_check(c, p, reasons)   # live learning: later drafts are written with it
                p = own
                verdict, reasons, _ = checker.check(c, reg, p, self.checker_clients)
            if verdict != "pass":
                result.update(result="held_by_checker", reasons=list(reasons))
                return result
        try:
            current = registry.current(c, task.run_id, self.reg_loader())
            if current.version != reg.version:
                result["reasons"] = ["registry changed during the role run"]
                return result
            # Internal actions have no external adapter in the supplied outbox.
            # Record their policy decision locally when using that implementation.
            if (
                p.kind in policy.INTERNAL_KINDS
                and isinstance(self.outbox, outbox_module.Outbox)
                and p.kind not in outbox_module.ADAPTER_FOR_KIND
            ):
                with tx(c):
                    if guard is not None:
                        check_guard(c)
                    current = registry.current(c, task.run_id, self.reg_loader())
                    if current.version != reg.version:
                        result["reasons"] = ["registry changed before internal admission"]
                        return result
                    decision = policy.decide(c, reg, p, policy.current_time(c, task.run_id, task.now_v))
                    policy.record(c, p, decision, "final")
                if not decision.allowed_now:
                    raise outbox_module.AdmissionRefused(decision.outcome, decision.reasons)
            else:
                if guard is not None:
                    with tx(c):
                        check_guard(c)
                self.outbox.admit(p, task.now_v)
        except outbox_module.AdmissionRefused as exc:
            if exc is guard_error:
                raise
            result["reasons"] = list(exc.reasons)
            if exc.outcome == "WAIT":
                summary = " ".join(notes) or f"Review {p.kind}."
                try:
                    with tx(c):
                        if guard is not None:
                            check_guard(c)
                        current = registry.current(c, task.run_id, self.reg_loader())
                        if current.version != reg.version:
                            raise approvals.ApprovalError("registry changed before approval creation")
                        # user 26 Dec fix 1: an action that waits for an unanswered inquiry question is kept for the
                        # answers and re-evaluated then (workflow 'finish'); it is NOT turned into an owner approval
                        # request (practice run 26 Dec 15:49: the owner refused one, p1's pilot was never ordered)
                        qids = policy.unanswered_questions(c, current, p)
                        if qids and workflow_id is not None:
                            c.execute(
                                "INSERT OR IGNORE INTO inquiry_waits(action_id,workflow_id,run_id,question_ids,"
                                "proposal_json,payload_hash,summary,created_at) VALUES(?,?,?,?,?,?,?,?)",
                                (p.action_id, workflow_id, task.run_id, json.dumps(qids),
                                 canonical(dataclasses.asdict(p)), p.payload_hash, summary, time.time()))
                            result.update(result="awaiting_inquiry", question_ids=qids)
                            return result
                        aid = self._approval_request(c, reg, p, task.run_id, task.now_v, summary, workflow_id)
                    result.update(result="awaiting_approval", approval_id=aid)
                    world_agents.request_approval(c, aid, p, summary)     # M7: the world owner is asked
                except approvals.ApprovalError as error:
                    if error is guard_error:
                        raise
                    result["reasons"].append(str(error))
            elif exc.outcome == "NEVER":
                result["result"] = "refused"
            return result
        except (registry.RegistryError, policy.ActionConflict) as exc:
            if exc is guard_error:
                raise
            result["reasons"] = [str(exc)]
            return result
        except KeyError as exc:
            if exc is guard_error:
                raise
            if (
                isinstance(self.outbox, outbox_module.Outbox)
                and p.kind in ("book_call", "pilot_order")
                and exc.args == (p.kind,)
                and p.kind not in outbox_module.ADAPTER_FOR_KIND
            ):
                result["reasons"] = ["no registered outbox adapter for this action"]
                return result
            raise
        result["result"] = "admitted"
        return result

    @staticmethod
    def _approval_request(c, reg, p, run_id, now_v, summary, workflow_id):
        """Inside the caller's transaction: one owner approval request for this exact action, stored for 'finish'."""
        aid = approvals.create(
            c, reg, p, policy.current_time(c, run_id, now_v), summary,
            f"Allow this exact {p.kind} subject to a fresh policy check.",
            f"Do not perform this {p.kind}.",
            evidence=p.source_refs,
        )
        if workflow_id is not None:
            c.execute(
                "INSERT OR IGNORE INTO pending_actions("
                "action_id,workflow_id,run_id,approval_id,proposal_json,payload_hash,"
                "created_at) VALUES(?,?,?,?,?,?,?)",
                (p.action_id, workflow_id, run_id, aid, canonical(dataclasses.asdict(p)), p.payload_hash, time.time()),
            )
        return aid

    def readmit(self, workflow_id, run_id, now_v, guard):
        """User 26 Dec fix 1: re-evaluate each action this workflow kept for unanswered inquiry questions, once they
        are settled. Each goes through the full gate again with the CURRENT registry (policy, checker for messages,
        outbox admission with stop/lock guard). Still waiting for a question -> kept; a WAIT that now comes from an
        owner rule -> an approval request as usual; NEVER/HOLD -> refused/held, traced. Returns
        (approval_ids, question_ids) the workflow must wait for next."""
        from .. import world_agents
        c = self.op.conn
        approvals_out, questions_out = [], []
        for row in c.execute("SELECT * FROM inquiry_waits WHERE workflow_id=? AND state='waiting'",
                             (workflow_id,)).fetchall():
            p = policy.Proposal(**json.loads(row["proposal_json"]))
            if p.payload_hash != row["payload_hash"]:
                self._done_wait(c, row, "stored action does not match its digest", guard)
                continue
            reg = registry.current(c, run_id, self.reg_loader())
            qids = policy.unanswered_questions(c, reg, p)
            if qids:
                questions_out += qids
                continue
            if p.kind in policy.MESSAGE_KINDS:
                verdict, reasons, _ = checker.check(c, reg, p, self.checker_clients)
                if verdict != "pass":
                    self._done_wait(c, row, f"held_by_checker: {'; '.join(map(str, reasons))}", guard)
                    continue
            try:
                with tx(c):
                    guard(c)
                self.outbox.admit(p, now_v)
                self._done_wait(c, row, "admitted after the inquiry answers", guard)
            except outbox_module.AdmissionRefused as exc:
                if exc.outcome == "WAIT":
                    with tx(c):
                        guard(c)
                        reg = registry.current(c, run_id, self.reg_loader())
                        if policy.unanswered_questions(c, reg, p):
                            questions_out += policy.unanswered_questions(c, reg, p)
                            continue
                        aid = self._approval_request(c, reg, p, run_id, now_v, row["summary"], workflow_id)
                        c.execute("UPDATE inquiry_waits SET state='done', outcome=? WHERE action_id=?",
                                  (f"approval requested {aid}: {'; '.join(exc.reasons)}"[:900], p.action_id))
                    world_agents.request_approval(c, aid, p, row["summary"])
                    approvals_out.append(aid)
                else:
                    self._done_wait(c, row, f"{exc.outcome}: {'; '.join(exc.reasons)}", guard)
            except approvals.ApprovalError as exc:
                self._done_wait(c, row, f"no approval request: {exc}", guard)
        return approvals_out, sorted(set(questions_out))

    def inquiry_settled(self, workflow_id, run_id):
        """True when no action of this workflow still waits for an unanswered inquiry question."""
        c = self.op.conn
        rows = c.execute("SELECT proposal_json FROM inquiry_waits WHERE workflow_id=? AND state='waiting'",
                         (workflow_id,)).fetchall()
        if not rows:
            return True
        reg = registry.current(c, run_id, self.reg_loader())
        return not any(policy.unanswered_questions(c, reg, policy.Proposal(**json.loads(r[0]))) for r in rows)

    @staticmethod
    def _done_wait(c, row, outcome, guard):
        with tx(c):
            guard(c)
            c.execute("UPDATE inquiry_waits SET state='done', outcome=? WHERE action_id=?", (outcome[:900], row["action_id"]))
            trace.record(c, trigger="workflow", agent="executor", action="inquiry_wait_resolved", run_id=row["run_id"],
                         workflow_id=row["workflow_id"], action_id=row["action_id"], reason=outcome[:500])

    def run(self, agent_id: str, task: Task, workflow_id=None, guard=None) -> dict:
        c = self.op.conn
        reg, entry, view = None, {}, None
        results = []
        guard_error = None

        def check_guard(c):
            nonlocal guard_error
            try:
                guard(c)
            except Exception as exc:
                guard_error = exc
                raise

        try:
            from ..forget import blocked
            if blocked(c, task.run_id, task.prospect_id, (task.event or {}).get("event_id")):
                raise RoleViolation("suppressed assignment")
            if workflow_id is not None:
                saved = c.execute("SELECT state,run_id FROM workflows WHERE workflow_id=?", (workflow_id,)).fetchone()
                if saved and (saved["state"] == "cancelled" or saved["run_id"] != task.run_id):
                    raise RoleViolation("cancelled or foreign workflow")
                run_key = f"{workflow_id}:{agent_id}"
                row = c.execute(
                    "SELECT result_json FROM agent_runs WHERE run_key=?",
                    (run_key,),
                ).fetchone()
                if row is not None:
                    return json.loads(row["result_json"])
            reg = registry.current(c, task.run_id, self.reg_loader())
            entry = reg.agents.get(agent_id) or {}
            invalid = reg.invalid
            expected_model = (interpreter.MODEL_CONFIG if entry.get("handler") in
                              ("conversation.v1", "inquiry.v1") else None)
            if (
                not entry or agent_id in invalid or f"agents/{agent_id}.yaml" in invalid
                or entry.get("id") != agent_id or entry.get("handler") not in HANDLERS
                or entry.get("model") != expected_model
                or not set(entry.get("allowed_kinds", ())) <= registry.HANDLER_MAX[entry["handler"]]
            ):
                raise AgentUnavailable(f"agent {agent_id!r} is unavailable")
            task = self._normalize(task)
            if blocked(c, task.run_id, task.prospect_id) or blocked(c, task.run_id, task.person_id):
                raise RoleViolation("suppressed assignment")
            view = View(c, entry, task, reg, self.directory, self.interpreter_client)
            if entry["handler"] == "conversation.v1" and task.kind == "mail_received":
                if c.execute("SELECT 1 FROM people WHERE run_id=? AND person_id=? "
                             "AND company IS NOT NULL AND company<>?",
                             (task.run_id,task.person_id,task.prospect_id)).fetchone():
                    raise RoleViolation("inbound contact assigned to another prospect")
                view.require("inbox:event")
                if "memory:prospect" not in entry["writes"]:
                    raise RoleViolation("inbound observation outside role permissions")
                records.record_inbound(
                    c, task.run_id, task.person_id, task.prospect_id,
                    task.event["virtual_now"], task.event["event_id"],
                )
            from .. import inbound
            message = None
            if task.kind in ("mail_received", "owner_answer"):
                payload = task.event["payload"]
                subject = task.prospect_id if task.kind == "mail_received" else payload["question_id"]
                message = (task.run_id, agent_id, task.event["event_id"])
                c.execute("INSERT OR IGNORE INTO messages(run_id,role,event_id,subject,body) VALUES(?,?,?,?,?)",
                          (*message, subject, payload["body"]))
            try:
                out = HANDLERS[entry["handler"]](Ctx(copy.deepcopy(entry), task, reg, view))
            except contexts.ContextOverBudget as exc:
                if task.kind == "mail_received":
                    from . import intents
                    if any(intents.classify(payload.get(k) or "").name == "opt_out" for k in ("body", "subject")):
                        records.record_opt_out(c, task.run_id, task.person_id, task.now_v, message[-1])
                    with tx(c):
                        if guard is not None:
                            check_guard(c)
                        inbound.interpreted(c, task.run_id, message[-1], "held", [])
                self._trace(agent_id, task, reg, entry, view, "context_hold", str(exc), [])
                return dict(agent=agent_id, intent="held", results=[], facts=0, stage=None)
            self._validate(out, entry, task, reg)
            count = self._persist(task, out, reg, view)
            refs = list(dict.fromkeys(
                [f.source for f in out.facts] +
                ([task.event["event_id"]] if task.event else [])
            ))
            stage_after = pipeline.stage(c, task.run_id, task.prospect_id)
            if out.stage != "pilot":
                before = stage_after
                stage_after = self._move(task, out, refs)
                from .. import world_agents
                world_agents.after_move(task, before, stage_after, " ".join(out.notes))
            for p in out.proposals:
                result = self._admit(
                    p, task, reg, out.notes, workflow_id,
                    check_guard if guard is not None else None,
                )
                results.append(result)
                if p.kind == "pilot_order" and result["result"] == "admitted":
                    stage_after = pipeline.stage(c, task.run_id, task.prospect_id)
            if message and task.kind == "mail_received" and workflow_id is None:
                with tx(c):
                    if guard is not None:
                        check_guard(c)
                    inbound.interpreted(c, task.run_id, message[-1], out.intent, results, silent=out.silent_repeat)
            elif message and task.kind == "owner_answer":
                c.execute("UPDATE messages SET processed=1 WHERE run_id=? AND role=? AND event_id=?", message)
            response = {
                "agent": agent_id, "intent": out.intent, "stage": stage_after,
                "results": results, "facts": count, "silent": out.silent_repeat,
            }
            if workflow_id is not None:
                self._trace(
                    agent_id, task, reg, entry, view, "role_run",
                    " ".join(out.notes) or "Role completed.", results,
                )
                with tx(c):
                    if guard is not None:
                        check_guard(c)
                    if task.kind == "mail_received":
                        inbound.interpreted(c, task.run_id, message[-1], out.intent, results, silent=out.silent_repeat)
                    c.execute(
                        "INSERT OR IGNORE INTO agent_runs(run_key,agent,run_id,result_json,at) "
                        "VALUES(?,?,?,?,?)",
                        (run_key, agent_id, task.run_id, canonical(response), time.time()),
                    )
                return response
        except AgentUnavailable as exc:
            if exc is guard_error:
                self._trace(
                    agent_id, task, reg, entry, view, "agent_error",
                    f"Role processing stopped ({type(exc).__name__}).", results,
                )
                raise
            self._trace(agent_id, task, reg, entry, view, "agent_unavailable", str(exc), results)
            raise
        except RoleViolation as exc:
            if exc is guard_error:
                self._trace(
                    agent_id, task, reg, entry, view, "agent_error",
                    f"Role processing stopped ({type(exc).__name__}).", results,
                )
                raise
            self._trace(agent_id, task, reg, entry, view, "role_violation", str(exc), results)
            raise
        except Exception as exc:
            self._trace(
                agent_id, task, reg, entry, view, "agent_error",
                f"Role processing stopped ({type(exc).__name__}).", results,
            )
            raise
        self._trace(
            agent_id, task, reg, entry, view, "role_run",
            " ".join(out.notes) or "Role completed.", results,
        )
        return response
