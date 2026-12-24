"""Persistent workflows on LangGraph (D02, D03; plan M1 step 3).

- Graph state holds references only (ids and hashes); text lives in our own tables (forget design F-a).
- Every invoke goes through WorkflowRunner._invoke, which always passes durability="sync": a node's result is on
  disk before the next node starts, for first starts, crash resumes (None) and approval resumes (Command(resume=)).
- The workflow registry row (with the saved input) is written in the same transaction as the job that runs it, so a
  crash before the first checkpoint is recovered from the saved input (M1-03).
- Recovery classifies each thread from its checkpoint: never started -> start from saved input; runnable -> resume
  with None; waiting -> resume ONLY after an authenticated owner decision is on record; completed -> skip.
- One worker per thread at a time (lock with lease); different threads run in parallel (M1-06).

The M1 graph is a skeleton (research -> draft -> policy -> notify -> wait -> execute) whose effects are LOCAL test
records. M2 replaces policy/notify/execute with the gateway, checker, approval service and outbox; the runner stays.
"""
import hashlib, json, sqlite3, threading, time
from typing import Optional, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from . import faults, jobs, owner, trace
from .db import canonical, tx

LOCK_S = 120.0


class LockBusy(RuntimeError):
    pass


class WfState(TypedDict, total=False):
    workflow_id: str
    run_id: str
    prospect_id: str
    draft_id: Optional[str]
    approval_id: Optional[str]
    action_id: Optional[str]
    outcome: Optional[str]


def thread_id_for(prospect_id, workflow_id):
    return f"prospect:{prospect_id}:workflow:{workflow_id}"


class WorkflowRunner:
    def __init__(self, op):
        self.op = op
        self.ck_conn = sqlite3.connect(op.dir / "checkpoints.db", check_same_thread=False)
        self.saver = SqliteSaver(self.ck_conn)
        self.saver.setup()
        self.graph = self._build().compile(checkpointer=self.saver)

    # ---- the skeleton graph -------------------------------------------------------------------------------------------
    def _ran(self, state, node):
        faults.point(f"before:{node}")
        c = self.op.conn
        with tx(c):
            c.execute("INSERT INTO node_runs(thread_id, node, pid, at) VALUES (?,?,?,?)",
                      (thread_id_for(state["prospect_id"], state["workflow_id"]), node, __import__("os").getpid(), time.time()))
            trace.record(c, trigger="workflow", agent="skeleton", action=f"node:{node}", run_id=state["run_id"],
                         workflow_id=state["workflow_id"], reason="M1 skeleton node (no model call)")

    def _build(self):
        g = StateGraph(WfState)

        def research(s):
            self._ran(s, "research")
            return {}

        def draft(s):
            self._ran(s, "draft")
            did = f"{s['workflow_id']}:draft:1"
            body = f"[LOCAL TEST DRAFT] workflow {s['workflow_id']}"
            with tx(self.op.conn):
                self.op.conn.execute("INSERT OR IGNORE INTO drafts(draft_id, thread_id, body, body_hash, at) VALUES"
                                     " (?,?,?,?,?)", (did, thread_id_for(s["prospect_id"], s["workflow_id"]), body,
                                                      hashlib.sha256(body.encode()).hexdigest(), time.time()))
            return {"draft_id": did}

        def policy(s):
            self._ran(s, "policy")
            return {}

        def notify(s):
            self._ran(s, "notify")
            aid = f"{s['workflow_id']}:approval:1"
            c = self.op.conn
            with tx(c):
                h = c.execute("SELECT body_hash FROM drafts WHERE draft_id=?", (s["draft_id"],)).fetchone()[0]
                c.execute("INSERT OR IGNORE INTO approvals(approval_id, thread_id, action_hash, state, created_at)"
                          " VALUES (?,?,?,'pending',?)", (aid, thread_id_for(s["prospect_id"], s["workflow_id"]),
                                                         action_hash(s["draft_id"], h), time.time()))
                c.execute("INSERT OR IGNORE INTO notices(notice_key, approval_id, thread_id, at) VALUES (?,?,?,?)",
                          (f"{aid}:notice", aid, thread_id_for(s["prospect_id"], s["workflow_id"]), time.time()))
            return {"approval_id": aid}

        def wait(s):
            self._ran(s, "wait")
            interrupt({"approval_id": s["approval_id"]})       # ids only; the resume value grants nothing
            row = self.op.conn.execute("SELECT state FROM approvals WHERE approval_id=?", (s["approval_id"],)).fetchone()
            return {"outcome": row["state"]}

        def execute(s):
            self._ran(s, "execute")
            c = self.op.conn
            if not self.op.session_open(s["run_id"]):
                return {"outcome": "stopped_before_effect"}
            d = c.execute("SELECT body_hash FROM drafts WHERE draft_id=?", (s["draft_id"],)).fetchone()
            a = c.execute("SELECT action_hash, state FROM approvals WHERE approval_id=?", (s["approval_id"],)).fetchone()
            if a["state"] != "approved" or a["action_hash"] != action_hash(s["draft_id"], d["body_hash"]):
                return {"outcome": "not_authorised"}
            key = f"{s['workflow_id']}:action:1"
            with tx(c):
                c.execute("INSERT OR IGNORE INTO effects(action_key, thread_id, kind, payload_hash, pid, at) VALUES"
                          " (?,?,?,?,?,?)", (key, thread_id_for(s["prospect_id"], s["workflow_id"]), "local_test_effect",
                                             d["body_hash"], __import__("os").getpid(), time.time()))
            return {"action_id": key, "outcome": "executed"}

        for name, fn in (("research", research), ("draft", draft), ("policy", policy), ("notify", notify),
                         ("wait", wait), ("execute", execute)):
            g.add_node(name, fn)
        g.add_edge(START, "research")
        g.add_edge("research", "draft")
        g.add_edge("draft", "policy")
        g.add_edge("policy", "notify")
        g.add_edge("notify", "wait")
        g.add_conditional_edges("wait", lambda s: "wait" if s.get("outcome") == "pending" else
                                ("execute" if s.get("outcome") == "approved" else END), ["wait", "execute", END])
        g.add_edge("execute", END)
        return g

    # ---- registry and jobs ----------------------------------------------------------------------------------------------
    def start(self, run_id, prospect_id, workflow_id, saved_input, kind="skeleton"):
        tid = thread_id_for(prospect_id, workflow_id)
        c = self.op.conn
        with tx(c):
            now = time.time()
            c.execute("INSERT OR IGNORE INTO workflows(workflow_id, run_id, prospect_id, thread_id, kind, saved_input_json,"
                      " state, created_at, updated_at) VALUES (?,?,?,?,?,?,'new',?,?)",
                      (workflow_id, run_id, prospect_id, tid, kind, canonical(saved_input), now, now))
            jobs.enqueue(c, f"wf:{workflow_id}:start", "workflow", workflow_id, run_id)
        faults.point("workflow:after_registry_commit")
        return tid

    def _config(self, tid):
        return {"configurable": {"thread_id": tid}}

    def _invoke(self, tid, value):
        return self.graph.invoke(value, self._config(tid), durability="sync")      # the ONLY invoke path

    def classify(self, tid):
        snap = self.graph.get_state(self._config(tid))
        if snap.created_at is None and not snap.values:
            return "never_started"
        if snap.interrupts:
            return "waiting"
        if snap.next:
            return "runnable"
        return "completed"

    @staticmethod
    def _me():
        # Lock owner = process AND worker thread. (Bug found by M1-03/M1-04, 25 Dec: a per-process owner let two
        # worker threads of the same process both hold the lock and run one thread twice.)
        return f"{jobs.owner_id()}:t{threading.get_ident()}"

    def _lock(self, wid):
        now = time.time()
        c = self.op.conn
        with tx(c):
            row = c.execute("SELECT lock_owner, lock_until FROM workflows WHERE workflow_id=?", (wid,)).fetchone()
            if row is None:
                raise KeyError(wid)
            free = (row["lock_owner"] is None or row["lock_until"] < now or row["lock_owner"] == self._me()
                    or not jobs._pid_alive(row["lock_owner"]))
            if not free:
                raise LockBusy(wid)
            c.execute("UPDATE workflows SET lock_owner=?, lock_until=? WHERE workflow_id=?", (self._me(), now + LOCK_S, wid))

    def _unlock(self, wid):
        with tx(self.op.conn):
            self.op.conn.execute("UPDATE workflows SET lock_owner=NULL, lock_until=NULL WHERE workflow_id=? AND lock_owner=?",
                                 (wid, self._me()))

    def _set_state(self, wid, state):
        with tx(self.op.conn):
            self.op.conn.execute("UPDATE workflows SET state=?, updated_at=? WHERE workflow_id=? AND state<>'cancelled'",
                                 (state, time.time(), wid))

    def advance(self, wid):
        """Move one workflow as far as it can go. Safe to call any number of times (idempotent by classification)."""
        self._lock(wid)
        me, done = self._me(), threading.Event()

        def renew():        # long steps (model calls, later milestones) keep the lock; a dead process loses it
            c = self.op.dbs.get()
            while not done.wait(LOCK_S / 3):
                with tx(c):
                    c.execute("UPDATE workflows SET lock_until=? WHERE workflow_id=? AND lock_owner=?",
                              (time.time() + LOCK_S, wid, me))
        threading.Thread(target=renew, daemon=True).start()
        try:
            row = self.op.conn.execute("SELECT * FROM workflows WHERE workflow_id=?", (wid,)).fetchone()
            tid = row["thread_id"]
            if row["state"] in ("cancelled", "completed"):
                return row["state"]
            if not self.op.session_open(row["run_id"]):
                self._set_state(wid, "cancelled")
                return "cancelled"
            kind = self.classify(tid)
            if kind == "never_started":
                self._set_state(wid, "running")
                faults.point("workflow:before_first_invoke")
                saved = json.loads(row["saved_input_json"])
                self._invoke(tid, {"workflow_id": wid, "run_id": row["run_id"], "prospect_id": row["prospect_id"],
                                   **{k: v for k, v in saved.items() if k in ("draft_id", "approval_id")}})
            elif kind == "runnable":
                self._set_state(wid, "running")
                self._invoke(tid, None)
            elif kind == "waiting":
                aid = self.graph.get_state(self._config(tid)).interrupts[0].value["approval_id"]
                st = self.op.conn.execute("SELECT state FROM approvals WHERE approval_id=?", (aid,)).fetchone()["state"]
                if st == "pending":
                    self._set_state(wid, "waiting")
                    return "waiting"
                self._invoke(tid, Command(resume={"approval_id": aid}))
            after = self.classify(tid)
            final = {"waiting": "waiting", "completed": "completed"}.get(after, "running")
            self._set_state(wid, final)
            return final
        finally:
            done.set()
            self._unlock(wid)

    def handle_job(self, job):
        try:
            self.advance(job["ref"])
        except LockBusy:
            return "requeue"
        return "done"

    # ---- owner decision (authenticated; agents never hold the key) ------------------------------------------------------
    def decide(self, approval_id, decision, proof):
        if decision not in ("approved", "refused"):
            raise ValueError("decision must be approved or refused")
        c = self.op.conn
        row = c.execute("SELECT a.*, w.workflow_id, w.run_id FROM approvals a JOIN workflows w ON a.thread_id=w.thread_id"
                        " WHERE approval_id=?", (approval_id,)).fetchone()
        if row is None:
            raise KeyError(approval_id)
        nonce = owner.verify(self.op.dir, ("approval", approval_id, decision, row["action_hash"]), proof)
        with tx(c):
            n = c.execute("UPDATE approvals SET state=?, decided_by='owner', decided_at=?, decision_nonce=? WHERE"
                          " approval_id=? AND state='pending'", (decision, time.time(), nonce, approval_id)).rowcount
            if n:
                jobs.enqueue(c, f"wf:{row['workflow_id']}:decided:{nonce}", "workflow", row["workflow_id"], row["run_id"])
                trace.record(c, trigger="owner:decision", agent="owner", action=f"approval_{decision}",
                             reason="authenticated owner decision", run_id=row["run_id"],
                             workflow_id=row["workflow_id"], source_ids=[approval_id])
        return n == 1

    def recover(self):
        """Startup: requeue jobs of dead workers; make sure every unfinished workflow has a job to move it on."""
        c = self.op.conn
        jobs.reclaim_dead(c)
        n = 0
        with tx(c):
            for r in c.execute("SELECT workflow_id, run_id, state FROM workflows WHERE state IN ('new','running','waiting')").fetchall():
                n += jobs.enqueue(c, f"wf:{r['workflow_id']}:recover:{jobs.owner_id()}", "workflow", r["workflow_id"], r["run_id"])
        return n


def action_hash(draft_id, body_hash):
    return hashlib.sha256(canonical(["local_test_effect", draft_id, body_hash]).encode()).hexdigest()
