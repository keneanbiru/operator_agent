"""Spending limits (rule R14; user clarification 5; plan M2-09, M2-A2).

Every model call reserves BEFORE it runs, inside one write transaction, so concurrent callers cannot pass a limit
together. Each reservation names run, prospect, agent and virtual day, so cost per prospect / day / agent is summed
from records. Cost classes:
  free          verified $0 route (e.g. an OpenRouter ':free' model): reserves 0, needs no limit.
  subscription  covered by an allowance already paid (the Codex subscription): no dollar figure is invented; counted
                as calls, never as dollars.
  actual        a provider-charged call: needs a positive reservation within an owner-authorized limit for its scope;
                without a limit row the call is refused (no paid spending is authorized by default, C4).
  estimated     as actual, but the price is an estimate; the method is stored in price_source.
  unknown       a call whose price cannot be bounded is refused before it runs.
After the call: settle with the provider-reported figure; if the figure cannot be read the reservation becomes
'unknown' and its reserved amount keeps counting against the limit (never released by guess)."""
import math, secrets, time

from . import owner
from .db import tx

PAID = ("actual", "estimated")


class BudgetRefused(RuntimeError):
    pass


def _money(x, what, allow_zero=True):
    """A finite, non-negative number (review B01: NaN, infinities and negatives would defeat the limit)."""
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x < 0 or (x == 0 and not allow_zero):
        raise BudgetRefused(f"{what} must be a finite {'non-negative' if allow_zero else 'positive'} number, got {x!r}")
    return float(x)


def set_limit(c, data_dir, scope, limit_usd, authorized_by, note, proof):
    """Owner only, with the owner's proof (each proof once). A paid amount must be authorized by the user (C4)."""
    limit_usd = _money(limit_usd, "limit")
    nonce = owner.verify(data_dir, ("budget_limit", scope, repr(float(limit_usd)), note), proof)
    with tx(c):
        owner.consume(c, nonce, f"budget_limit {scope}")
        c.execute("INSERT INTO budget_limits(scope, limit_usd, authorized_by, authorized_at, note) VALUES (?,?,?,?,?)"
                  " ON CONFLICT(scope) DO UPDATE SET limit_usd=excluded.limit_usd, authorized_by=excluded.authorized_by,"
                  " authorized_at=excluded.authorized_at, note=excluded.note",
                  (scope, float(limit_usd), authorized_by, time.time(), note))


def committed(c, scope):
    """Dollars that count against the scope: open reservations, unknown outcomes (at their reserved amount) and
    settled actual charges."""
    r = c.execute("SELECT COALESCE(SUM(CASE WHEN state IN ('reserved','unknown') THEN reserved_usd"
                  " WHEN state='settled' THEN actual_usd ELSE 0 END), 0) FROM budget_reservations WHERE scope=? AND"
                  " cost_class IN ('actual','estimated')", (scope,)).fetchone()
    return float(r[0])


def reserve(c, *, scope, purpose, model, cost_class, agent, price_source, reserved_usd=None, run_id=None,
            prospect_id=None, virtual_day=None):
    if cost_class not in ("free", "subscription", "actual", "estimated", "unknown"):
        raise BudgetRefused(f"unknown cost class {cost_class!r}")
    if cost_class == "unknown":
        raise BudgetRefused("the price of this call cannot be bounded; refused before it runs (R14)")
    if cost_class in PAID:
        if reserved_usd is None:
            raise BudgetRefused("a paid call needs a positive reservation from a stated price source")
        reserved_usd = _money(reserved_usd, "reservation", allow_zero=False)
    if cost_class == "free" and reserved_usd not in (None, 0, 0.0):
        raise BudgetRefused("a free call reserves 0")
    if not price_source:
        raise BudgetRefused("the price source must be stated")
    rid = f"res:{secrets.token_hex(8)}"
    with tx(c):
        if cost_class in PAID:
            lim = c.execute("SELECT limit_usd FROM budget_limits WHERE scope=?", (scope,)).fetchone()
            if lim is None:
                raise BudgetRefused(f"no authorized spending limit for {scope!r}; paid calls are not allowed")
            used = committed(c, scope)
            if used + reserved_usd > lim["limit_usd"] + 1e-12:
                raise BudgetRefused(f"limit {lim['limit_usd']:.4f} USD for {scope!r} would be passed "
                                    f"(committed {used:.4f} + {reserved_usd:.4f})")
        c.execute("INSERT INTO budget_reservations(res_id, scope, purpose, model, price_source, reserved_usd, cost_class,"
                  " run_id, prospect_id, agent, virtual_day, state, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,'reserved',?)",
                  (rid, scope, purpose[:200], model, price_source[:300],
                   0.0 if cost_class == "free" else (reserved_usd if cost_class in PAID else None), cost_class,
                   run_id, prospect_id, agent, virtual_day, time.time()))
    return rid


def settle(c, res_id, actual_usd=None, evidence=None):
    """Free/subscription: settled with no dollar figure beyond 0/None. Paid: the provider-reported figure, or None
    when it could not be read -> 'unknown' (the reservation keeps counting)."""
    with tx(c):
        r = c.execute("SELECT * FROM budget_reservations WHERE res_id=?", (res_id,)).fetchone()
        if r is None or r["state"] != "reserved":
            return False
        if r["cost_class"] == "free" and type(actual_usd) in (int, float) and 0 < actual_usd < math.inf:
            # Preserve a provider-reported charge even if the free route violated its contract.
            c.execute("UPDATE budget_reservations SET cost_class='actual' WHERE res_id=?", (res_id,))
            state = "settled"
        elif r["cost_class"] in PAID:
            try:
                actual_usd = None if actual_usd is None else _money(actual_usd, "charge")
            except BudgetRefused as e:          # an unreadable figure is unknown, and keeps its reservation counting
                actual_usd, evidence = None, f"{evidence or ''} invalid figure: {e}"
            state = "settled" if actual_usd is not None else "unknown"
        else:
            state, actual_usd = "settled", (0.0 if r["cost_class"] == "free" else None)
        c.execute("UPDATE budget_reservations SET state=?, actual_usd=?, settled_at=?, evidence=? WHERE res_id=?",
                  (state, actual_usd, time.time(), (evidence or "")[:500], res_id))
    return True


def release(c, res_id, why):
    """The call never ran (refused, cancelled before sending)."""
    with tx(c):
        return c.execute("UPDATE budget_reservations SET state='released', settled_at=?, evidence=? WHERE res_id=? AND"
                         " state='reserved'", (time.time(), why[:500], res_id)).rowcount == 1


def report(c, by):
    """Cost grouped by 'prospect_id' | 'virtual_day' | 'agent': per cost class, calls and known dollars; unknown
    dollars are reported as unknown, never filled in."""
    assert by in ("prospect_id", "virtual_day", "agent", "run_id")
    out = {}
    for r in c.execute(f"SELECT {by} AS k, cost_class, state, COUNT(*) n, SUM(actual_usd) usd FROM budget_reservations"
                       f" WHERE state != 'released' GROUP BY {by}, cost_class, state"):
        d = out.setdefault(r["k"], {})
        # subscription calls have NO dollar figure (review B02): known_usd stays None, never a made-up 0
        e = d.setdefault(r["cost_class"], {"calls": 0, "known_usd": None if r["cost_class"] == "subscription" else 0.0,
                                           "unknown_calls": 0})
        e["calls"] += r["n"]
        if r["cost_class"] in PAID and r["state"] in ("unknown", "reserved"):
            e["unknown_calls"] += r["n"]
        elif r["usd"] is not None and e["known_usd"] is not None:
            e["known_usd"] += float(r["usd"])
    return out
