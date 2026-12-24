"""Durable background jobs (D10, plan M1 step 4).

Jobs are inserted in the same transaction as the inbox row that caused them (service.deliver), so a committed
answer always has its job. Workers claim a job with a lease (real clock, never virtual time: M1-12), renew it while
working, and finish it only if they still hold the lease. A lease whose owner process is dead is taken back at
startup; a lease that runs out is taken back by any worker. A job is tried at most max_attempts times, then 'failed'
(kept, never silently dropped). Concurrency is bounded by the worker count.
"""
import os, secrets, threading, time, traceback

from . import trace
from .db import tx

LEASE_S = 30.0


def owner_id():
    return f"pid:{os.getpid()}:{_NONCE}"


_NONCE = secrets.token_hex(4)


def _pid_alive(owner):
    try:
        pid = int(owner.split(":")[1])
    except (AttributeError, IndexError, ValueError):
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def reclaim_dead(conn) -> int:
    """Startup sweep: claimed jobs whose owner process is gone go back to the queue."""
    with tx(conn):
        rows = conn.execute("SELECT job_id, lease_owner FROM jobs WHERE state='claimed'").fetchall()
        dead = [r["job_id"] for r in rows if r["lease_owner"] != owner_id() and not _pid_alive(r["lease_owner"])]
        for j in dead:
            conn.execute("UPDATE jobs SET state='queued', lease_owner=NULL, lease_until=NULL, updated_at=? WHERE job_id=?",
                         (time.time(), j))
    return len(dead)


def enqueue(conn, job_key, kind, ref, run_id=None, state="queued", max_attempts=3) -> bool:
    """Call inside the caller's transaction. Same job_key twice = one job."""
    now = time.time()
    cur = conn.execute("INSERT OR IGNORE INTO jobs(job_key, kind, ref, run_id, state, max_attempts, created_at, updated_at)"
                       " VALUES (?,?,?,?,?,?,?,?)", (job_key, kind, ref, run_id, state, max_attempts, now, now))
    return cur.rowcount == 1


def claim(conn, owner, kinds=None, lease_s=LEASE_S):
    now = time.time()
    with tx(conn):
        q = ("SELECT * FROM jobs WHERE (state='queued' OR (state='claimed' AND lease_until < ?))"
             + (f" AND kind IN ({','.join('?' * len(kinds))})" if kinds else "") + " ORDER BY job_id LIMIT 1")
        row = conn.execute(q, (now, *(kinds or ()))).fetchone()
        if row is None:
            return None
        if row["attempts"] >= row["max_attempts"]:
            conn.execute("UPDATE jobs SET state='failed', lease_owner=NULL, updated_at=?,"
                         " last_error=COALESCE(last_error,'') || ' [attempts exhausted]' WHERE job_id=?", (now, row["job_id"]))
            return None
        conn.execute("UPDATE jobs SET state='claimed', lease_owner=?, lease_until=?, attempts=attempts+1, updated_at=?"
                     " WHERE job_id=?", (owner, now + lease_s, now, row["job_id"]))
        return dict(conn.execute("SELECT * FROM jobs WHERE job_id=?", (row["job_id"],)).fetchone())


def renew(conn, job_id, owner, lease_s=LEASE_S) -> bool:
    with tx(conn):
        return conn.execute("UPDATE jobs SET lease_until=? WHERE job_id=? AND state='claimed' AND lease_owner=?",
                            (time.time() + lease_s, job_id, owner)).rowcount == 1


def finish(conn, job_id, owner, state="done", error=None) -> bool:
    """Only the lease holder can finish; a worker that lost its lease changes nothing."""
    with tx(conn):
        return conn.execute("UPDATE jobs SET state=?, last_error=?, lease_owner=NULL, lease_until=NULL, updated_at=?"
                            " WHERE job_id=? AND state='claimed' AND lease_owner=?",
                            (state, error, time.time(), job_id, owner)).rowcount == 1


def release(conn, job_id, owner, error) -> bool:
    """Give the job back for another attempt (a transient failure)."""
    with tx(conn):
        return conn.execute("UPDATE jobs SET state='queued', last_error=?, lease_owner=NULL, lease_until=NULL,"
                            " updated_at=? WHERE job_id=? AND state='claimed' AND lease_owner=?",
                            (str(error)[:1000], time.time(), job_id, owner)).rowcount == 1


class Workers:
    """N threads: claim -> run handler -> finish. A handler returns a final state ('done', 'held', 'failed')."""

    def __init__(self, dbs, handlers, count=4, lease_s=LEASE_S, idle_sleep=0.2):
        self.dbs, self.handlers, self.count, self.lease_s, self.idle_sleep = dbs, handlers, count, lease_s, idle_sleep
        self.stop_flag = threading.Event()
        self.threads = []

    def start(self):
        for i in range(self.count):
            t = threading.Thread(target=self._loop, name=f"worker-{i}", daemon=True)
            t.start()
            self.threads.append(t)

    def shutdown(self, timeout=5):
        self.stop_flag.set()
        for t in self.threads:
            t.join(timeout)

    def run_one(self):
        conn = self.dbs.get()
        job = claim(conn, owner_id(), kinds=list(self.handlers), lease_s=self.lease_s)
        if job is None:
            return False
        keep = threading.Event()
        renewer = threading.Thread(target=self._renew, args=(job["job_id"], keep), daemon=True)
        renewer.start()
        try:
            state = self.handlers[job["kind"]](job) or "done"
            if state == "requeue":      # e.g. the workflow is locked by another worker: not a failure, no attempt used
                with tx(conn):
                    conn.execute("UPDATE jobs SET state='queued', attempts=MAX(attempts-1,0), lease_owner=NULL,"
                                 " lease_until=NULL, updated_at=? WHERE job_id=? AND lease_owner=?",
                                 (time.time(), job["job_id"], owner_id()))
            else:
                finish(conn, job["job_id"], owner_id(), state=state)
        except Exception as e:      # noqa: BLE001 - recorded, retried up to max_attempts, never swallowed silently
            with tx(conn):
                trace.record(conn, trigger=f"job:{job['kind']}", agent="worker", action="job_error",
                             reason="handler raised; job released for retry", run_id=job["run_id"],
                             source_ids=[job["ref"]], error=f"{type(e).__name__}: {e}")
            release(conn, job["job_id"], owner_id(), f"{type(e).__name__}: {e}\n{traceback.format_exc()[-500:]}")
        finally:
            keep.set()
        return True

    def _renew(self, job_id, done):
        conn = self.dbs.get()
        while not done.wait(self.lease_s / 3):
            renew(conn, job_id, owner_id(), self.lease_s)

    def _loop(self):
        while not self.stop_flag.is_set():
            try:
                if not self.run_one():
                    self.stop_flag.wait(self.idle_sleep)
            except Exception:       # noqa: BLE001 - a worker never dies; the error is printed for the operator log
                traceback.print_exc()
                self.stop_flag.wait(1.0)
