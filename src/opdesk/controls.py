"""Owner controls (rule R12; brief: "A kill switch stops every action within seconds; nothing changes until the owner
resumes it"). pause/resume need the owner's proof; every change is logged with its nonce (a proof is accepted once).
Pause is read by policy.check_controls (admission) and by the outbox just before each external call."""
import time

from . import owner, trace
from .db import tx


class ControlError(RuntimeError):
    pass


def _set(c, data_dir, key, value, reason, proof):
    nonce = owner.verify(data_dir, ("control", key, value, reason), proof)
    with tx(c):
        try:
            owner.consume(c, nonce, f"control {key}={value}")
        except owner.OwnerAuthError as e:
            raise ControlError(str(e)) from None
        try:
            c.execute("INSERT INTO owner_control_log(key, value, reason, nonce, at) VALUES (?,?,?,?,?)",
                      (key, value, reason[:500], nonce, time.time()))
        except Exception as e:     # UNIQUE nonce
            raise ControlError("this owner proof was already used") from e
        c.execute("INSERT INTO owner_controls(key, value, changed_by, nonce, at) VALUES (?,?, 'owner', ?, ?)"
                  " ON CONFLICT(key) DO UPDATE SET value=excluded.value, changed_by='owner', nonce=excluded.nonce,"
                  " at=excluded.at", (key, value, nonce, time.time()))
        if key == "paused" and value == "1":
            # queued effects of every run stay; they are re-checked at dispatch and cancelled there while paused
            pass
        trace.record(c, trigger="owner", agent="owner", action=f"control_{key}={value}", reason=reason[:500] or "owner")


def pause(c, data_dir, reason, proof):
    _set(c, data_dir, "paused", "1", reason, proof)


def resume(c, data_dir, reason, proof):
    _set(c, data_dir, "paused", "0", reason, proof)


def paused(c):
    r = c.execute("SELECT value FROM owner_controls WHERE key='paused'").fetchone()
    return r is not None and r["value"] == "1"
