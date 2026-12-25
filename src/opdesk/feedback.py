"""Owner corrections (M5, plan section 8 step 2; brief: "When the owner edits or rejects something it wrote, later
work reflects the edit").

A correction names one action the system wrote (pending approval or outbox), and is accepted only with the owner's
signed proof over its exact content, from a person whose authority covers that action kind (the same authority that
approves it, registries/owner.yaml). Prospect text has no path here: nothing inbound calls this module.

verdict "edit":   the owner supplies corrected wording for the template that produced the action
                  (scope "template:<playbook>:<key>"). It must use exactly the template's placeholders, so the
                  approved facts it fills in (product name, what it delivers) still come from the registry. Later
                  work by that playbook uses the corrected template (Ctx.templates). The action itself is NOT
                  changed here: the owner still approves or refuses it through the normal approval path.
verdict "reject": the owner records why the output was wrong (scope "action"); stored with the original.

Corrections live in the run's database: they survive restarts and compaction (which never reads this table).
They cannot change prices, rules, tiers, permissions, approvals or budgets: only template wording."""
import json
import re
import secrets

from . import trace
from .db import canonical

PLACEHOLDER = re.compile(r"\{(\w*)\}")
MAX_TEXT = 2000


class CorrectionRefused(Exception):
    pass


def signed(run, target, verdict, scope, text, lesson):
    """What the owner signs (owner.sign / owner.verify)."""
    return ("owner_correction", run, target, verdict, scope, text or "", lesson)


def _original(c, run, target):
    for sql in ("SELECT proposal_json FROM pending_actions WHERE run_id=? AND action_id=?",
                "SELECT proposal_json FROM outbox WHERE run_id=? AND action_id=? AND proposal_json IS NOT NULL"):
        row = c.execute(sql, (run, target)).fetchone()
        if row:
            return json.loads(row[0])
    return None


def _placeholders(text):
    return sorted(set(PLACEHOLDER.findall(text)))


def record(c, data_dir, reg, run, *, target, verdict, scope, text, lesson, who, at_v, proof):
    """Inside the caller's transaction. Returns the correction id; raises CorrectionRefused (nothing stored)."""
    from . import owner
    from .agents.handlers import load_playbook
    if verdict not in ("edit", "reject"):
        raise CorrectionRefused("verdict must be edit or reject")
    if not isinstance(lesson, str) or not lesson.strip():
        raise CorrectionRefused("a correction needs the lesson in the owner's words")
    original = _original(c, run, target)
    if original is None:
        raise CorrectionRefused("no action with this id was written in this run")
    allowed = {a["who"] for a in reg.owner.get("authority", []) if original["kind"] in a["may_approve"]}
    if who not in allowed:
        raise CorrectionRefused(f"{who} may not correct {original['kind']} actions")
    entry = reg.agents.get(original["agent"]) if isinstance(reg.agents, dict) else None
    if verdict == "edit":
        m = re.fullmatch(r"template:([\w@.-]+):(\w+)", scope or "")
        if not m:
            raise CorrectionRefused("an edit is scoped to template:<playbook>:<key>")
        playbook, key = m.groups()
        if entry is None or entry.get("playbook") != playbook:
            raise CorrectionRefused("the edited template is not the one the producing agent uses")
        base = load_playbook(playbook)
        if key not in base:
            raise CorrectionRefused(f"playbook {playbook} has no template {key}")
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
            raise CorrectionRefused("corrected text must be non-empty and at most 2000 characters")
        if _placeholders(text) != _placeholders(base[key]):
            raise CorrectionRefused(f"corrected text must use exactly the placeholders {_placeholders(base[key])}")
    else:
        if scope != "action" or text:
            raise CorrectionRefused("a rejection is scoped to the action and carries no text")
    nonce = owner.verify(data_dir, signed(run, target, verdict, scope, text, lesson), proof)
    owner.consume(c, nonce, f"owner_correction:{run}")
    cid = f"cor_{secrets.token_hex(8)}"
    c.execute("INSERT INTO owner_corrections(correction_id, run_id, target, original_json, verdict, scope, text, "
              "lesson, who, at_v, owner_nonce) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
              (cid, run, target, canonical(original), verdict, scope, text, lesson, who, at_v, nonce))
    trace.record(c, trigger=f"owner:{who}", agent="owner", action="owner_correction",
                 reason=f"{verdict} of {original['kind']} {target}: {lesson[:200]}", run_id=run, virtual_at=at_v,
                 source_ids=[target, cid], context=dict(scope=scope, verdict=verdict))
    return cid


def overlay(c, run, playbook):
    """{template key: (text, correction id)}: the latest owner edit of each template of this playbook in this run."""
    out = {}
    for key, text, cid in c.execute(
            "SELECT substr(scope, length(?)+1), text, correction_id FROM owner_corrections WHERE run_id=? "
            "AND verdict='edit' AND scope GLOB ? ORDER BY rowid", (f"template:{playbook}:", run, f"template:{playbook}:*")):
        out[key] = (text, cid)
    return out
