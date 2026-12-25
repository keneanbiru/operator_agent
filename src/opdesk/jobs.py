"""Durable background jobs (D10, plan M1 step 4).

Lease identity (review H6, 25 Dec): every claim gets its OWN token "pid:<pid>:<nonce>:c<random>", so a worker that
lost its lease (expired, reclaimed) can neither renew nor finish nor release the new holder's lease, even inside the
same process. A job whose session is no longer open is never claimed, reclaimed or retried (review M3). Leases bound
how long a dead worker blocks a job; they do NOT fence a paused-but-alive worker: effects are fenced separately at
the effect itself (workflow guard now, outbox in M2).

Jobs are inserted in the same transaction as the inbox row that caused them (service.deliver), so a committed
answer always has its job. Workers claim a job with a lease (real clock, never virtual time: M1-12), renew it while
working, and finish it only if they still hold the lease. A lease whose owner process is dead is taken back at
startup; a lease that runs out is taken back by any worker. A job is tried at most max_attempts times, then 'failed'
(kept, never silently dropped). Concurrency is bounded by the worker count.
"""
import os, secrets, threading, time

from . import redact, trace
from .db import tx

LEASE_S = 30.0
REQUEUE_BACKOFF_S = 0.5


def owner_id():
    return f"pid:{os.getpid()}:{_NONCE}"


def new_token():
    return f"{owner_id()}:c{secrets.token_hex(6)}"


OPEN_RUN = "(run_id IS NULL OR run_id IN (SELECT run_id FROM sessions WHERE state='open'))"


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
        dead = [r["job_id"] for r in rows if not _pid_alive(r["lease_owner"])]
        for j in dead:
            conn.execute("UPDATE jobs SET state='queued', lease_owner=NULL, lease_until=NULL, updated_at=? WHERE job_id=?"
                         f" AND {OPEN_RUN}", (time.time(), j))
            conn.execute("UPDATE jobs SET state='cancelled', lease_owner=NULL, lease_until=NULL, updated_at=?"
                         " WHERE job_id=? AND state='claimed'", (time.time(), j))      # its session is not open
    return len(dead)


def enqueue(conn, job_key, kind, ref, run_id=None, state="queued", max_attempts=3) -> bool:
    """Call inside the caller's transaction. Same job_key twice = one job."""
    now = time.time()
    cur = conn.execute("INSERT OR IGNORE INTO jobs(job_key, kind, ref, run_id, state, max_attempts, created_at, updated_at)"
                       " VALUES (?,?,?,?,?,?,?,?)", (job_key, kind, ref, run_id, state, max_attempts, now, now))
    return cur.rowcount == 1


def claim(conn, owner=None, kinds=None, lease_s=LEASE_S):
    """Returns the job with job['lease_token'] = the token that must be shown to renew/finish/release. The token is
    ALWAYS fresh: a caller-given owner is only a prefix (second review H6)."""
    now = time.time()
    token = f"{owner or owner_id()}:c{secrets.token_hex(6)}"
    with tx(conn):
        q = (f"SELECT * FROM jobs WHERE (state='queued' OR (state='claimed' AND lease_until < ?)) AND {OPEN_RUN}"
             " AND not_before <= ?"
             + (f" AND kind IN ({','.join('?' * len(kinds))})" if kinds else "") + " ORDER BY job_id LIMIT 1")
        row = conn.execute(q, (now, now, *(kinds or ()))).fetchone()
        if row is None:
            return None
        if row["attempts"] >= row["max_attempts"]:
            conn.execute("UPDATE jobs SET state='failed', lease_owner=NULL, updated_at=?,"
                         " last_error=COALESCE(last_error,'') || ' [attempts exhausted]' WHERE job_id=?", (now, row["job_id"]))
            return None
        conn.execute("UPDATE jobs SET state='claimed', lease_owner=?, lease_until=?, attempts=attempts+1, updated_at=?"
                     " WHERE job_id=?", (token, now + lease_s, now, row["job_id"]))
        job = dict(conn.execute("SELECT * FROM jobs WHERE job_id=?", (row["job_id"],)).fetchone())
        job["lease_token"] = token
        return job


def renew(conn, job_id, owner, lease_s=LEASE_S) -> bool:
    with tx(conn):
        now = time.time()           # an expired lease is lost, even if nobody has taken it yet
        return conn.execute("UPDATE jobs SET lease_until=? WHERE job_id=? AND state='claimed' AND lease_owner=?"
                            " AND lease_until >= ?", (now + lease_s, job_id, owner, now)).rowcount == 1


def finish(conn, job_id, owner, state="done", error=None) -> bool:
    """Only the holder of an UNEXPIRED lease can finish; a worker whose lease ran out changes nothing, and the job is
    reclaimed and run again (handlers are idempotent; third review H6)."""
    with tx(conn):
        now = time.time()
        if state == "done":
            job = conn.execute("SELECT * FROM jobs WHERE job_id=? AND state='claimed' AND lease_owner=? "
                               "AND lease_until>=?", (job_id,owner,now)).fetchone()
            if job and (job["kind"] == "event" or job["kind"] == "workflow" and job["ref"].endswith(":conversation-agent")):
                from . import inbound
                state, error = inbound.finish(conn, job)
        return conn.execute("UPDATE jobs SET state=?, last_error=?, lease_owner=NULL, lease_until=NULL, updated_at=?"
                            " WHERE job_id=? AND state='claimed' AND lease_owner=? AND lease_until >= ?",
                            (state, error, now, job_id, owner, now)).rowcount == 1


def release(conn, job_id, owner, error) -> bool:
    """Give the job back for another attempt (a transient failure)."""
    with tx(conn):
        now = time.time()
        return conn.execute("UPDATE jobs SET state='queued', last_error=?, lease_owner=NULL, lease_until=NULL,"
                            " updated_at=? WHERE job_id=? AND state='claimed' AND lease_owner=? AND lease_until >= ?",
                            (str(error)[:1000], now, job_id, owner, now)).rowcount == 1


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
        job = claim(conn, kinds=list(self.handlers), lease_s=self.lease_s)
        if job is None:
            return False
        tok = job["lease_token"]
        keep = threading.Event()
        renewer = threading.Thread(target=self._renew, args=(job["job_id"], tok, keep), daemon=True)
        renewer.start()
        try:
            state = self.handlers[job["kind"]](job) or "done"
            if state == "requeue":      # e.g. the workflow is locked by another worker: not a failure, no attempt used
                with tx(conn):
                    # back off a little so other jobs are not starved by the busy one (second review N9)
                    now = time.time()
                    conn.execute("UPDATE jobs SET state='queued', attempts=MAX(attempts-1,0), lease_owner=NULL,"
                                 " lease_until=NULL, not_before=?, updated_at=? WHERE job_id=? AND state='claimed'"
                                 " AND lease_owner=? AND lease_until >= ?",
                                 (now + REQUEUE_BACKOFF_S, now, job["job_id"], tok, now))
            else:
                finish(conn, job["job_id"], tok, state=state)
        except Exception as e:      # noqa: BLE001 - recorded, retried up to max_attempts, never swallowed silently
            with tx(conn):
                trace.record(conn, trigger=f"job:{job['kind']}", agent="worker", action="job_error",
                             reason="handler raised; job released for retry", run_id=job["run_id"],
                             source_ids=[job["ref"]], error=f"{type(e).__name__}: (redacted)")
            release(conn, job["job_id"], tok, f"{type(e).__name__}: (redacted)")  # redact, THEN cut
        finally:
            keep.set()
        return True

    def _renew(self, job_id, tok, done):
        conn = self.dbs.get()
        while not done.wait(self.lease_s / 3):
            try:
                if not renew(conn, job_id, tok, self.lease_s):
                    return          # lease lost (cancelled by stop or taken back): nothing more to renew
            except Exception:       # noqa: BLE001 - a failed renewal lets the lease run out; effects are fenced elsewhere
                redact.print_exc()

    def _loop(self):
        while not self.stop_flag.is_set():
            try:
                if not self.run_one():
                    self.stop_flag.wait(self.idle_sleep)
            except Exception:       # noqa: BLE001 - a worker never dies; the error is printed for the operator log
                redact.print_exc()
                self.stop_flag.wait(1.0)
