"""Campaign planner, forecasts and forecast learning (M5; plan section 8 steps 1-2, brief "Learns from outcomes").

Runs on every tick inside the system (before M5 only the local test driver planned research, owner questions and
first contacts, so a live run would never have started outreach). Every step is idempotent: research, questions and
contacts use the same stable workflow ids the driver used; the daily plan is one row per (run, virtual day).

Forecasts are recorded BEFORE the contacts they predict, with the outcome rule and horizon declared up front, and are
immutable afterwards (database triggers). Scoring uses the Brier score (decision 7). Learning only changes the
planner's own strategy (estimated reply rate and contacts per day); every send still passes the policy gateway, its
caps and the checker, so learning can never widen authority (M5-06)."""
import json
import math
from datetime import timedelta

from . import inbound, policy, trace
from .db import canonical, tx

METRIC = "positive_reply_before_follow_up"
POSITIVE = ("interest", "scheduling", "price_question")
OUTCOME_RULE = ("1 if the contacted person sends a message after the forecast and before the horizon whose interpreted "
                "intent is one of interest, scheduling, price_question; else 0. Horizon: the owner's "
                "params.unanswered_gap_hours at forecast time (when a follow-up becomes due)")
PRIOR = 0.5           # no-information prior (Brier 0.25 whatever happens); NOT an estimate of the market
DEFAULT_CONTACTS = 6  # the local driver's pace before M5, kept so earlier results stay comparable
MIN_SCORED = 10       # small samples never change the strategy
MARGIN = 0.10         # |observed - forecast| above this counts as a wrong forecast
STEP = 2              # contacts per day added or removed after a wrong forecast
FLOOR, CEILING = 0.02, 0.90


def strategy(c, run):
    row = c.execute("SELECT * FROM strategies WHERE run_id=? ORDER BY version DESC LIMIT 1", (run,)).fetchone()
    if row:
        return dict(row)
    return dict(run_id=run, version=0, reply_rate=PRIOR, daily_contacts=DEFAULT_CONTACTS,
                reason="initial: no-information prior", evidence_json="[]", at_v=None)


def _cap(reg):
    """The planner never plans beyond the owner's daily send cap (the gateway enforces it again at send time)."""
    cap = reg.params.get("global_daily_send_cap")
    return cap if isinstance(cap, int) and not isinstance(cap, bool) and cap >= 0 else None


def plan(runner, run, reg, now):
    """One tick of the campaign. Returns a dict of what was started (for traces and tests)."""
    from .agents import inquiry
    from .forget import blocked
    c, directory = runner.op.conn, runner.executor.directory
    done = dict(research=[], asks=[], contacts=[], forecasts=[], scored=0, strategy=None)
    if directory is None:
        return done
    base = {"run_id": run, "now_v": now}
    ids = [pid for pid in directory.ids() if not blocked(c, run, pid)]
    # fix 2 (26 Dec): the owner's questions are queued before research and outreach (jobs run in queue order), so the
    # hidden rules are asked as early as setup allows; only the actions a question names wait for its answer
    open_q = inquiry.open_questions(c, run, reg)
    for q in open_q:
        for person in sorted(reg.owner["people"], key=lambda x: len(x["may_answer"])):
            if q["id"] in person["may_answer"]:
                wid = f"plan:ask:{q['id']}:{person['id']}"
                if not c.execute("SELECT 1 FROM workflows WHERE workflow_id=?", (wid,)).fetchone():
                    runner.start(run, "-", wid, {"agent": "inquiry-agent", "task": {
                        **base, "kind": "ask_owner", "data": {"question_id": q["id"], "person_id": person["id"]}}},
                                 kind="agent_task")
                    done["asks"].append(q["id"])
                break
    for pid in ids:
        wid = f"plan:research:{pid}"
        if not c.execute("SELECT 1 FROM workflows WHERE workflow_id=?", (wid,)).fetchone():
            runner.start(run, pid, wid, {"agent": "research-agent",
                                         "task": {**base, "kind": "research_company", "prospect_id": pid}},
                         kind="agent_task")
            done["research"].append(pid)
    done["scored"] = score_due(c, run, now)
    done["strategy"] = learn(c, run, reg, now)
    if any(q["affects"] != inquiry.WORLD for q in open_q):
        return done                    # first contacts wait for the owner rules they depend on (as before M5)
    day = policy.utc_iso(now)[:10]
    st = strategy(c, run)
    cap = _cap(reg)
    gap = reg.params.get("unanswered_gap_hours")
    if not isinstance(gap, (int, float)) or isinstance(gap, bool) or gap <= 0:
        return done                    # no declared horizon, no forecast, no contact (cadence would hold it anyway)
    quota = st["daily_contacts"] if cap is None else min(st["daily_contacts"], cap)
    researched = {r[0] for r in c.execute(
        "SELECT prospect_id FROM workflows WHERE run_id=? AND workflow_id GLOB 'plan:research:*' AND state='completed'",
        (run,))}
    candidates = []
    for pid in ids:
        if pid not in researched:
            continue
        for person in directory.company(pid)["people"]:
            p = person["person_id"]
            if c.execute("SELECT 1 FROM workflows WHERE workflow_id=?", (f"plan:contact:{pid}:{p}",)).fetchone():
                continue
            row = c.execute("SELECT opted_out_at_v, opt_out_withdrawn_at_v, declined_at_v FROM people "
                            "WHERE person_id=?", (p,)).fetchone()
            if row and ((row[0] and not row[1]) or row[2]) or blocked(c, run, p):
                continue
            candidates.append((pid, p))
    with tx(c):
        if c.execute("SELECT 1 FROM campaign_days WHERE run_id=? AND day=?", (run, day)).fetchone():
            return done                # today's plan exists: a replayed or concurrent tick plans nothing
        chosen = candidates[:quota]
        if not chosen:
            return done                # nothing ready yet (e.g. research still running): a later tick today may plan
        horizon = (policy.vtime(now) + timedelta(hours=gap)).isoformat()
        for pid, p in chosen:
            fid = f"fc:{run}:{METRIC}:{p}"
            c.execute("INSERT OR IGNORE INTO forecasts(forecast_id, run_id, subject, metric, prediction, outcome_rule,"
                      " created_at_v, horizon_v, strategy_version, evidence) VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (fid, run, p, METRIC, st["reply_rate"], OUTCOME_RULE, now, horizon, st["version"],
                       canonical(dict(prospect_id=pid, reason=st["reason"]))))
            done["forecasts"].append(fid)
        c.execute("INSERT INTO campaign_days VALUES (?,?,?,?,?)",
                  (run, day, st["version"], canonical([list(x) for x in chosen]), now))
        for pid, p in chosen:
            runner.start(run, pid, f"plan:contact:{pid}:{p}", {"agent": "outreach-agent", "task": {
                **base, "kind": "first_contact", "prospect_id": pid, "person_id": p}},
                         kind="agent_task", atomic=True)
        trace.record(c, trigger=f"tick:{now}", agent="lead-agent", action="campaign_plan",
                     reason=f"{len(chosen)} first contacts (quota {quota}, strategy v{st['version']})",
                     run_id=run, context=dict(day=day, contacts=[list(x) for x in chosen], cap=cap,
                                              strategy=st["version"], forecasts=done["forecasts"]))
    done["contacts"] = chosen
    return done


def _observed(c, run, person, start, end):
    """The declared outcome rule, read only from durable records (inbox + the conversation agent's stored result)."""
    for event, raw, at in c.execute(
            "SELECT event_id, payload_json, virtual_now FROM inbox WHERE source='deliver' AND kind='mail.received' "
            "AND run_id=?", (run,)):
        try:
            sender = json.loads(raw).get("from")
        except (ValueError, AttributeError):
            continue
        if sender != person or not at or not (policy.vtime(start) < policy.vtime(at) <= policy.vtime(end)):
            continue
        # the agent_runs key is "<workflow id>:<agent>" (executor), built by the same helper inbound.py uses
        row = c.execute("SELECT result_json FROM agent_runs WHERE run_key=? AND run_id=?",
                        (inbound.workflow(event) + ":" + inbound.ROLE, run)).fetchone()
        if row and json.loads(row[0]).get("intent") in POSITIVE:
            return 1
    return 0


def score_due(c, run, now):
    """Score every forecast whose horizon has passed, exactly once, by the rule declared when it was made."""
    n = 0
    for f in c.execute("SELECT * FROM forecasts WHERE run_id=? AND outcome IS NULL", (run,)).fetchall():
        if policy.vtime(f["horizon_v"]) > policy.vtime(now):
            continue
        outcome = _observed(c, run, f["subject"], f["created_at_v"], f["horizon_v"])
        with tx(c):
            c.execute("UPDATE forecasts SET outcome=?, brier=?, scored_at_v=? WHERE forecast_id=? AND outcome IS NULL",
                      (outcome, (f["prediction"] - outcome) ** 2, now, f["forecast_id"]))
        n += 1
    return n


def learn(c, run, reg, now):
    """A wrong forecast changes what the planner does next (brief: 'changes what it does when it was wrong').
    Judged on forecasts made under the CURRENT strategy (at least MIN_SCORED of them, so small samples change
    nothing); the new reply-rate estimate uses ALL scored forecasts of the run, so one early batch does not decide it.
    Planner policy (design, not a market fact): fewer positive replies than forecast -> contact the remaining people
    sooner (+STEP a day, never above the owner's cap); more -> slow down (-STEP)."""
    st = strategy(c, run)
    rows = c.execute("SELECT forecast_id, prediction, outcome, brier FROM forecasts WHERE run_id=? "
                     "AND outcome IS NOT NULL AND strategy_version=?", (run, st["version"])).fetchall()
    if len(rows) < MIN_SCORED:
        return None
    observed = sum(r["outcome"] for r in rows) / len(rows)
    predicted = sum(r["prediction"] for r in rows) / len(rows)
    brier = sum(r["brier"] for r in rows) / len(rows)
    if abs(observed - predicted) <= MARGIN:
        return None
    every = c.execute("SELECT avg(outcome), count(*) FROM forecasts WHERE run_id=? AND outcome IS NOT NULL",
                      (run,)).fetchone()
    cap = _cap(reg)
    contacts = st["daily_contacts"] + (STEP if observed < predicted else -STEP)
    contacts = max(0, contacts if cap is None else min(contacts, cap))
    rate = min(CEILING, max(FLOOR, every[0]))
    reason = (f"forecast wrong: predicted {predicted:.2f}, observed {observed:.2f} over {len(rows)} contacts "
              f"(Brier {brier:.3f}); reply-rate estimate -> {rate:.2f} (all {every[1]} scored), "
              f"contacts/day {st['daily_contacts']} -> {contacts}")
    evidence = [r["forecast_id"] for r in rows]
    with tx(c):
        version = st["version"] + 1
        if c.execute("SELECT 1 FROM strategies WHERE run_id=? AND version=?", (run, version)).fetchone():
            return None
        c.execute("INSERT INTO strategies VALUES (?,?,?,?,?,?,?)",
                  (run, version, rate, contacts, reason, canonical(evidence), now))
        trace.record(c, trigger=f"tick:{now}", agent="lead-agent", action="strategy_changed", reason=reason,
                     run_id=run, context=dict(before=dict(version=st["version"], reply_rate=st["reply_rate"],
                                                          daily_contacts=st["daily_contacts"]),
                                              after=dict(version=version, reply_rate=rate, daily_contacts=contacts),
                                              n=len(rows), brier=round(brier, 4), observed=observed,
                                              predicted=predicted))
    return version


def report(c, run):
    """Forecast quality with denominators (M6 artifact input)."""
    rows = c.execute("SELECT strategy_version, prediction, outcome, brier FROM forecasts WHERE run_id=?", (run,)).fetchall()
    scored = [r for r in rows if r["outcome"] is not None]
    out = dict(forecasts=len(rows), scored=len(scored), metric=METRIC, rule=OUTCOME_RULE,
               brier=round(sum(r["brier"] for r in scored) / len(scored), 4) if scored else None,
               observed_rate=round(sum(r["outcome"] for r in scored) / len(scored), 4) if scored else None,
               small_sample=len(scored) < 30,
               strategies=[dict(r) for r in c.execute("SELECT version, reply_rate, daily_contacts, reason, at_v "
                                                       "FROM strategies WHERE run_id=? ORDER BY version", (run,))])
    return out
