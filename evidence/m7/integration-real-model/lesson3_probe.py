"""Lesson 3 probe (26 Dec): the real model (Codex CLI, then the free route) reads three owner answers to Q11 with the
written rules of practice run 01a2b266 (read from its local record). Local only; nothing is sent to Sim Hours."""
import json, os, sqlite3, sys, time
REPO = os.path.expanduser("~/trp2-week3-operator-int")
sys.path[:0] = [REPO + "/src"]
from opdesk import live_ai, world_agents
db = sqlite3.connect(f"file:{os.path.expanduser('~/opdesk-live/agents4/operator.db')}?mode=ro", uri=True)
pages = json.loads(db.execute("SELECT value_json FROM live_facts WHERE key='pages'").fetchone()[0])
written = json.dumps({k: pages[k] for k in ("written-rules", "owner-brief") if k in pages}, ensure_ascii=False)
practice = db.execute("SELECT body FROM inquiry_answers WHERE question_id='Q11'").fetchone()
practice = practice[0] if practice else None
answers = {"practice run 15:49 (real)": practice, "restates": "Follow the written rules.",
           "new rule (constructed contrast)": "From now on every pilot order needs my written approval first."}
brain = live_ai.default_brain()
out = {}
for name, text in answers.items():
    t0 = time.monotonic()
    ans = brain.owner_answer_effect(world_agents.OWNER_RULES_Q, text, written, list(world_agents.HOLDABLE))
    out[name] = {"answer": text, "reading": ans, "holds": world_agents.answer_hold(ans)[0],
                 "seconds": round(time.monotonic() - t0, 1)}
print(json.dumps(out, indent=1, ensure_ascii=False))
