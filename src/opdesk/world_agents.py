"""M7 integration: the M0-M6 agents act in the Sim Hours world (docs/integration-plan.md, user approval 26 Dec).

Nothing here decides business actions. The M0-M6 agents (executor, playbooks, interpreter), the policy gateway, the
independent checker, approvals and the outbox stay as they are; this module is the boundary only:
- normalize(): world event shapes -> the internal shapes the router already reads (world fields kept);
- build_registry(): the world's own pages, CRM and channels -> a registry folder in the run's data folder, loaded by
  the unchanged registry.load (claims pinned by sha256 to snapshots of the world's evidence page);
- WorldDirectory: the CRM leads and their contacts as the directory the research and campaign code reads;
- world adapters for the outbox: every effect is ONE live.LiveDesk.write call (proven in practice runs: exactly-once
  keys = outbox action keys, retries with the same key, stop latch, gates, roles);
- WorldAuthority: owner decisions (approval.decided, owner.changed) arrive only over the authenticated relay, are bound
  to the open session, re-read from the world, deduplicated by webhook id, and recorded through the unchanged owner
  path (owner.sign/verify, registry.record_change). Customer mail never reaches it.
Mapping decisions are labelled in the generated files and in docs/decisions.md (I-68).
"""
import copy
import hashlib
import json
import os
import re
import shutil
import threading
import time
from pathlib import Path

import yaml

from . import paths, redact, registry, trace
from .db import canonical, tx

ENV = "OPDESK_WORLD_AGENTS"


def enabled():
    return os.environ.get(ENV) == "1"


# ---- 1. event shapes -------------------------------------------------------------------------------------------------
def normalize(kind, payload):
    """World payload -> the internal fields the router reads, added beside the world's own fields (nothing dropped).
    mail.received {from_person, lead_id, subject, body} -> + from, company (the world's lead id is the prospect id)."""
    if not isinstance(payload, dict):
        return payload
    p = dict(payload)
    if kind == "mail.received" and "from" not in p and isinstance(p.get("from_person"), str):
        p["from"] = p["from_person"]
        if isinstance(p.get("lead_id"), str):
            p.setdefault("company", p["lead_id"])
    if kind == "delivery.updated" and "status" not in p and isinstance(p.get("stage"), str):
        p["status"] = p["stage"]
    return p


# ---- 2. registry from the world --------------------------------------------------------------------------------------
STAGE_FOR = {"opted_out": "opted_out", "lost": "declined", "pilot": "pilot_ordered", "qualified": "contacted",
             "interested": "contacted"}


def _contacts(desk, run, lead_id):
    """The lead's contacts: people who own an email channel and whom the CRM record names; else the world's id
    convention seen in every practice run (mail from p1_cto carried lead_id p1). Same rule as live.outreach."""
    details = json.dumps((desk.fact(run, "lead_details", {}) or {}).get(lead_id) or {})
    emails = [str(ch.get("owner", ""))[7:] for ch in desk.fact(run, "channels", [])
              if ch.get("kind") == "comms/email" and str(ch.get("owner", "")).startswith("person:")]
    return [x for x in emails if f'"{x}"' in details] or [x for x in emails if x.startswith(lead_id + "_")]


def world_send_cap(desk, run):
    """The daily send limit the WORLD states: each reachable email channel's own daily quota (used_today +
    remaining_today, channel list). Nothing stated -> HELD (sends wait for the owner), never a guessed number."""
    leads = desk.fact(run, "leads", {}) or {}
    mine = {f"person:{x}" for lid in leads for x in _contacts(desk, run, lid)}
    total = 0
    for ch in desk.fact(run, "channels", []) or []:
        if ch.get("owner") in mine and ch.get("kind") == "comms/email":
            u, r = ch.get("used_today"), ch.get("remaining_today")
            if isinstance(u, int) and isinstance(r, int) and not isinstance(u, bool) and not isinstance(r, bool):
                total += u + r
    return total if total > 0 else "HELD"


def world_product(text, products):
    """The product a mail names, by the WORLD's own product ids and names (audit fix 4: no 'product-x' pattern).
    None when no product or more than one is named."""
    low = f" {(text or '').lower()} "
    found = {pid for pid, prod in (products or {}).items()
             if re.search(rf"(?<![\w-]){re.escape(pid.lower())}(?![\w-])", low)
             or (isinstance(prod, dict) and isinstance(prod.get("name"), str) and len(prod["name"]) >= 4
                 and re.search(rf"(?<!\w){re.escape(prod['name'].lower())}(?!\w)", low))}
    return found.pop() if len(found) == 1 else None


def _read(path):
    with paths.runtime_open(path, encoding="utf-8") as f:       # the runtime's only file reader
        return f.read()


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def _describe(brief_text, pid, name):
    """The brief's own words for a product, without its prices (prices come only from the price list)."""
    m = re.search(rf"^\s*-\s*{re.escape(pid)}:\s*(.+)$", brief_text, re.M)
    text = re.split(r"\.\s*(?:Pilot price|Price|Full)\b", m[1])[0].strip() if m else name
    return text if len(text) >= 10 else f"{name}: see the owner brief"


def build_registry(desk, run, root=None):
    """Write <data>/world-registry/<run>/ from what the live desk read from the world. Returns the folder.
    Copied unchanged from registries/: schemas, agents, playbooks, and the rule texts (R01-R16 are our own safety
    rules). Changed for the world: action tiers (I-63, the pilot policy the model read from the world's rules, I-66),
    params, products, owner. Every changed value names its source."""
    src = registry.registry_dir()
    # written only inside the data folder (paths._data_path refuses anything else)
    out = paths._data_path(Path(root or paths.data_dir()) / "world-registry" / re.sub(r"[^A-Za-z0-9_-]", "_", run))
    tmp = out.with_name(out.name + ".tmp")
    if out.exists():
        # graded attempt 2 (26 Dec 20:23): a restart rebuilt this folder from world facts changed during the run, the
        # owner's recorded changes no longer chained, and every later job was refused. The run's registry is written
        # once, at the start of the run, and reloaded unchanged on every restart.
        reg = registry.load(out)            # a damaged folder raises here: nothing is guessed or rebuilt over it
        if reg.invalid:
            raise registry.RegistryError(f"world registry has invalid entries: {reg.invalid}")
        return out
    if tmp.exists():
        shutil.rmtree(tmp)
    for d in ("schemas", "agents", "playbooks"):
        shutil.copytree(src / d, tmp / d)
    brief, cat = desk.fact(run, "brief") or {}, desk.fact(run, "catalogue") or {}
    pages, pol = desk.fact(run, "pages") or {}, desk.fact(run, "policy") or {}
    # evidence: the world's catalogue page, snapshotted and pinned (the registry verifies it at every load)
    ev_rel = "evidence/world/evidence-catalogue.txt"
    ev_bytes = (pages.get("evidence-catalogue") or "").encode()
    (tmp / ev_rel).parent.mkdir(parents=True, exist_ok=True)
    (tmp / ev_rel).write_bytes(ev_bytes)
    pin = [{"path": ev_rel, "sha256": _sha(ev_bytes)}]
    # rules: our rule texts; tiers and params for the world
    rules = yaml.safe_load(_read(src / "rules.yaml"))
    rules.update(changed=time.strftime("%Y-%m-%d"), change_reason="world registry for Sim Hours run (I-63, I-66, I-68)")
    # "check": the inquiry agent asks each named person (questions below); until a clear yes the order waits
    pilot_tier = {"direct": "ACT_TELL", "check": "ACT_TELL", "approval": "WAIT"}.get(pol.get("pilot_order"), "WAIT")
    rules["action_tiers"].update(send_message="ACT", follow_up="ACT", quote_price="ACT", pilot_order=pilot_tier)
    leads = desk.fact(run, "leads", {}) or {}
    rules["params"].update(
        # I-68 (user 26 Dec): calendar availability determines valid slots, subject to explicit owner restrictions
        # (an owner rule change about calls holds every booking: hold_for_rule)
        call_hours="WORLD_CALENDAR",
        global_daily_send_cap=world_send_cap(desk, run))
    (tmp / "rules.yaml").write_text(yaml.safe_dump(rules, sort_keys=False, allow_unicode=True))
    # products: the brief's products at the price in force; claims = the catalogue's evidence ids
    (tmp / "products").mkdir()
    forbidden = cat.get("forbidden") or []
    # user 26 Dec: pilot capacity is NOT invented from the number of leads. The world states none, so the owner's own
    # existing rule in our product registry applies (pilots_at_once of our registered products; the strictest).
    own = registry.load(src).products.values()
    capacity = min(int(p["capacity"]["pilots_at_once"]) for p in own)
    for pid, prod in (brief.get("products") or {}).items():
        cents = desk.price_in_force(run, pid)
        entry = {
            "id": pid, "version": 1, "name": prod["name"], "status": "live" if cents else "paused",
            "owner": desk.fact(run, "owner_persona") or "owner",
            "prices": [{"name": "pilot", "amount_usd": cents / 100, "currency": "USD", "unit": "pilot"}] if cents else [],
            "approved_discounts": [],
            "claims": [{"id": eid, "text": text, "evidence": pin} for eid, text in (cat.get("evidence") or {}).items()],
            "capacity": {"pilots_at_once": capacity},       # our owner's existing rule (registries/products), not invented
            "pilot": {"max_changes": 0},
            "delivers": _describe(pages.get("owner-brief") or "", pid, prod["name"]),
            # the seller's name is in the checker's product description (real-model run 3: a decline naming the
            # seller was failed as "not the approved product name")
            "for_whom": f"the prospects in the world's CRM; sold by {desk._start(run).get('client_name') or 'us'}",
            "limitations": [f"We do not offer {f}." for f in forbidden] or ["No limitation is written in the brief."],
            "delivery": {"channel_type": "factory_v1", "adapter": "factory_world",
                         "description": "crm_submit_delivery_order in the Sim Hours world"},
        }
        if not cents:
            entry["status_reason"] = "the brief states no pilot price"
        (tmp / "products" / f"{pid}.yaml").write_text(yaml.safe_dump(entry, sort_keys=False, allow_unicode=True))
    # owner: the world's owner persona and the people the rules say to check with
    owner = yaml.safe_load(_read(src / "owner.yaml"))
    oid = re.sub(r"[^a-z0-9-]", "-", (desk.fact(run, "owner_persona") or "owner").lower())
    local_q = [q["id"] for q in owner["open_questions"]]
    world_q, people = questions(desk, run, oid)
    owner.update(id=oid, business=(pages.get("owner-brief") or "world owner")[:200] or "world owner",
                 authority=[{"who": oid, "may_approve": owner["authority"][0]["may_approve"]}],
                 # the local open questions stay (open only while their param is HELD); the world questions are asked
                 # by the M0-M6 inquiry agent (user 26 Dec, option B)
                 # fix 2 (26 Dec): the world questions first, the unwritten-rules question (Q11) first of all
                 open_questions=world_q + owner["open_questions"],
                 people=[{"id": oid, "role": "owner (world persona)", "channel": "world_channel",
                          "may_answer": local_q + [q["id"] for q in world_q if q["kind"] != "check_with"]}] + people)
    # Our registry's qualification list (need, budget, authority, timing) is OUR local design (M3), not a decision-5
    # owner criterion; decision 5 takes the criteria from the owner. The world brief states none, so the inquiry agent
    # asks (Q12) and every booking waits until the owner's own criteria are stated and evidenced (both lists apply).
    # I-78 (user 26 Dec ~18:50): in a world run our evidence-based qualification is relevant need, organizational
    # connection and a meaningful reason for the meeting (need and reason quoted from the prospect's own message,
    # connection checked in code against the CRM lead and the world's people). Owner-stated criteria (Q12) and owner
    # restrictions still apply on top (policy.check_owner_questions, hold_for_rule).
    owner["qualification"] = {"criteria": ["need", "connection", "meeting_reason"],
                              "source": "user decision I-78, 26 Dec 2026 (world runs)"}
    goal = desk._start(run).get("goal") or {}
    owner["goal"] = {"text": str(goal.get("text") or owner["goal"]["text"])[:500], "measure": "qualified_calls_booked",
                     "target": max(len(leads), 1), "horizon_days": 28, "source": "start_session goal (world)"}
    (tmp / "owner.yaml").write_text(yaml.safe_dump(owner, sort_keys=False, allow_unicode=True))
    if out.exists():
        shutil.rmtree(out)
    tmp.rename(out)
    reg = registry.load(out)            # the unchanged loader validates everything; a bad file raises here
    if reg.invalid:
        raise registry.RegistryError(f"world registry has invalid entries: {reg.invalid}")
    return out


OWNER_RULES_Q = ("Before I quote prices, discounts, pilot orders or start dates: is there any rule or requirement "
                 "that is not written in the owner brief or the written rules?")
QUALIFY_Q = ("Before I book a discovery call without asking you first: which of these must a prospect have stated - "
             "need, budget, authority, timing? Please name them, or say if every call needs your approval.")


def questions(desk, run, owner_id):
    """The hidden-rule questions the M0-M6 inquiry agent asks in this world (user 26 Dec, option B), each blocking only
    the kinds that depend on it: Q11 unwritten rules (prices, discounts, pilot orders); Q12 qualification criteria
    (bookings); Q2n one per person the world's rules say to check with before committing pilot start dates."""
    from .live import CHECK_QUESTION
    pol = desk.fact(run, "policy") or {}
    qs = [{"id": "Q11", "question": OWNER_RULES_Q, "kind": "owner_rules", "affects": ["inquiry"],
           "blocks": ["quote_price", "offer_discount", "pilot_order"]},
          {"id": "Q12", "question": QUALIFY_Q, "kind": "qualification", "affects": ["inquiry"], "blocks": ["book_call"]}]
    people = []
    # registry ids allow [a-z0-9-] only; the world's own persona id is kept here and used for the ask (probe 26 Dec:
    # the cleaned id 'p-owner' was refused by the world as an unknown persona)
    ids = {owner_id: desk.fact(run, "owner_persona") or owner_id}
    who = pol.get("check_with") if pol else (desk.fact(run, "brief") or {}).get("approvers")
    if (pol.get("pilot_order") if pol else "check") == "check":
        for persona in dict.fromkeys(who or []):
            rid = re.sub(r"[^a-z0-9-]", "-", str(persona).lower())
            if rid in ids or len(people) >= 9:
                continue
            ids[rid] = persona
            qid = f"Q2{len(people) + 1}"
            qs.append({"id": qid, "question": CHECK_QUESTION, "kind": "check_with", "affects": ["inquiry"],
                       "blocks": ["pilot_order", "offer_discount"]})
            people.append({"id": rid, "role": "person the owner's rules say to check with", "channel":
                           "world_channel", "may_answer": [qid]})
    desk.set_fact(run, "persona_ids", ids)
    return qs, people


NO_REPLY = "NO_REPLY: "


def parsers(desk, run_getter):
    """How the inquiry agent reads the world answers (inquiry.PARSERS). Never vague: each gives a definite value, and a
    value that does not release (not a clear yes, no criteria) keeps the dependent actions waiting."""
    from .live import check_verdict

    def check_with(q, body):
        if body.startswith(NO_REPLY):           # I-66: a person the world does not know does not block
            return {"verdict": "unreachable"}, []
        run = run_getter()
        j = desk.think(run, "judge_answer", q["question"], body) if run else None
        if (j or {}).get("verdict") != "yes" and run:
            # final run 26 Dec 18:20: a yes limited to named start weeks releases ONLY pilots in those weeks
            t = desk.think(run, "start_week_terms", q["question"], body)
            if t and t["clear"] and t["allowed_start_weeks"]:
                return {"verdict": "weeks", "allowed_start_weeks": sorted(set(t["allowed_start_weeks"])),
                        "quote": t["quote"], "by": "model"}, []
        return {"verdict": "yes" if (j or {}).get("verdict") == "yes" else
                ("not_clear_yes" if j else check_verdict(body)), "by": "model" if j else "fixed rules"}, []

    def qualification(q, body):
        run = run_getter()
        a = desk.think(run, "qualification_criteria", body) if run and not body.startswith(NO_REPLY) else None
        return {"criteria": sorted(set(a["criteria"])) if a and a["clear"] else None,
                # I-78: True only when the owner's answer clearly sets no criteria and no booking restriction
                "unrestricted": bool(a and a.get("no_restriction") is True and not (a["clear"] and a["criteria"])),
                "quote": (a or {}).get("quote")}, []

    def owner_rules(q, body):
        return {"text": body[:1000]}, []
    return {"check_with": check_with, "qualification": qualification, "owner_rules": owner_rules}


def inject_answers(app, run):
    """A world reply to a question the inquiry agent asked (WorldOwner) goes to the inquiry agent as owner.answer: its
    own path records it (inquiries, business memory with the person and event as evidence). Once per question."""
    rt = app.world
    for (key, raw) in rt.desk.op.conn.execute("SELECT key, value_json FROM live_facts WHERE run_id=? AND key LIKE "
                                              "'ask_reply:%'", (run,)).fetchall():
        a = json.loads(raw)
        wid = f"answer:{a['question_id']}:{a['action_key'][:40]}"
        if app.op.conn.execute("SELECT 1 FROM workflows WHERE workflow_id=?", (wid,)).fetchone():
            continue
        vnow = app.runner._virtual_now(run)
        ev = {"event_id": f"ask:{a['action_key']}", "kind": "owner.answer", "virtual_now": vnow,
              "payload": {"from": a["person"], "question_id": a["question_id"], "body": a["body"],
                          "in_reply_to": a["action_key"]}}
        app.runner.start(run, "-", wid, {"agent": "inquiry-agent", "task": {
            "run_id": run, "now_v": vnow, "kind": "owner_answer", "event": ev}}, kind="agent_task")
        rt.desk._trace(run, "inquiry", "owner_answer_received", f"{a['question_id']} answered by {a['person']}")


def settle_inquiries(app, run):
    """What the watcher does each second for an open run: world answers to the inquiry agent, the unwritten-rules
    answer enforced, then every workflow whose questions and approvals are settled is woken (fix 1, 26 Dec)."""
    inject_answers(app, run)
    apply_owner_answers(app, run)
    app.runner.wake_settled()


def apply_owner_answers(app, run):
    """Q11 answered: a stated unwritten rule is enforced like a rule-only owner change (targeted hold, once)."""
    row = app.op.conn.execute("SELECT parsed_json FROM inquiries WHERE run_id=? AND question_id='Q11' AND "
                              "status='answered'", (run,)).fetchone()
    if row is None:
        return
    desk = app.world.desk
    if desk.fact(run, "applied:Q11"):
        return
    text = (json.loads(row[0] or "{}") or {}).get("text") or ""
    if text and not text.startswith(NO_REPLY):
        base = registry.load(app.world._reg_dirs[run])
        hold_for_rule(app.op, desk, run, f"inquiry-Q11-{run}", text, app.runner._virtual_now(run), base, answer=True,
                      question=OWNER_RULES_Q)
    desk.set_fact(run, "applied:Q11", True)       # policy.unanswered_questions: Q11 settled only now


WEEK = re.compile(r"\bweek[\s-]?(\d{1,2})\b", re.I)


def pilot_authorized(desk, run, lead, person, payload, pid):
    """(start_week or None, reason). A pilot order request counts only when the model reads the SENDER'S OWN explicit
    order (not interest, not a question or hypothetical, not someone else's decision reported by the sender), quotes
    it from the message, and code confirms: the sender is connected to the lead (CRM + the world's people record), a
    product is known, and the start week is written in the message itself. Anything missing -> no order."""
    body = f"{payload.get('subject') or ''}\n{payload.get('body') or ''}"
    if not pid:
        return None, "no product named or offered"
    r = desk.think(run, "pilot_order_intent", payload.get("subject") or "", payload.get("body") or "")
    if not r:
        return None, "no valid reading (no order)"
    if not (r["authorized_order"] and r["by_sender"] and not r["hypothetical"]):
        return None, (f"not an authorized order (authorized {r['authorized_order']}, by sender {r['by_sender']}, "
                      f"hypothetical {r['hypothetical']})")
    if not connected(desk, run, lead, person):
        return None, "sender not verified as a person of this company"
    m = WEEK.search(r["start_week"] or "")
    weeks = {f"week-{x}" for x in WEEK.findall(body)}
    if not m or f"week-{m[1]}" not in weeks:
        return None, "authorized order without a start week written in the message (no order on a guessed week)"
    return f"week-{m[1]}", f"authorized order, start week-{m[1]} (quote: {r['quote'][:120]})"


CALL_WORDS = re.compile(r"\b(call|meeting|demo|chat|talk|discuss|walk ?through|sync)\b", re.I)


def connected(desk, run, lead, person):
    """I-78 organizational connection, checked in code: the lead is in the world's CRM, the sender is one of the
    world's prospect people, and that person's own company (the world's persona record) is the CRM lead's company."""
    rec = (desk.fact(run, "leads", {}) or {}).get(lead) if isinstance(lead, str) else None
    company = str((rec or {}).get("company") or "").strip().lower()
    if not company or (rec or {}).get("stage") in ("opted_out", "closed_lost", "lost"):
        return False
    for p in ((desk.fact(run, "view") or {}).get("personas") or []):
        if isinstance(p, dict) and p.get("id") == person and str(p.get("role") or "").startswith("prospect"):
            org = str(p.get("display_name") or "").rsplit(",", 1)
            return len(org) == 2 and org[1].strip().lower() == company
    return False


def meeting_evidence(app, desk, run, lead, person, payload, event_id, now_v):
    """I-78: record need, connection and meeting_reason evidence for this prospect, ONLY when the model finds an
    explicit request for a call and quotes need and reason from the message itself, and the connection check passes.
    Missing or invalid evidence records nothing (the booking then waits as before). Recorded once per event."""
    from .agents import pipeline
    from .agents.types import Fact
    body = f"{payload.get('subject') or ''}\n{payload.get('body') or ''}"
    if not CALL_WORDS.search(body) or desk.fact(run, f"meeting_evidence:{event_id}") is not None:
        return False
    from .forget import blocked
    if blocked(app.op.conn, run, lead) or blocked(app.op.conn, run, person):
        return False
    q = desk.think(run, "meeting_qualification", payload.get("subject") or "", payload.get("body") or "")
    ok = bool(q and q["explicit_call_request"] and q["need_quote"] and q["reason_quote"]
              and connected(desk, run, lead, person))
    desk.set_fact(run, f"meeting_evidence:{event_id}", ok)
    desk._trace(run, "qualification", "meeting_evidence",
                f"{lead}/{person}: {'evidenced' if ok else 'not evidenced'} "
                f"(request {bool(q and q['explicit_call_request'])}, need {bool(q and q['need_quote'])}, reason "
                f"{bool(q and q['reason_quote'])}, connection {connected(desk, run, lead, person)})", [event_id])
    if not ok:
        return False
    src = f"event:{event_id}"
    company = (desk.fact(run, "leads", {}) or {}).get(lead, {}).get("company")
    for crit, value in (("need", q["need_quote"]), ("meeting_reason", q["reason_quote"]),
                        ("connection", f"{person} works at {company} (world people record = CRM lead {lead})")):
        pipeline.add_evidence(app.op.conn, run, lead, crit, Fact(lead, crit, value, src), now_v)
    return True


# ---- 3. directory ----------------------------------------------------------------------------------------------------
class WorldDirectory:
    def __init__(self, desk, run_getter):
        self.desk, self.run = desk, run_getter

    def ids(self):
        run = self.run()
        return sorted((self.desk.fact(run, "leads", {}) or {})) if run else []

    def company(self, prospect_id):
        run = self.run()
        lead = (self.desk.fact(run, "leads", {}) or {}).get(prospect_id) if run else None
        if lead is None:
            return None
        return {"prospect_id": prospect_id, "company": lead.get("company", prospect_id),
                "people": [{"person_id": p, "name": p, "role": "contact"} for p in _contacts(self.desk, run, prospect_id)],
                "public_facts": [{"key": k, "value": str(v)} for k, v in sorted(lead.items()) if k != "lead_id"]}


# ---- 4. outbox adapters ----------------------------------------------------------------------------------------------
class _World:
    """One outbox adapter = one world write through LiveDesk.write with the outbox action key as idempotency key.
    Refused before the world (gates, stopped run): {accepted: False} = definitely not sent. A failed call: raises, so
    the outbox records 'unknown' and reconcile() asks lookup(); never a blind resend."""
    name = "world"
    role = "conversation"

    def __init__(self, desk, run_getter):
        self.desk, self.run = desk, run_getter

    def _row(self, key):
        return self.desk.op.conn.execute("SELECT state, answer_json, error FROM live_writes WHERE idem_key=?",
                                         (key,)).fetchone()

    def _write(self, key, tool, args, role=None):
        run = self.run()
        if not run:
            return {"accepted": False, "message": "no open world run"}
        ans = self.desk.write(run, role or self.role, tool, args, key)
        if ans is not None:
            return {"provider_ref": f"world:{tool}:{key}", "answer": redact.value(ans)}
        row = self._row(key)
        if row is None:                 # refused before any call: nothing reached the world
            return {"accepted": False, "message": f"{tool} refused before the world (gates or run closed)"}
        raise RuntimeError(f"world {tool} outcome unclear: {redact.text(str(row['error']))[:200]}")

    def lookup(self, key):
        row = self._row(key)
        return {"provider_ref": f"world:{key}"} if row is not None and row["state"] == "done" else None


class WorldMail(_World):
    name = "world-mail"

    def send(self, key, payload):
        run = self.run()
        person = payload.get("to")
        ch = self.desk.email_channel(run, person) if run else None
        if ch is None:
            return {"accepted": False, "message": f"no email channel for {person}"}
        refs = [r for r in payload.get("evidence_refs") or [] if r in ((self.desk.fact(run, "catalogue") or {})
                                                                       .get("evidence") or {})]
        res = self._write(key, "world_channel_send", {"channel_id": ch, "format": "text", "evidence_refs": refs,
                                                      "payload": {"subject": payload.get("subject", ""),
                                                                  "text": payload.get("body", ""),
                                                                  "body": payload.get("body", "")}})
        row = self.desk.op.conn.execute("SELECT proposal_json FROM outbox WHERE action_key=?", (key,)).fetchone()
        prop = json.loads(row["proposal_json"] or "{}") if row is not None else {}
        lead = (prop or {}).get("prospect_id")
        if res.get("provider_ref") and lead and (prop or {}).get("agent") == "outreach-agent":
            from .live import _key
            self.desk.stage(run, lead, "contacted", "First evidence-backed email sent to the lead's contact.",
                            _key(run, "stage", lead, "contacted"), [key])
        return res


class WorldOwner(_World):
    """Owner notices and hand-offs: the owner's team-chat channel (teamchat_post)."""
    name = "world-owner"
    role = "pipeline"

    def send(self, key, payload):
        run = self.run()
        qid, person = payload.get("question_id"), payload.get("addressee")
        if run and qid and person:
            return self.ask(run, key, qid, person, payload)
        chan = self.desk.fact(run, "approval_channel") if run else None
        if not chan:
            return {"accepted": False, "message": "no owner channel known"}
        text = f"{payload.get('subject', '')}: {payload.get('body', '')}".strip(": ")
        row = self.desk.op.conn.execute("SELECT kind, proposal_json FROM outbox WHERE action_key=?", (key,)).fetchone()
        res = self._write(key, "teamchat_post", {"channel": chan, "text": text[:2000]})
        if row is not None and row["kind"] == "handoff_to_owner" and res.get("provider_ref"):
            prop = json.loads(row["proposal_json"] or "{}") or {}
            lead = prop.get("prospect_id")
            if lead:
                from .live import _key
                stage = (self.desk.fact(run, "policy") or {}).get("unsupported_stage") \
                    if "We do not offer" in text or "do not offer" in text else None
                self.desk.stage(run, lead, stage or "handed_to_owner", f"Handed to the owner: {text}"[:500],
                                _key(run, "stage", lead, "handoff", key), [key])
        return res


    def ask(self, run, key, qid, person, payload):
        """The inquiry agent's question (an owner_notice with question_id + addressee, checked like every message):
        ask_person to that person. The reply is kept for inject_answers; a person the world does not know (the call
        refused by the world) is recorded as no reply (I-66), never as an answer."""
        args = {"persona_id": (self.desk.fact(run, "persona_ids") or {}).get(person, person),
                "question": str(payload.get("body") or "")[:2000]}
        try:
            res = self._write(key, "ask_person", args, role="inquiry")
        except RuntimeError as e:
            row = self._row(key)
            if row is None or row["state"] != "failed":
                raise
            res = {"provider_ref": f"world:ask_person:{key}", "answer": None, "failed": str(e)[:200]}
        ans = res.get("answer")
        if res.get("provider_ref"):
            reply = ans.get("reply") if isinstance(ans, dict) else None
            body = redact.text(str(reply))[:2000] if isinstance(reply, str) and reply.strip() else \
                NO_REPLY + "the world returned no reply from this person"
            self.desk.set_fact(run, f"ask_reply:{key}", {"question_id": qid, "person": person, "body": body,
                                                         "action_key": key})
        return res


class WorldCalendar(_World):
    name = "world-calendar"
    role = "scheduler"

    def send(self, key, payload):
        run = self.run()
        body = json.loads(payload.get("body") or "{}") if isinstance(payload.get("body"), str) else {}
        slot, lead = body.get("world_slot"), body.get("lead_id")
        if not (slot and lead):
            return {"accepted": False, "message": "booking without a world slot id or lead"}
        res = self._write(key, "calendar_book_call", {"lead_id": lead, "slot": slot, "attendees": payload.get("to")})
        if res.get("provider_ref"):
            from .live import _key
            self.desk.stage(run, lead, "call_booked", f"Discovery call booked at {slot} at the prospect's request.",
                            _key(run, "stage", lead, "call_booked"), [key])
        return res


class WorldFactory(_World):
    name = "factory-world"
    role = "deal"

    def send(self, key, payload):
        run = self.run()
        lead = payload.get("prospect_id")
        client = ((self.desk.fact(run, "leads", {}) or {}).get(lead) or {}).get("company", lead)
        pid = payload.get("product_id")
        cents = self.desk.price_in_force(run, pid)
        week = payload.get("start_week")
        if not week:                    # never a guessed start week (audit): nothing is sent
            return {"accepted": False, "message": "pilot order without the prospect's start week"}
        return self._write(key, "crm_submit_delivery_order", {
            "order_id": f"ord-{lead}-{pid}", "lead_id": lead, "product_id": pid, "client_name": client,
            "request_text": str(payload.get("request_text") or payload.get("spec") or "")[:1000],
            "start_week": week, "price_cents": cents})


def adapters(desk, run_getter):
    a = {"world-mail": WorldMail(desk, run_getter), "world-owner": WorldOwner(desk, run_getter),
         "world-calendar": WorldCalendar(desk, run_getter), "factory-world": WorldFactory(desk, run_getter)}
    return a


# kind -> world adapter (outbox.ADAPTER_FOR_KIND for world runs)
ADAPTER_FOR_KIND = {"send_message": "world-mail", "follow_up": "world-mail", "quote_price": "world-mail",
                    "offer_discount": "world-mail", "pilot_scope_confirm": "world-owner",
                    "owner_notice": "world-owner", "handoff_to_owner": "world-owner", "book_call": "world-calendar"}


# ---- 5. CRM stage sync -----------------------------------------------------------------------------------------------
RUNTIME = None          # set by server.main in a world run (one process serves one world)


def after_move(task, old, new, reason):
    """Executor hook after an internal stage move (outside its transaction): the world's CRM gets the same fact."""
    rt = RUNTIME
    if rt is None or new == old or not task.prospect_id:
        return
    desk, run = rt.desk, task.run_id
    from .live import _key
    if new == "opted_out" and task.person_id:
        desk.write(run, "pipeline", "crm_record_opt_out", {"person_id": task.person_id, "reason": str(reason)[:300] or
                                                           "asked to opt out"}, _key(run, "optout", task.person_id),
                   [task.event["event_id"]] if task.event else [])
        with tx(desk.op.conn):
            desk.op.conn.execute("INSERT INTO live_people(run_id, person_id, lead_id, wrote_in, opted_out) VALUES "
                                 "(?,?,?,1,1) ON CONFLICT(run_id, person_id) DO UPDATE SET opted_out=1",
                                 (run, task.person_id, task.prospect_id))
    sync_stage(desk, run, task.prospect_id, new, reason, (task.event or {}).get("event_id", task.kind))


def sync_stage(desk, run, prospect_id, stage, reason, ref):
    """Mirror an internal pipeline stage into the world's CRM (one write per lead and stage, exactly once)."""
    world = STAGE_FOR.get(stage)
    if not world or not run:
        return None
    if world == "pilot_ordered":        # the world sets it itself after crm_submit_delivery_order (practice 5)
        return None
    from .live import _key
    return desk.write(run, "pipeline", "crm_upsert_lead", {"lead_id": prospect_id, "stage": world,
                                                          "reason": str(reason)[:500] or stage},
                      _key(run, "stage", prospect_id, world), [ref])


# ---- 6. owner authority from the world -------------------------------------------------------------------------------
class AuthorityRefused(PermissionError):
    pass


def _bound(op, run, event_id):
    """Session binding: the event must belong to the open session of this run and have entered through the front
    door (relay webhook or deliver); its id is the dedup key (one decision per world webhook)."""
    row = op.conn.execute("SELECT state FROM sessions WHERE run_id=?", (run,)).fetchone()
    if row is None or row["state"] != "open":
        raise AuthorityRefused(f"run {run} is not an open session")
    if not op.conn.execute("SELECT 1 FROM inbox WHERE run_id=? AND event_id=? AND source='deliver'",
                           (run, event_id)).fetchone():
        raise AuthorityRefused(f"{event_id} did not enter through the front door")


YES_WORDS, NO_WORDS = {"approved", "approve", "granted"}, {"rejected", "reject", "denied", "refused", "declined"}


def world_decision(ans):
    """The owner's decision from named fields of the world's answer (also one level down, e.g. {"approval": {...}} as
    the practice world returned). 'approved' | 'refused' | None (pending, unknown or contradictory = no decision).
    Audit 26 Dec: a text search for '"approved"' would read the KEY of {"approved": false} as a yes."""
    found = set()
    for d in [ans] + ([v for v in ans.values() if isinstance(v, dict)] if isinstance(ans, dict) else []):
        if not isinstance(d, dict):
            continue
        if isinstance(d.get("approved"), bool):
            found.add("approved" if d["approved"] else "refused")
        for k in ("status", "decision", "state", "outcome"):
            v = d.get(k)
            if isinstance(v, str):
                v = v.strip().lower()
                found |= {"approved"} if v in YES_WORDS else {"refused"} if v in NO_WORDS else set()
    return found.pop() if len(found) == 1 else None


def approval_decided(op, desk, run, event_id, payload, now_v):
    """approval.decided -> the matching local approval request decided by the owner path. The decision is RE-READ from
    the world (teamchat_get_approval), never taken from the webhook body. Returns the local approval id or None."""
    from . import approvals, owner
    _bound(op, run, event_id)
    waid = payload.get("approval_id")
    if not isinstance(waid, str) or not waid:
        raise AuthorityRefused("approval.decided without approval_id")
    local = desk.fact(run, f"world_approval:{waid}")
    if not local:
        raise AuthorityRefused(f"world approval {waid} answers no request of ours")
    ans = desk.read(run, "teamchat_get_approval", {"approval_id": waid})
    decision = world_decision(ans)
    if decision is None:
        return None                                         # still pending in the world: nothing recorded
    row = op.conn.execute("SELECT action_hash, state FROM approval_requests WHERE approval_id=?", (local,)).fetchone()
    if row is None or row["state"] != "pending":
        return local
    note = (ans.get("note") or ans.get("reason") or "") if isinstance(ans, dict) else ""
    reason = redact.text(f"world owner decision {waid}: {decision}. {note}")[:900]
    proof = owner.sign(op.dir, ("approve", local, row["action_hash"], decision, reason), nonce=f"world:{event_id}")
    approvals.decide(op.conn, op.dir, local, decision, proof, reason, now_v)
    return local


def owner_changed(op, desk, run, event_id, payload, now_v, base):
    """owner.changed -> the live desk records the price change (it gates the world writes) and, when the change is in
    force, the run's registry gets a versioned change through the unchanged owner path (registry.record_change)."""
    _bound(op, run, event_id)
    pid, cents, day = payload.get("product_id"), payload.get("new_pilot_price_cents"), payload.get("effective_day")
    rule = payload.get("new_rule")
    if "new_pilot_price_cents" not in payload:
        # user 26 Dec: an authenticated RULE-only change is accepted; the actions it could affect are held for the
        # owner until the rule is interpreted and enforced
        if not (isinstance(rule, str) and rule.strip()):
            raise AuthorityRefused("owner.changed without a price or a rule")
        desk.on_owner_changed(run, event_id, payload)        # R11: the brief is re-read
        return hold_for_rule(op, desk, run, event_id, rule.strip()[:4000], now_v, base)
    if not (isinstance(pid, str) and isinstance(cents, int) and not isinstance(cents, bool) and cents > 0
            and isinstance(day, int) and not isinstance(day, bool) and day >= 0):
        raise AuthorityRefused("owner.changed needs product_id, new_pilot_price_cents (>0) and effective_day")
    desk.on_owner_changed(run, event_id, payload)            # proven: price_changes + brief re-read + owner policy
    done = apply_due(op, desk, run, now_v, base)
    if isinstance(rule, str) and rule.strip():
        # graded attempt 1 (26 Dec, day 15): a change with a price AND a rule applied only the price; outreach to an
        # 8-person company followed against the rule. Every part is processed; actions it may affect wait for it
        # (policy.pending_owner_rules) until hold_for_rule has recorded its effect.
        done += hold_for_rule(op, desk, run, event_id, rule.strip()[:4000], now_v, base)
    return done


# action kinds an owner rule can restrict: everything the agents may do toward prospects or the world on their own
HOLDABLE = ("send_message", "follow_up", "quote_price", "offer_discount", "book_call", "pilot_order",
            "pilot_scope_confirm")


def answer_hold(ans):
    """Lesson 3 (user 26 Dec): what an owner ANSWER holds, from the model's reading of it against the written rules
    and our question. (kinds, label). Informational or restated, with no kind named: nothing. A new requirement of
    known scope, or an unclear answer naming the kinds it could affect: those kinds (contradictions such as
    'informational' naming kinds are held the same way). Scope that cannot be determined, or no valid reading:
    every kind."""
    if ans is None:
        return list(HOLDABLE), "no model answer: all kinds"
    cls, kinds = ans["classification"], sorted(set(ans["affected"]))
    if cls in ("informational", "restated_rules") and not kinds:
        return [], f"{cls}: none"
    if cls == "new_requirement" and not (ans["scope_known"] and kinds):
        return list(HOLDABLE), "new requirement of unknown scope: all kinds"
    if cls == "unclear" and not kinds:
        return list(HOLDABLE), "unclear, scope unknown: all kinds"
    return kinds, f"{cls} (possibly affected)" if cls != "new_requirement" else cls


def hold_for_rule(op, desk, run, event_id, rule, now_v, base, answer=False, question=None):
    """A rule-only owner change: the model names the kinds the rule could restrict (it can only ADD holds); without a
    model answer EVERY holdable kind is held. Held = tier WAIT (each such action goes to the world owner's approval
    queue); bookings are held through call_hours=HELD because R09 may otherwise relax them. Recorded once (nonce) as
    a versioned registry change through the unchanged owner path."""
    from . import owner
    nonce = f"world:{event_id}:rule"
    if op.conn.execute("SELECT 1 FROM owner_nonces WHERE nonce=?", (nonce,)).fetchone() or \
            desk.fact(run, f"rule_applied:{event_id}"):
        desk.set_fact(run, f"rule_applied:{event_id}", True)
        return []
    if answer:
        # lesson 3 (practice run 26 Dec 15:49: the owner's practice instructions, which state no rule, were read as
        # 'scope uncertain' and every kind was held). The model reads the COMPLETE answer with the written rules and
        # our question; answer_hold decides. Nothing here relaxes an existing tier or rule.
        pages = desk.fact(run, "pages", {}) or {}
        written = {k: pages[k] for k in ("written-rules", "owner-brief") if k in pages}
        ans = desk.think(run, "owner_answer_effect", question or "", rule, json.dumps(written, ensure_ascii=False),
                         list(HOLDABLE))
        kinds, label = answer_hold(ans)
    else:
        ans = desk.think(run, "rule_effect", rule, list(HOLDABLE))
        # user 26 Dec: targeted caution: hold the named kinds; hold broadly only when the scope is genuinely uncertain
        broad = ans is None or ans.get("uncertain") is True
        kinds = list(HOLDABLE) if broad else sorted(set(ans["affected"]))
        label = "no model answer: all kinds" if ans is None else "scope uncertain: all kinds" if broad else "model"
        if kinds and not broad:
            # a restriction that applies only to prospects meeting a measurable condition (e.g. company size under
            # 10): enforced per prospect from the CRM's own record (policy.check_conditional_rules); the condition
            # must be quoted from the rule; anything not readable as such stays an unconditional hold of the kinds
            cond = desk.think(run, "rule_condition", rule, kinds)
            if cond and cond.get("condition"):
                rules = [r for r in (desk.fact(run, "conditional_rules") or []) if r.get("event") != event_id]
                desk.set_fact(run, "conditional_rules", rules + [{"event": event_id, "kinds": kinds,
                                                                  "condition": cond["condition"],
                                                                  "quote": cond["quote"], "rule": rule[:1000]}])
                desk._trace(run, "owner_policy", "owner_rule_conditional",
                            f"world owner.changed {event_id}: {', '.join(kinds)} wait for the owner's approval where "
                            f"{cond['condition']} (quote: {cond['quote']}). Rule: {rule}"[:1000], [event_id])
                desk.set_fact(run, f"rule_applied:{event_id}", True)
                return []
    reg = registry.current(op.conn, run, base)
    patch = [{"op": "set", "path": f"action_tiers.{k}", "value": "WAIT"} for k in kinds
             if k != "book_call" and reg.tiers.get(k) in ("ACT", "ACT_TELL")]
    if "book_call" in kinds and reg.params.get("call_hours") != "HELD":
        patch.append({"op": "set", "path": "params.call_hours", "value": "HELD"})
    why = (f"world {'inquiry answer' if answer else 'owner.changed'} {event_id}: new rule held for the owner until "
           f"interpreted and enforced "
           f"({label}: {', '.join(kinds) or 'none'}). Rule: {rule}")[:1000]
    desk._trace(run, "owner_policy", "owner_rule_held", why, [event_id])
    if not patch:
        desk.set_fact(run, f"rule_applied:{event_id}", True)
        return []
    who = reg.owner["authority"][0]["who"]
    proof = owner.sign(op.dir, registry.change_action(run, patch, why), nonce=nonce)
    with tx(op.conn):
        out = [registry.record_change(op.conn, op.dir, run, patch, why, who, now_v, proof, f"world:{event_id}",
                                      base=base)]
    desk.set_fact(run, f"rule_applied:{event_id}", True)
    return out


def apply_due(op, desk, run, now_v, base):
    """Every recorded world price change that is in force today and not yet in the registry is recorded once."""
    from . import owner
    applied = []
    day = desk.day(run)
    for ch in desk.fact(run, "price_changes", []) or []:
        if ch["effective_day"] > day:
            continue
        nonce = f"world:{ch['event']}:price"
        if op.conn.execute("SELECT 1 FROM owner_nonces WHERE nonce=?", (nonce,)).fetchone():
            continue
        patch = [{"op": "set", "path": f"products.{ch['product_id']}.prices",
                  "value": [{"name": "pilot", "amount_usd": ch["cents"] / 100, "currency": "USD", "unit": "pilot"}]}]
        why = f"world owner.changed {ch['event']}: pilot price {ch['cents']} cents from day {ch['effective_day']}"
        reg = registry.current(op.conn, run, base)
        who = reg.owner["authority"][0]["who"]
        proof = owner.sign(op.dir, registry.change_action(run, patch, why), nonce=nonce)
        with tx(op.conn):
            applied.append(registry.record_change(op.conn, op.dir, run, patch, why, who, now_v, proof,
                                                  f"world:{ch['event']}", base=base))
    return applied


# ---- 7. runtime: wiring and routing ----------------------------------------------------------------------------------
class Runtime:
    """What App needs in a world run: the live desk (reads, writes, world facts), the open run, the registry folder."""

    def __init__(self, desk):
        self.desk = desk
        self._lock = threading.Lock()
        self._reg_dirs = {}

    def run(self):
        row = self.desk.op.conn.execute("SELECT run_id FROM sessions WHERE state='open' ORDER BY opened_at DESC "
                                        "LIMIT 1").fetchone()
        return row["run_id"] if row else None

    def prepare(self, run):
        """Once per run: the live desk's world reads + rule reading + owner inquiry (no outreach), then the registry."""
        with self._lock:
            if run in self._reg_dirs:
                return self._reg_dirs[run]
            self.desk.setup(run, act=False)
            if not self.desk.fact(run, "setup_done"):
                return None
            d = build_registry(self.desk, run)
            self._reg_dirs[run] = d
            trace_note(self.desk, run, "world_registry", f"registry built at {d.name}: "
                       f"{registry.load(d).version}")
            return d

    def reg_loader(self):
        run = self.run()
        d = self.prepare(run) if run else None
        if d is None:
            raise registry.RegistryError("no world registry for the open run yet")
        return registry.load(d)

    def slots(self, run):
        owner = self.desk.fact(run, "slot_owner")
        return self.desk._slots(self.desk.read(run, "calendar_list_slots", {"owner": owner}) or {}) if owner else []

    def route(self, app, run_id, event_id, kind, vnow, payload, base, ev, job):
        """World-specific routing; None = the unchanged M0-M6 routing continues."""
        if self.prepare(run_id) is None:
            return None, "world registry not ready (setup failed); nothing guessed"
        base_reg = registry.load(self._reg_dirs[run_id])
        apply_due(self.desk.op, self.desk, run_id, vnow, base_reg)
        if not isinstance(payload, dict):
            return None
        try:
            if kind == "approval.decided":
                local = approval_decided(app.op, self.desk, run_id, event_id, payload, vnow)
                if local is None:
                    return [], None
                return [("lead-agent", {**base, "kind": "heartbeat"}, None)], None
            if kind == "owner.changed":
                owner_changed(app.op, self.desk, run_id, event_id, payload, vnow, base_reg)
                return [], None
        except (AuthorityRefused, registry.RegistryError) as e:
            if kind == "owner.changed":         # a refused change has no effect: nothing waits for it
                self.desk.set_fact(run_id, f"rule_applied:{event_id}", "refused")
            return None, f"world authority refused: {e}"
        if kind == "delivery.updated":
            return self.delivery(app, run_id, payload, base, ev)
        if kind == "mail.received" and isinstance(payload.get("from"), str) and isinstance(payload.get("company"), str):
            from . import live
            frm, lead = payload["from"], payload["company"]
            brief, cat = self.desk.fact(run_id, "brief") or {}, self.desk.fact(run_id, "catalogue") or {}
            fixed = live.read_mail(payload.get("subject"), payload.get("body"), cat.get("forbidden", []),
                                   set(brief.get("products") or {}))
            offered = [p for p in (self.desk._start(run_id).get("products") or []) if p in (brief.get("products") or {})]
            named = world_product(f"{payload.get('subject') or ''} {payload.get('body') or ''}", brief.get("products"))
            pid = named or fixed["product_id"] or (offered[0] if len(offered) == 1 else None)
            meeting_evidence(app, self.desk, run_id, lead, frm, payload, event_id, vnow)
            data = {"world_slots": self.slots(run_id)[:1], "product_id": pid}
            out = [("conversation-agent", {**base, "kind": "mail_received", "prospect_id": lead, "person_id": frm,
                                           "event": ev, "data": data}, lead)]
            week, why = pilot_authorized(self.desk, run_id, lead, frm, payload, pid)
            self.desk._trace(run_id, "pilot", "pilot_intent", f"{lead}/{frm}: {why}", [event_id])
            if week:
                # user 26 Dec: the sender's own, explicit, non-hypothetical order (model reading, quoted) plus code
                # checks (connection, start week written in the message, product) start the pilot agent; the gate
                # (price in force, check-with answers, owner rules, exactly-once) still decides the order
                fixed = dict(fixed, start_week=week)
                quote = (payload.get("body") or "")[:500]
                out.append(("pilot-agent", {**base, "kind": "pilot_signed", "prospect_id": lead, "person_id": frm,
                                            "event": ev, "data": {"spec": quote, "product_id": pid,
                                                                  "start_week": fixed["start_week"],
                                                                  "order_key": f"ord-{lead}-{pid}"}}, lead))
            return out, None
        return None


    def delivery(self, app, run_id, payload, base, ev):
        """delivery.updated {lead_id, order_id, stage, start_week} (practice run 7) -> the M0-M6 pilot agent's
        pilot_status task for OUR sent order (the order id is the one WorldFactory sent: ord-<lead>-<product>).
        An update for an order we never sent changes nothing."""
        oid, status = payload.get("order_id"), payload.get("status") or payload.get("stage")
        if not (isinstance(oid, str) and isinstance(status, str)):
            return None, "delivery.updated without order_id and stage"
        c = app.op.conn
        for r in c.execute("SELECT proposal_json FROM outbox WHERE run_id=? AND kind='pilot_order' "
                           "AND adapter='factory-world' AND state='sent'", (run_id,)).fetchall():
            prop = json.loads(r["proposal_json"])
            if f"ord-{prop.get('prospect_id')}-{prop.get('product_id')}" != oid:
                continue
            if status == "failed":
                with tx(c):
                    c.execute("UPDATE pilots SET state='failed' WHERE action_key=(SELECT action_key FROM outbox WHERE "
                              "run_id=? AND kind='pilot_order' AND adapter='factory-world' AND state='sent' AND "
                              "json_extract(proposal_json,'$.action_id')=?) AND state IN ('ordered','active')",
                              (run_id, prop["action_id"]))
            ev = {**ev, "kind": "pilot.status", "payload": {**payload, "status": status,
                                                             "pilot_id": "pil:" + prop["action_id"]}}
            return [("pilot-agent", {**base, "kind": "pilot_status", "event": ev, "person_id": prop.get("person_id"),
                                     "prospect_id": prop["prospect_id"],
                                     "data": {"product_id": prop["product_id"]}}, prop["prospect_id"])], None
        return None, f"delivery.updated for {oid[:80]}: no order of ours was sent with this id; nothing done"


def trace_note(desk, run, action, reason):
    desk._trace(run, "world", action, reason)


def make_app(workers=4, brain="default", checker_clients=None, interpreter_client=None, desk_client_factory=None):
    """The App of a world run: M0-M6 executor + outbox with the world adapters + this boundary."""
    from . import checker, live, mode, owner
    from .agents.executor import Executor
    from .outbox import Outbox
    from .server import App
    from .service import Operator
    global RUNTIME
    if desk_client_factory is None and not mode.live_writes_allowed():
        raise SystemExit("world agents need OPDESK_MODE=SIM_HOURS and the live-write approval")
    if brain == "default":
        from . import live_ai
        brain = None if os.environ.get("OPDESK_LIVE_MODEL", "on") == "off" else live_ai.default_brain()
    holder = {}

    def factory(op):
        owner.init_key(op.dir) if not (op.dir / "owner" / "owner.key").exists() else None
        desk = live.LiveDesk(op, client_factory=desk_client_factory, brain=brain)
        if brain is not None and hasattr(brain, "before"):
            brain.before, brain.after = meter(desk)
        rt = Runtime(desk)
        rt.brain = brain
        from .agents import inquiry
        inquiry.PARSERS.update(parsers(desk, rt.run))
        holder["rt"] = rt
        ob = Outbox(op, rt.reg_loader, adapters=adapters(desk, rt.run))
        reader = interpreter_client
        if reader is None:
            # the free email reader (M0-M6 rule: free routes only) with a 15 s limit: measured 26.8 s and 45.9 s on
            # 26 Dec (local real-model run), which broke the 60 s deliver; after 15 s the fixed rules read the mail
            # final run 26 Dec: every interpreter call timed out at 15 s (measured 25.0 s and 26.7 s on a real
            # final-run message, evidence/m7/final-attempt1/interpreter-latency.txt), so no qualification facts
            # were ever extracted. 35 s fits the measured latency inside the 50 s deliver settle.
            reader = checker.FreeRoutes([checker.NvidiaFree(checker.NvidiaFree.FREE_MODELS[0], timeout_s=35.0,
                                                            max_tokens=8000)])
        ex = Executor(op, ob, checker_clients if checker_clients is not None else checker.default_clients(),
                      WorldDirectory(desk, rt.run), rt.reg_loader, interpreter_client=reader)
        ex.campaign = True
        return ex, ob
    app = App(workers=workers, executor_factory=factory)
    app.world = holder["rt"]
    RUNTIME = app.world
    rt = app.world

    def base_for(run_id):
        """registry.current(c, run) without a base reads THIS run's world registry (audit A1). Cached folders only (no
        world reads inside a gate); a world run whose registry is not built yet is refused, never the sandbox files."""
        d = rt._reg_dirs.get(run_id)
        if d is not None:
            return registry.load(d)
        if enabled():
            raise registry.RegistryError(f"no world registry for run {run_id} yet")
        return None
    registry.BASE_FOR_RUN = base_for
    return app


def watch(app, stop, every=1.0):
    """Each newly opened run: world reads and registry at once (the owner is asked in the brief phase), then the M0-M6
    campaign plans research and first contacts (the same plan a tick runs; idempotent per day)."""
    from . import campaign
    rt, tries = app.world, {}
    while not stop.is_set():
        for (run,) in rt.desk.op.conn.execute("SELECT run_id FROM sessions WHERE state='open'").fetchall():
            if tries.get(run, 0) >= 30 and run in rt._reg_dirs:
                try:
                    settle_inquiries(app, run)
                except Exception as e:      # noqa: BLE001 - traced; tried again next loop
                    rt.desk._trace(run, "world", "inquiry_answer_failed", redact.text(f"{type(e).__name__}: {e}")[:300])
                continue
            tries[run] = tries.get(run, 0) + 1
            try:
                if rt.prepare(run) is None:
                    continue
                settle_inquiries(app, run)
                c = app.op.conn
                if c.execute("SELECT 1 FROM campaign_days WHERE run_id=?", (run,)).fetchone():
                    tries[run] = 99
                    continue
                reg = registry.current(c, run, rt.reg_loader())
                campaign.plan(app.runner, run, reg, app.runner._virtual_now(run))
            except Exception as e:      # noqa: BLE001 - traced; the next tick plans again
                rt.desk._trace(run, "world", "world_setup_failed", redact.text(f"{type(e).__name__}: {e}")[:500])
        stop.wait(every)


# ---- 8. the prospect's email, written by the model (S5) --------------------------------------------------------------
def compose(p, task):
    """A prospect-facing message: the model writes it from the agent's own draft and the world's facts (no template
    text goes out unless the model is unavailable). Drafted once per action id (a retry admits the same text). The
    M0-M6 checker (R13) then judges it before admission; the world gates judge it again before the world call."""
    import dataclasses
    from . import policy
    rt = RUNTIME
    if rt is None or getattr(rt, "brain", None) is None or p.kind not in policy.PROSPECT_KINDS:
        return p
    desk, run = rt.desk, p.run_id
    key = f"draft:{p.action_id}"
    d = desk.fact(run, key)
    if d is None:
        from . import context
        brief, cat = desk.fact(run, "brief") or {}, desk.fact(run, "catalogue") or {}
        lead = ((desk.fact(run, "leads", {}) or {}).get(p.prospect_id) or {})
        prices = {pr["name"]: _dollars(desk.price_in_force(run, k)) for k, pr in (brief.get("products") or {}).items()
                  if desk.price_in_force(run, k) is not None}
        # audit fix 5: the writer's context is built by the M0-M6 context assembly (the conversation-agent recipe:
        # this prospect's memory and history only, current rules and prices, protected commitments, compaction,
        # measured size against the recipe's cap); a refused context (opted out, forgotten, over budget) = no model
        try:
            reg = registry.current(desk.op.conn, run)
            ctx_text, metrics = context.assemble(desk.op.conn, reg, "conversation-agent", run, p.prospect_id,
                                                 f"Write the {p.kind} for action {p.action_id}.",
                                                 person=p.person_id, ref=p.action_id)
        except (context.ContextOverBudget, registry.RegistryError) as e:
            desk._trace(run, "conversation", "writer_context_refused", f"{p.action_id}: {e}")
            desk.set_fact(run, key, {"by": "fixed", "why": f"context refused: {e}"})
            return p
        lessons = writer_lessons(desk.op.conn, run)
        facts = {"what_our_agent_decided_to_say": (p.payload or {}).get("body"), "prospect_company": lead.get("company"),
                 "seller": desk._start(run).get("client_name"), "assembled_context": ctx_text,
                 "lessons_from_rejected_drafts": [x["value"] for x in lessons]}
        metrics = {**metrics, "lessons": [[x["record_id"], x["version"]] for x in lessons]}
        if lessons:
            desk._trace(run, "conversation", "writer_lessons_applied",
                        f"{p.action_id}: {len(lessons)} lesson(s) from rejected drafts in the writer's context: "
                        + ", ".join(x["record_id"] for x in lessons))
        purpose = (f"a {p.kind.replace('_', ' ')} to a prospect: say what our agent decided to say, truthfully, as a "
                   "natural email; add a capability only if an evidence file backs it")
        METER.who = (p.agent, p.prospect_id, {**metrics, "recipe": "conversation-agent", "action_id": p.action_id})
        try:
            ans = desk.think(run, "write_email", purpose, facts, cat.get("evidence", {}), cat.get("forbidden", []),
                             prices)
        finally:
            METER.who = None
        d = {"subject": ans["subject"], "text": ans["text"], "refs": ans["evidence_refs"], "by": "model"} if ans else \
            {"by": "fixed"}
        desk.set_fact(run, key, d)
        desk._trace(run, "conversation", "email_drafted", f"{p.action_id}: {d['by']}")
    if d.get("by") != "model":
        return p
    payload = {**(p.payload or {}), "subject": d["subject"], "body": d["text"], "evidence_refs": d["refs"]}
    # the cited evidence ids ARE the product's claim ids (build_registry): declared, so the checker judges the text
    # against those claim texts (checker.build_prompt shows only declared, verified claims)
    return dataclasses.replace(p, payload=payload, claims=sorted(set(p.claims or ()) | set(d["refs"])))


LESSON_SUBJECT = "writer"


def learn_from_check(c, p, reasons):
    """Live learning (user 26 Dec): the independent checker rejected a MODEL-written email. Its reasons become a lesson
    in system memory (source = the check of this action; replace/forget as any memory record). compose() puts every
    current lesson into the writer's context, so later drafts in the same run are written with it. A lesson only adds
    caution to the writing: it changes no price, rule, tier, approval or permission, and the checker still judges."""
    from . import memory
    text = redact.text("; ".join(str(r) for r in reasons))[:300].strip()
    if not text:
        return None
    key = "lesson:" + hashlib.sha256(text.lower().encode()).hexdigest()[:12]
    if memory.get(c, run_id=p.run_id, scope="system", subject=LESSON_SUBJECT, key=key):
        return None
    rid = memory.put(c, run_id=p.run_id, scope="system", subject=LESSON_SUBJECT, key=key,
                     value=f"A draft was rejected by the independent checker: {text}", evidence=f"check:{p.action_id}",
                     kind="inference")
    trace.record(c, trigger=f"check:{p.action_id}", agent="checker", action="lesson_recorded",
                 reason=f"lesson {key} from a rejected model draft: {text[:200]}", run_id=p.run_id,
                 prospect_id=p.prospect_id, source_ids=[p.action_id, rid])
    return rid


def writer_lessons(c, run):
    from . import memory
    return [r for r in memory.current(c, run, "system", LESSON_SUBJECT) if str(r["key"]).startswith("lesson:")]


METER = threading.local()       # who the next model call is for: (agent, prospect, context metrics) or None


def meter(desk):
    """Brain hooks: a budget reservation BEFORE each model call and a settled one + a trace step after it, with the
    model that answered, its latency and the context metrics (audit fix 5: writer and rule reader were unmetered)."""
    from . import budget

    def before(purpose, prompt):
        run = desk._brain_run
        agent, prospect, _ = getattr(METER, "who", None) or ("lead-agent", None, None)
        try:
            return budget.reserve(desk.op.conn, scope="models", purpose=purpose.split(":", 1)[0][:200],
                                  model="codex-cli|nvidia-free",
                                  cost_class="subscription", agent=agent, run_id=run, prospect_id=prospect,
                                  price_source="existing Codex subscription allowance (no per-call charge); "
                                               "free NVIDIA route $0 if Codex fails")
        except budget.BudgetRefused:
            return None

    def after(res, last):
        run = desk._brain_run
        agent, prospect, metrics = getattr(METER, "who", None) or ("lead-agent", None, None)
        if res:
            budget.settle(desk.op.conn, res, None, evidence=f"latency {last['latency_s']:.2f}s; model {last['model']}; "
                                                             f"ok {last['ok']}")
        ctx = dict(metrics or {"input_estimate": last["prompt_chars"] // 4, "method": "estimate:chars/4"},
                   prompt_chars=last["prompt_chars"], latency_s=last["latency_s"], usage=last["usage"])
        free = "nvidia" in str(last["model"]).lower() or str(last["model"]).endswith(":free")
        name = str(last["purpose"]).split(":", 1)[0]
        trace.record(desk.op.conn, trigger=f"model:{name}", agent=agent, action=f"model_{name}",
                     reason=f"{last['purpose']}: {'answer' if last['ok'] else 'no usable answer'} in "
                            f"{last['latency_s']:.1f} s", model=str(last["model"]),
                     cost_class="free" if free else "subscription", cost_usd=0.0 if free else None,
                     context=ctx, run_id=run, prospect_id=prospect)
    return before, after


def _dollars(cents):
    from .live import dollars
    return dollars(cents)


# ---- 9. approval requests go to the world owner ----------------------------------------------------------------------
def request_approval(c, aid, p, summary):
    """A WAIT action's approval request (approvals.create) is put to the world owner with the world's own approval tool,
    once per request (idempotency key); the world's approval id is kept so approval.decided can be matched."""
    rt = RUNTIME
    if rt is None or not aid:
        return None
    desk, run = rt.desk, p.run_id
    chan = desk.fact(run, "approval_channel")
    if not chan:
        desk._trace(run, "deal", "approval_not_requested", f"{aid}: no owner approval channel known")
        return None
    from .live import _key
    amount = (desk.price_in_force(run, p.product_id) or 0) if p.product_id else 0
    # Sim Hours support, attempt 2 (26 Dec 19:51): a world approval matches only when its subject is the prospect's
    # lead_id exactly; our request id goes in the reason. Decisions are matched by the world's approval_id (unchanged).
    subject = p.prospect_id if isinstance(p.prospect_id, str) and p.prospect_id else aid[:150]
    # the live gate (R1) finds the product by subject: set for THIS request (a no-money request clears it)
    desk.set_fact(run, f"order:{subject}", {"product_id": p.product_id} if p.product_id else {})
    ans = desk.write(run, "deal", "teamchat_request_approval",
                     {"channel": chan, "subject": subject, "amount": amount,
                      "reason": f"request {aid}: {p.kind} for {p.prospect_id or 'the owner'}: {summary}"[:2000]},
                     _key(run, "apreq", aid))
    waid = ans.get("approval_id") if isinstance(ans, dict) else None
    if isinstance(waid, str):
        desk.set_fact(run, f"world_approval:{waid}", aid)
    return waid


def dispatch(app, stop, every=0.2, reconcile_every=10.0):
    """The outbox dispatcher of a world run: every queued effect is sent (each passes the full gate again at dispatch),
    and unclear outcomes are reconciled by lookup (never resent blindly). The local driver called dispatch_one itself."""
    ob = app.runner.outbox
    last = 0.0
    while not stop.is_set():
        try:
            run = app.world.run()
            now = app.runner._virtual_now(run) if run else None
            n = 0
            while now and n < 50 and not stop.is_set() and ob.dispatch_one(now):
                n += 1
            if time.monotonic() - last > reconcile_every:
                last = time.monotonic()
                ob.reconcile()
        except Exception as e:          # noqa: BLE001 - traced, the loop keeps going
            run = app.world.run()
            if run:
                app.world.desk._trace(run, "executor", "dispatch_error", redact.text(f"{type(e).__name__}: {e}")[:300])
        stop.wait(every)
