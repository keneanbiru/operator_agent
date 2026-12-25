"""One durable outcome per prospect mail. All writes use the caller's transaction."""
import json
import time

ROLE = "conversation-agent"
PARKED = "awaiting inbound disposition"


def workflow(event):
    return f"evt:{event}:{ROLE}"


def recorded(c, run, event):
    return c.execute("SELECT 1 FROM inbound_dispositions WHERE run_id=? AND event_id=?",
                     (run, event)).fetchone() is not None


def record(c, run, event, outcome, reason):
    if not c.execute("INSERT OR IGNORE INTO inbound_dispositions VALUES(?,?,?,?,?)",
                     (run, event, outcome, reason, time.time())).rowcount:
        return
    if outcome == "owner_handoff":
        c.execute("INSERT OR IGNORE INTO owner_alerts VALUES(?,?,?,?)",
                  (run, "inbound", event, reason))
    c.execute("UPDATE messages SET processed=1 WHERE run_id=? AND event_id=? AND role=?",
              (run, event, ROLE))
    c.execute("UPDATE jobs SET state='done',last_error=NULL,updated_at=? WHERE run_id=? "
              "AND state='held' AND last_error=? AND ((kind='event' AND ref=?) OR (kind='workflow' AND ref=?))",
              (time.time(), run, PARKED, event, workflow(event)))


def interpreted(c, run, event, intent, results, silent=False):
    if intent and intent != "held":
        # I-61: one row per processed message, so a repeated request is counted by its meaning (person + intent)
        row = c.execute("SELECT json_extract(payload_json,'$.from'), virtual_now FROM inbox WHERE source='deliver' "
                        "AND event_id=?", (event,)).fetchone()
        if row and row[1]:
            c.execute("INSERT OR IGNORE INTO inbound_intents VALUES (?,?,?,?,?)", (run, event, row[0], intent, row[1]))
    if silent:
        record(c, run, event, "no_reply_needed", "repeated request; holding message already sent")
    elif intent in ("opt_out", "decline"):
        record(c, run, event, "no_reply_needed", intent)
    elif any(r["result"] == "held_by_checker" for r in results):
        record(c, run, event, "owner_handoff", "Checker held inbound action. Review required.")
    elif not any(r["result"] in ("admitted", "awaiting_approval") and
                 r["kind"] in ("send_message", "quote_price", "book_call") for r in results):
        record(c, run, event, "owner_handoff", "Inbound requires owner review.")


def delivery(c, key):
    row = c.execute("SELECT p.run_id,p.kind,o.state,p.source_refs_json FROM outbox o "
                    "JOIN proposals p USING(run_id,action_id) WHERE o.action_key=? AND p.agent=? "
                    "AND p.kind IN ('send_message','quote_price','book_call')", (key, ROLE)).fetchone()
    if not row:
        return
    for event in json.loads(row["source_refs_json"]):
        if row["state"] == "sent":
            if row["kind"] == "book_call":
                record(c, row["run_id"], event, "no_reply_needed", "Booking confirmed")
            else:
                record(c, row["run_id"], event, "reply_sent", key)
        elif row["state"] in ("failed", "held", "cancelled"):
            record(c, row["run_id"], event, "owner_handoff", "Delivery blocked. Check status before replying.")


def resolve(c, run, event, completed):
    """Return True for a disposition or a still-live outbox operation."""
    if recorded(c, run, event):
        return True
    rows = c.execute("SELECT o.action_key FROM proposals p JOIN outbox o USING(run_id,action_id) "
                     "WHERE p.run_id=? AND p.agent=? AND p.kind IN ('send_message','quote_price','book_call') "
                     "AND json_extract(p.source_refs_json,'$[0]')=?", (run, ROLE, event)).fetchall()
    for row in rows:
        delivery(c, row[0])
    if rows:
        return True
    if completed:
        row = c.execute("SELECT result_json FROM agent_runs WHERE run_key=? AND run_id=?",
                        (workflow(event)+":"+ROLE, run)).fetchone()
        data = json.loads(row[0]) if row else {}
        interpreted(c, run, event, data.get("intent"), [], silent=bool(data.get("silent")))
    return completed


def finish(c, job):
    run, ref = job["run_id"], job["ref"]
    if job["kind"] == "workflow" and not ref.startswith("evt:"):
        return "done", None
    event = ref if job["kind"] == "event" else ref.removeprefix("evt:").removesuffix(":" + ROLE)
    row = c.execute("SELECT state FROM workflows WHERE run_id=? AND workflow_id=?",
                    (run, workflow(event))).fetchone()
    if not row or (job["kind"] != "event" and ref != workflow(event)):
        return "done", None
    resolve(c, run, event, row[0] == "completed")
    return ("done", None) if recorded(c, run, event) else ("held", PARKED)


def reconcile(c, run, owners):
    from . import jobs
    from .forget import blocked
    rows = c.execute("SELECT i.event_id,i.payload_json FROM inbox i LEFT JOIN inbound_dispositions d "
                     "USING(run_id,event_id) WHERE i.source='deliver' AND i.kind='mail.received' "
                     "AND i.run_id=? AND i.disposition='accepted' AND d.event_id IS NULL", (run,)).fetchall()
    for event, raw in rows:
        p = json.loads(raw)
        if (not isinstance(p, dict) or not isinstance(p.get("from"), str) or p["from"] in owners
                or not isinstance(p.get("body"), str) or blocked(c, run, p.get("company"), event)
                or blocked(c, run, p["from"])):
            continue
        wid = workflow(event)
        if c.execute("SELECT 1 FROM jobs WHERE run_id=? AND state IN ('queued','claimed') AND "
                     "((kind='event' AND ref=?) OR (kind='workflow' AND ref=?))", (run,event,wid)).fetchone():
            continue
        wf = c.execute("SELECT state FROM workflows WHERE workflow_id=? AND run_id=?", (wid,run)).fetchone()
        if resolve(c, run, event, False):
            continue
        if wf and wf[0] == "cancelled":
            continue
        if wf and wf[0] == "waiting" and c.execute(
                "SELECT 1 FROM pending_actions p JOIN approval_requests a USING(approval_id) "
                "WHERE p.workflow_id=? AND a.state='pending'", (wid,)).fetchone():
            continue
        kind, ref = ("workflow", wid) if wf else ("event", event)
        key = f"inbound-recovery:{kind}:{event}"
        if not jobs.enqueue(c, key, kind, ref, run):
            # A prior recovery ran out of attempts or ended without a disposition.
            record(c, run, event, "owner_handoff", "Inbound recovery exhausted.")
