"""Rebuild only from original rows. Never recursively summarize a summary."""
from .db import canonical, tx
from . import trace


def extract(rows, protected):
    facts, questions, seen = [], [], set()
    for row in rows:
        text = row["body"].strip()
        if text in seen:
            continue
        seen.add(text)
        pair = [row["event_id"], text[:96]]
        facts.append(pair)
        if "?" in text:
            questions.append(row["event_id"])
    answers = protected.get("answers", [])
    parsed = {r["parsed_json"] for r in answers if r["parsed_json"]}
    return dict(excerpts=facts, possible_questions=questions,
                contradictions=[r["event_id"] for r in answers if r["parsed_json"]] if len(parsed)>1 else [],
                facts=[[m["record_id"],m["evidence"]] for m in protected.get("memory", [])],
                commitments=[r["action_id"] for r in protected.get("actions", [])],
                processed=[r["event_id"] for r in rows])


def publish(c, key, old, snapshot, reload, before, after, summary, digest, hook=None):
    from .context import ContextOverBudget
    if hook:
        hook("before")
    with tx(c):
        try:
            valid = snapshot == reload() and summary == extract(old, snapshot[0])
        except ContextOverBudget:
            valid = False
        status = "valid" if valid else "stale"
        versions = dict(policy=snapshot[0]["version"], protected=digest(snapshot[0]),
                        memory=digest(snapshot[0].get("memory", [])))
        if valid:
            c.execute("INSERT INTO summaries VALUES(NULL,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (*key, old[-1]["seq"], digest(snapshot), canonical(versions),
                       canonical(summary), before, after, status, "none", 0))
        trace.record(c, trigger="context", agent=key[1], action="compact", reason=status,
                     run_id=key[0], policy_version=versions["policy"],
                     context=dict(versions, before=before, after=after, source_hash=digest(old)))
    if hook:
        hook("after")
    if not valid:
        raise ContextOverBudget("stale compaction")
