"""Persistent workflows on LangGraph (D02, D03; plan M1 step 3).

- Graph state holds references only (ids and hashes); text lives in our own tables (forget design F-a).
- Every invoke goes through WorkflowRunner._invoke, which always passes durability="sync": a node's result is on
  disk before the next node starts, for first starts, crash resumes (None) and approval resumes (Command(resume=)).
- The workflow registry row (with the saved input) is written in the same transaction as the job that runs it, so a
  crash before the first checkpoint is recovered from the saved input (M1-03).
- Recovery classifies each thread from its checkpoint: never started -> start from saved input; runnable -> resume
  with None; waiting -> resume ONLY after an authenticated owner decision is on record; completed -> skip.
- One worker per thread at a time (lock with lease); different threads run in parallel (M1-06).
- Fencing (review H3/H4/H7, 25 Dec): every lock acquisition has its own token. Every node that writes runs a guard
  INSIDE the same transaction as its write: session still open, workflow not cancelled, lock still held by this
  token. A stopped run, a cancelled workflow or a worker that lost its lock therefore cannot commit anything. The
  checkpoint database is separate and not fenced: a stale worker could still write a checkpoint, but no effect.
- Node bodies can run again if the process dies after a node's own commit and before its checkpoint (review M4).
  Exactly-once is therefore claimed for LOGICAL effects (stable keys: draft, approval, notice, effect), not for node
  executions; node_runs records every execution honestly.

The M1 graph is a skeleton (research -> draft -> policy -> notify -> wait -> execute) whose effects are LOCAL test
records. M2 replaces policy/notify/execute with the gateway, checker, approval service and outbox; the runner stays.
"""
import hashlib, json, os, secrets, sqlite3, threading, time, traceback
from typing import Optional, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from . import faults, jobs, owner, redact, trace
from .db import canonical, tx

LOCK_S = 120.0


class LockBusy(RuntimeError):
    pass


class LockLost(RuntimeError):
    """This invocation no longer owns the workflow: abort WITHOUT writing a terminal outcome (second review N3)."""


class WfState(TypedDict, total=False):
    workflow_id: str
    run_id: str
    prospect_id: str
    draft_id: Optional[str]
    approval_id: Optional[str]
    action_id: Optional[str]
    outcome: Optional[str]


class FencedSaver(SqliteSaver):
    """Checkpoint writes are fenced too (third review H7): only an invocation whose lock token is still the live,
    unexpired lock of its workflow may write. Limit: checkpoints live in a separate SQLite file, so the check and the
    write are two steps (a window of milliseconds); business effects stay fenced inside their own transaction."""

    def __init__(self, conn, runner):
        super().__init__(conn)
        self._runner = runner

    def _check(self, config):
        tok = (config.get("configurable") or {}).get("lock_token")
        tid = (config.get("configurable") or {}).get("thread_id")
        row = self._runner.op.conn.execute("SELECT workflow_id, lock_owner, lock_until FROM workflows WHERE thread_id=?",
                                           (tid,)).fetchone()
        if not tok or row is None or row["lock_owner"] != tok or row["lock_until"] is None or row["lock_until"] < time.time():
            raise LockLost(row["workflow_id"] if row else tid)

    def put(self, config, checkpoint, metadata, new_versions):
        self._check(config)
        return super().put(config, checkpoint, metadata, new_versions)

    def put_writes(self, config, writes, task_id, task_path=""):
        self._check(config)
        return super().put_writes(config, writes, task_id, task_path)


def thread_id_for(prospect_id, workflow_id):
    return f"prospect:{prospect_id}:workflow:{workflow_id}"


class WorkflowRunner:
    def __init__(self, op):
        self.op = op
        self.ck_conn = sqlite3.connect(op.dir / "checkpoints.db", check_same_thread=False)
        self.saver = FencedSaver(self.ck_conn, self)
        self.saver.setup()
        self.graph = self._build().compile(checkpointer=self.saver)

    # ---- the skeleton graph -------------------------------------------------------------------------------------------
    def _guard(self, c, s, token):
        """Call INSIDE a write transaction, with THIS invocation's lock token (from its own config, never from shared
        state: second review N2). Returns True if it may write, False if the business says stop (session not open or
        workflow cancelled), and raises LockLost if this invocation no longer holds a live lock."""
        wid = s["workflow_id"]
        row = c.execute("SELECT w.state, w.lock_owner, w.lock_until, x.state AS session FROM workflows w JOIN sessions x"
                        " ON x.run_id = w.run_id WHERE w.workflow_id=?", (wid,)).fetchone()
        if row is None or row["lock_owner"] != token or row["lock_until"] is None or row["lock_until"] < time.time():
            raise LockLost(wid)
        return row["state"] != "cancelled" and row["session"] == "open"

    def _ran(self, state, node, token):
        """Audit one node execution. Returns False when the workflow must stop (stopped or cancelled)."""
        faults.point(f"before:{node}")
        c = self.op.conn
        with tx(c):
            if not self._guard(c, state, token):
                return False
            c.execute("INSERT INTO node_runs(thread_id, node, pid, at) VALUES (?,?,?,?)",
                      (thread_id_for(state["prospect_id"], state["workflow_id"]), node, os.getpid(), time.time()))
            trace.record(c, trigger="workflow", agent="skeleton", action=f"node:{node}", run_id=state["run_id"],
                         workflow_id=state["workflow_id"], reason="M1 skeleton node (no model call)")
        return True

    def _build(self):
        g = StateGraph(WfState)
        CANCELLED = {"outcome": "cancelled"}

        def research(s, config):
            tok = config['configurable']['lock_token']
            if not self._ran(s, "research", tok):
                return CANCELLED
            # Saved input is read BY REFERENCE from the registry, on first run and after any crash, and never copied
            # into graph state, so checkpoints hold no customer text (third review M9, fourth review M13).
            inp = self.saved_input(s["workflow_id"])
            c = self.op.conn
            with tx(c):
                if not self._guard(c, s, tok):
                    return CANCELLED
                trace.record(c, trigger="workflow", agent="skeleton", action="input_loaded", run_id=s["run_id"],
                             workflow_id=s["workflow_id"], reason="saved input read from the registry",
                             context={"input_hash": hashlib.sha256(canonical(inp).encode()).hexdigest(), "n_fields": len(inp)})
            return {}

        def draft(s, config):
            tok = config['configurable']['lock_token']
            if not self._ran(s, "draft", tok):
                return CANCELLED
            faults.point("draft:before_write")
            did = f"{s['workflow_id']}:draft:1"
            body = f"[LOCAL TEST DRAFT] workflow {s['workflow_id']}"
            c = self.op.conn
            with tx(c):
                if not self._guard(c, s, tok):
                    return CANCELLED
                c.execute("INSERT OR IGNORE INTO drafts(draft_id, thread_id, body, body_hash, at) VALUES (?,?,?,?,?)",
                          (did, thread_id_for(s["prospect_id"], s["workflow_id"]), body,
                           hashlib.sha256(body.encode()).hexdigest(), time.time()))
            return {"draft_id": did}

        def policy(s, config):
            tok = config['configurable']['lock_token']
            return {} if self._ran(s, "policy", tok) else CANCELLED

        def notify(s, config):
            tok = config['configurable']['lock_token']
            if not self._ran(s, "notify", tok):
                return CANCELLED
            faults.point("notify:before_write")
            aid = f"{s['workflow_id']}:approval:1"
            c = self.op.conn
            with tx(c):
                if not self._guard(c, s, tok):
                    return CANCELLED
                h = c.execute("SELECT body_hash FROM drafts WHERE draft_id=?", (s["draft_id"],)).fetchone()[0]
                c.execute("INSERT OR IGNORE INTO approvals(approval_id, thread_id, action_hash, state, created_at)"
                          " VALUES (?,?,?,'pending',?)", (aid, thread_id_for(s["prospect_id"], s["workflow_id"]),
                                                         action_hash(s["draft_id"], h), time.time()))
                c.execute("INSERT OR IGNORE INTO notices(notice_key, approval_id, thread_id, at) VALUES (?,?,?,?)",
                          (f"{aid}:notice", aid, thread_id_for(s["prospect_id"], s["workflow_id"]), time.time()))
            faults.point("notify:after_write")          # committed, but the node's checkpoint is not yet written
            return {"approval_id": aid}

        def wait(s, config):
            tok = config['configurable']['lock_token']
            if not self._ran(s, "wait", tok):
                return CANCELLED
            interrupt({"approval_id": s["approval_id"]})       # ids only; the resume value grants nothing
            row = self.op.conn.execute("SELECT state FROM approvals WHERE approval_id=?", (s["approval_id"],)).fetchone()
            return {"outcome": row["state"]}

        def execute(s, config):
            tok = config['configurable']['lock_token']
            if not self._ran(s, "execute", tok):
                return CANCELLED
            faults.point("execute:before_write")
            c = self.op.conn
            key = f"{s['workflow_id']}:action:1"
            with tx(c):         # every check and the effect in ONE transaction: a stop cannot slip in between (H3)
                if not self._guard(c, s, tok):
                    return CANCELLED
                d = c.execute("SELECT body_hash FROM drafts WHERE draft_id=?", (s["draft_id"],)).fetchone()
                a = c.execute("SELECT action_hash, state FROM approvals WHERE approval_id=?", (s["approval_id"],)).fetchone()
                if a["state"] != "approved" or a["action_hash"] != action_hash(s["draft_id"], d["body_hash"]):
                    return {"outcome": "not_authorised"}
                c.execute("INSERT OR IGNORE INTO effects(action_key, thread_id, kind, payload_hash, pid, at) VALUES"
                          " (?,?,?,?,?,?)", (key, thread_id_for(s["prospect_id"], s["workflow_id"]), "local_test_effect",
                                             d["body_hash"], os.getpid(), time.time()))
            return {"action_id": key, "outcome": "executed"}

        for name, fn in (("research", research), ("draft", draft), ("policy", policy), ("notify", notify),
                         ("wait", wait), ("execute", execute)):
            g.add_node(name, fn)
        def then(nxt):
            return lambda st: END if st.get("outcome") == "cancelled" else nxt
        g.add_edge(START, "research")
        g.add_conditional_edges("research", then("draft"), ["draft", END])
        g.add_conditional_edges("draft", then("policy"), ["policy", END])
        g.add_conditional_edges("policy", then("notify"), ["notify", END])
        g.add_conditional_edges("notify", then("wait"), ["wait", END])
        g.add_conditional_edges("wait", lambda st: "wait" if st.get("outcome") == "pending" else
                                ("execute" if st.get("outcome") == "approved" else END), ["wait", "execute", END])
        g.add_edge("execute", END)
        return g

    # ---- registry and jobs ----------------------------------------------------------------------------------------------
    def start(self, run_id, prospect_id, workflow_id, saved_input, kind="skeleton"):
        tid = thread_id_for(prospect_id, workflow_id)
        c = self.op.conn
        with tx(c):
            if not c.execute("SELECT 1 FROM sessions WHERE run_id=? AND state='open'", (run_id,)).fetchone():
                raise ValueError(f"run {run_id} is not open; no workflow is registered")      # second review N8
            now = time.time()
            c.execute("INSERT OR IGNORE INTO workflows(workflow_id, run_id, prospect_id, thread_id, kind, saved_input_json,"
                      " state, created_at, updated_at) VALUES (?,?,?,?,?,?,'new',?,?)",
                      (workflow_id, run_id, prospect_id, tid, kind, canonical(redact.value(saved_input)), now, now))
            jobs.enqueue(c, f"wf:{workflow_id}:start", "workflow", workflow_id, run_id)
        faults.point("workflow:after_registry_commit")
        return tid

    def saved_input(self, wid):
        r = self.op.conn.execute("SELECT saved_input_json FROM workflows WHERE workflow_id=?", (wid,)).fetchone()
        return json.loads(r["saved_input_json"] or "{}") if r else {}

    def _config(self, tid, token=None):
        cfg = {"configurable": {"thread_id": tid}}
        if token:
            cfg["configurable"]["lock_token"] = token       # bound to THIS invocation only
        return cfg

    def _invoke(self, tid, value, token):
        return self.graph.invoke(value, self._config(tid, token), durability="sync")      # the ONLY invoke path

    def classify(self, tid):
        snap = self.graph.get_state(self._config(tid))
        if snap.created_at is None and not snap.values:
            return "never_started"
        if snap.interrupts:
            return "waiting"
        if snap.next:
            return "runnable"
        return "completed"

    def _lock(self, wid):
        """Take the workflow lock with a NEW token for this acquisition (no re-entry). Free if unowned, expired, or
        owned by a dead process."""
        now = time.time()
        token = f"{jobs.owner_id()}:t{threading.get_ident()}:g{secrets.token_hex(6)}"
        c = self.op.conn
        with tx(c):
            row = c.execute("SELECT lock_owner, lock_until FROM workflows WHERE workflow_id=?", (wid,)).fetchone()
            if row is None:
                raise KeyError(wid)
            free = row["lock_owner"] is None or row["lock_until"] < now or not jobs._pid_alive(row["lock_owner"])
            if not free:
                raise LockBusy(wid)
            c.execute("UPDATE workflows SET lock_owner=?, lock_until=? WHERE workflow_id=?", (token, now + LOCK_S, wid))
        return token

    def _unlock(self, wid, token):
        with tx(self.op.conn):
            self.op.conn.execute("UPDATE workflows SET lock_owner=NULL, lock_until=NULL WHERE workflow_id=? AND lock_owner=?",
                                 (wid, token))

    def _set_state(self, wid, state, token):
        """Fenced: only the holder of an UNEXPIRED lock changes the registry state (third review M10); cancelled is
        final. Lost ownership raises LockLost, so the caller never reports an outcome it did not record."""
        with tx(self.op.conn):
            now = time.time()
            r = self.op.conn.execute("SELECT state, lock_owner, lock_until FROM workflows WHERE workflow_id=?", (wid,)).fetchone()
            if r is None or r["lock_owner"] != token or r["lock_until"] is None or r["lock_until"] < now:
                raise LockLost(wid)
            self.op.conn.execute("UPDATE workflows SET state=?, updated_at=? WHERE workflow_id=? AND state<>'cancelled'",
                                 (state, now, wid))

    def advance(self, wid):
        """Move one workflow as far as it can go. Safe to call any number of times (idempotent by classification)."""
        token = self._lock(wid)
        done = threading.Event()

        def renew():        # long steps (model calls, later milestones) keep the lock; losing it fences all writes
            c = self.op.dbs.get()
            while not done.wait(LOCK_S / 3):
                try:
                    with tx(c):          # an expired lock is lost and never revived (third review M10)
                        now = time.time()
                        n = c.execute("UPDATE workflows SET lock_until=? WHERE workflow_id=? AND lock_owner=?"
                                      " AND lock_until >= ?", (now + LOCK_S, wid, token, now)).rowcount
                    if n == 0:
                        return
                except Exception:       # noqa: BLE001 - the lock runs out; the guard then refuses every write
                    redact.print_exc()
        threading.Thread(target=renew, daemon=True).start()
        try:
            row = self.op.conn.execute("SELECT * FROM workflows WHERE workflow_id=?", (wid,)).fetchone()
            tid = row["thread_id"]
            if row["state"] in ("cancelled", "completed"):
                return row["state"]
            if not self.op.session_open(row["run_id"]):
                self._set_state(wid, "cancelled", token)       # fenced like every registry write (M10)
                return "cancelled"
            kind = self.classify(tid)
            if kind == "never_started":
                self._set_state(wid, "running", token)
                faults.point("workflow:before_first_invoke")
                # The first state comes from the registry row (identity only); nodes load the saved input by reference.
                self._invoke(tid, {"workflow_id": wid, "run_id": row["run_id"], "prospect_id": row["prospect_id"]}, token)
            elif kind == "runnable":
                self._set_state(wid, "running", token)
                self._invoke(tid, None, token)
            elif kind == "waiting":
                aid = self.graph.get_state(self._config(tid)).interrupts[0].value["approval_id"]
                st = self.op.conn.execute("SELECT state FROM approvals WHERE approval_id=?", (aid,)).fetchone()["state"]
                if st == "pending":
                    self._set_state(wid, "waiting", token)
                    return "waiting"
                if st not in ("approved", "refused"):           # cancelled / expired: never resumed (review M5)
                    self._set_state(wid, "cancelled", token)
                    return "cancelled"
                self._invoke(tid, Command(resume={"approval_id": aid}), token)
            after = self.classify(tid)
            final = {"waiting": "waiting", "completed": "completed"}.get(after, "running")
            self._set_state(wid, final, token)
            return self.op.conn.execute("SELECT state FROM workflows WHERE workflow_id=?", (wid,)).fetchone()["state"]
        finally:
            done.set()
            self._unlock(wid, token)

    def handle_job(self, job):
        try:
            self.advance(job["ref"])
        except (LockBusy, LockLost):
            return "requeue"            # another invocation owns it, or ours ran out: try again later, nothing lost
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
            if not self.op.session_open(row["run_id"]):
                return False                    # a closed or stopped run takes no decisions (second review N8)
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
            for r in c.execute("SELECT w.workflow_id, w.run_id, w.state FROM workflows w JOIN sessions x ON x.run_id=w.run_id"
                               " WHERE w.state IN ('new','running','waiting') AND x.state='open'").fetchall():
                n += jobs.enqueue(c, f"wf:{r['workflow_id']}:recover:{jobs.owner_id()}", "workflow", r["workflow_id"], r["run_id"])
        return n


def action_hash(draft_id, body_hash):
    return hashlib.sha256(canonical(["local_test_effect", draft_id, body_hash]).encode()).hexdigest()
