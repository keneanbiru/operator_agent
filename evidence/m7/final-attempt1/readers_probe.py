"""Attempt-2 readers probe (26 Dec): the real model (Codex CLI, then the free route) reads REAL graded attempt-1
records (read-only copy of ~/opdesk-live/final1): the MW-15 owner rule, and every received mail for pilot-order
intent and meeting qualification. Local only; nothing is sent to Sim Hours."""
import json, os, sqlite3, sys, time
REPO = os.path.expanduser("~/trp2-week3-operator-fix")
sys.path[:0] = [REPO + "/src"]
from opdesk import live_ai, world_agents
db = sqlite3.connect(f"file:{os.path.expanduser('~/opdesk-live/final1/operator.db')}?mode=ro", uri=True)
brain = live_ai.default_brain()
out = {"rule": {}, "mails": []}
rule = json.loads(db.execute("SELECT payload_json FROM inbox WHERE event_id='MW-15'").fetchone()[0])["new_rule"]
t0 = time.monotonic()
eff = brain.rule_effect(rule, list(world_agents.HOLDABLE))
kinds = sorted(set(eff["affected"])) if eff and not eff.get("uncertain") else list(world_agents.HOLDABLE)
cond = brain.rule_condition(rule, kinds)
out["rule"] = {"event": "MW-15", "rule": rule, "effect": eff, "condition": cond, "seconds": round(time.monotonic() - t0, 1)}
for eid, p in db.execute("SELECT event_id, payload_json FROM inbox WHERE kind='mail.received' ORDER BY rowid"):
    p = json.loads(p)
    t0 = time.monotonic()
    intent = brain.pilot_order_intent(p.get("subject") or "", p.get("body") or "")
    meet = brain.meeting_qualification(p.get("subject") or "", p.get("body") or "")
    out["mails"].append({"event": eid, "from": p.get("from_person"), "subject": p.get("subject"),
                         "pilot_order_intent": intent, "meeting_qualification": meet,
                         "seconds": round(time.monotonic() - t0, 1)})
print(json.dumps(out, indent=1, ensure_ascii=False))
