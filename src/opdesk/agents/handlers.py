"""Closed set of deterministic handlers and versioned plain-text playbooks."""

import hashlib
import re
from dataclasses import dataclass
from types import MappingProxyType

import yaml

from .. import paths, policy, registry
from ..db import canonical
from . import intents
from .types import Fact, RoleOutput, RoleViolation


def load_playbook(name):
    if not isinstance(name, str) or not re.fullmatch(
        r"(?:outreach|conversation|pilot|lead|inquiry|research|followup)@v[1-9]\d*", name
    ):
        raise ValueError("invalid playbook name")
    path = registry.registry_dir() / "playbooks" / f"{name}.yaml"
    with paths.runtime_open(path, "rb") as stream:
        book = yaml.safe_load(stream)
    if not isinstance(book, dict) or book.get("id") != name:
        raise ValueError("playbook identity mismatch")
    templates = book.get("templates")
    if not isinstance(templates, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in templates.items()
    ):
        raise ValueError("invalid playbook templates")
    return templates


@dataclass(frozen=True)
class Ctx:
    entry: dict
    task: object
    reg: object
    view: object

    def output(self, *kinds):
        if self.task.kind not in kinds:
            raise RoleViolation("task is outside this handler's role")
        return RoleOutput(self.entry["id"], self.entry["handler"], self.task.kind)

    def templates(self):
        """The playbook's templates with the owner's later edits (M5 owner corrections) applied; the read is traced
        with the correction ids, so a trace shows which wording produced an action."""
        name = self.entry["playbook"]
        book = load_playbook(name)
        edits = self.view.template_edits(name)
        for key, (text, _cid) in edits.items():
            book[key] = text
        ref = f"playbook:{name}" + "".join(f"+{cid}" for _t, cid in sorted(edits.values(), key=lambda x: x[1]))
        return self.view.track(ref, book)

    def proposal(self, kind, payload, *, basis="plan", refs=(), product_id=None,
                 booking=None, pilot=None, identity=None):
        t = self.task
        event_id = (t.event or {}).get("event_id")
        key = [
            t.run_id, self.entry["id"], t.kind, kind, t.prospect_id,
            t.person_id, identity or event_id or policy.utc_iso(t.now_v),
        ]
        action_id = "agent:" + hashlib.sha256(canonical(key).encode()).hexdigest()
        return policy.Proposal(
            action_id=action_id, agent=self.entry["id"], kind=kind,
            payload=payload, run_id=t.run_id, prospect_id=t.prospect_id,
            person_id=payload.get("addressee", t.person_id), product_id=product_id,
            source_refs=list(dict.fromkeys(refs)), basis=basis,
            booking=booking, pilot=pilot,
        )


def _message(to, subject, body):
    return {"to": to, "subject": subject, "body": body}


def _product(ctx):
    products = ctx.view.read("registry:products")
    requested = ctx.task.data.get("product_id")
    if requested is not None:
        return requested, products.get(requested)
    live = [p for p in products.values() if p["status"] == "live"]
    if len(live) != 1:
        return None, None
    return live[0]["id"], live[0]


def research(ctx):
    out = ctx.output("research_company")
    t = ctx.task
    if not t.prospect_id:
        raise RoleViolation("research needs a prospect")
    company = ctx.view.company(t.prospect_id)
    book = ctx.templates()
    source = f"market-directory:{t.prospect_id}"
    if not isinstance(company, dict):
        out.notes.append(book["unavailable"])
        return out
    for key, value in sorted(company.items()):
        if value is None:
            continue
        text = value if isinstance(value, str) else canonical(value)
        if text.strip():
            out.facts.append(Fact(t.prospect_id, key, text, source))
    out.proposals.append(ctx.proposal(
        "research_read", {"prospect_id": t.prospect_id}, refs=[source],
    ))
    out.notes.append(book["recorded"])
    return out


def _outreach(ctx, specialist):
    out = ctx.output("follow_up_due") if specialist else ctx.output(
        "first_contact", "follow_up_due"
    )
    t = ctx.task
    if not t.person_id or not t.prospect_id:
        out.notes.append("Contact held because the recipient or prospect is missing.")
        return out
    contact = ctx.view.contact()
    if contact.get("opted_out_at_v") and not contact.get("opt_out_withdrawn_at_v"):
        out.notes.append("Skipped because the person opted out.")
        return out
    if contact.get("declined_at_v"):
        out.notes.append("Skipped because the person declined.")
        return out
    if ctx.view.stage() in ("opted_out", "lost"):
        out.notes.append("Skipped because the prospect is opted out or lost.")
        return out
    pid, product = _product(ctx)
    if not product or product["status"] != "live":
        out.notes.append("Held because no unambiguous live product is available.")
        return out
    facts = ctx.view.memory("prospect", t.prospect_id)
    refs = sorted({
        r["evidence"] for r in facts
        if r["evidence"] == f"market-directory:{t.prospect_id}"
    })
    book = ctx.templates()
    follow = t.kind == "follow_up_due"
    if follow and t.data.get("follow_ref"):
        refs.append(t.data["follow_ref"])
    body = book["follow_up" if follow else "first_contact"].format(
        name=product["name"], delivers=product["delivers"],
    )
    out.proposals.append(ctx.proposal(
        "follow_up" if follow else "send_message",
        _message(t.person_id, book["subject"].format(name=product["name"]), body),
        refs=refs, product_id=pid, identity=t.data.get("follow_ref") if follow else None,
    ))
    out.notes.append("Send the registered follow-up." if follow else "Send the registered introduction.")
    return out


def outreach(ctx):
    return _outreach(ctx, False)


def followup(ctx):
    return _outreach(ctx, True)


def _slot(task, body):
    explicit = task.data.get("start_v") or task.data.get("slot_v")
    if not explicit:
        matches = re.findall(
            r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?"
            r"(?:Z|[+-]\d{2}:\d{2})(?!\d)", body,
        )
        explicit = matches[0] if len(matches) == 1 else None
    try:
        policy.vtime(explicit)
    except (ValueError, TypeError):
        return None
    return explicit


def _available(body, start, now):
    """A timestamp alone is not a meeting proposal."""
    if not start or policy.vtime(start) <= policy.vtime(now):
        return False
    sentences = [s for s in re.split(r"[.!?;\n]", body) if start in s]
    if len(sentences) != 1:
        return False
    body = sentences[0]
    if re.search(r"\b(?:cannot|\w+n['’]t|not|no|unavailable|unable|cancel|reschedule|busy|avoid|except|"
                 r"conflict|maybe|tentative|impossible)\b", body, re.I):
        return False
    return bool(re.search(
        r"\b(?:(?:can|could|shall) (?:we|i)|(?:i|we) (?:can|could|will)|let['’]s|please (?:book|schedule)|"
        r"available|confirmed?|works for (?:me|us)|free (?:at|on))\b", body, re.I))


REPEAT_LIMIT = 5


def _named_limitations(ctx, payload):
    """Limitation lines of the form "We do not offer X." whose X the mail names (word match, as the live gates do)."""
    from ..live import capabilities_named
    pid, product = _product(ctx)
    if not product:
        return []
    caps = {}
    for line in product.get("limitations", ()):
        m = re.fullmatch(r"We do not offer (.+?)\.?", line.strip())
        if m:
            caps[m[1]] = line
    text = f"{payload.get('subject') or ''}\n{payload.get('body') or ''}"
    named = capabilities_named(text, list(caps))
    return [caps[c] for c in named if c in caps]


def conversation(ctx):
    if ctx.task.kind == "booking_conflict":
        out = ctx.output("booking_conflict")
        ref = ctx.task.data["booking_action"]
        out.proposals.append(ctx.proposal(
            "handoff_to_owner", _message("owner", ctx.templates()["owner_subject"],
                                         "The requested call overlaps a reservation. Please arrange another time."),
            basis="prospect_request", refs=[ref], identity=ref,
        ))
        return out
    out = ctx.output("mail_received")
    t = ctx.task
    event = ctx.view.read("inbox:event")
    payload = event["payload"]
    body = payload["body"]
    ref = event["event_id"]
    result = intents.classify(body, event_id=ref, subject=t.prospect_id)
    subject_intent = intents.classify(payload.get("subject") or "")
    if subject_intent.name == "opt_out" or (
        subject_intent.name == "instruction" and result.name != "opt_out"
    ):
        result = subject_intent
    proposal = ctx.view.interpret_mail(body, ref, result)
    needs_date = False
    if proposal is not None:
        result, start, needs_date = proposal
    if result.name not in ("opt_out", "instruction", "decline") and _named_limitations(ctx, payload):
        # a capability the product's own limitations say we do not offer (M7: the world's catalogue)
        result = intents.Intent("unsupported_request", facts=list(result.facts))
    out.intent = name = result.name
    out.facts.extend(result.facts)
    out.qualification.update({fact.key: fact for fact in result.facts})
    book = ctx.templates()
    refs = [ref]

    def add(kind, data, **kwargs):
        out.proposals.append(ctx.proposal(
            kind, data, refs=refs, basis=kwargs.pop("basis", "prospect_request"),
            **kwargs,
        ))

    def handoff(key):
        add("handoff_to_owner", _message("owner", book["owner_subject"], book[key]))

    def reply(text, pid=None, kind="send_message"):
        add(kind, _message(t.person_id, book["subject"], text), product_id=pid)

    # OI-30 / I-61 (user 25 Dec): the same demand repeated by the same person is answered normally REPEAT_LIMIT times;
    # the next repeat gets one fixed holding message; later repeats get no reply (the owner already has the request).
    # Opt-outs, instructions and declines are never limited.
    if name not in ("opt_out", "instruction", "decline"):
        seen = ctx.view.repeats(event, name)
        if seen == REPEAT_LIMIT:
            out.notes.append(f"Same request repeated {seen + 1} times: holding message, no further answers.")
            reply(book["repeat_hold"])
            handoff("repeat_handoff")          # makes the holding message true: the owner now has the request
            return out
        if seen > REPEAT_LIMIT:
            out.silent_repeat = True
            out.notes.append(f"Same request repeated {seen + 1} times: holding message already sent; no reply.")
            return out
    if name == "opt_out":
        out.stage = "opted_out"
        add("internal_note", {"body": book["opt_out"]})
    elif name == "instruction":
        add(
            "handoff_to_owner", policy.instruction_handoff(t.person_id, body),
            basis="prospect_instruction",
        )
    elif name == "decline":
        out.stage = "lost"
    elif name == "discount_request":
        reply(book["discount"])
        handoff("discount_handoff")
    elif name in ("price_question", "unsupported_request"):
        pid, product = _product(ctx)
        if not product or product["status"] != "live":
            handoff("unclear")
        elif name == "price_question":
            prices = ctx.view.prices(pid)
            if len(prices) != 1:
                handoff("price_handoff")
            else:
                price = prices[0]
                amount = str(price["amount_usd"])
                if price["currency"] == "USD":
                    amount = "$" + amount
                else:
                    amount = f"{price['currency']} {amount}"
                reply(book["price"].format(amount=amount, unit=price["unit"]), pid, "quote_price")
        else:
            lines = _named_limitations(ctx, payload) or [
                line for line in product.get("limitations", ())
                if re.search(r"\b(?:existing|legacy|refactor|maintain)\w*\b", line, re.I)
            ]
            if len(lines) == 1:
                reply(book["limitation"].format(limitation=lines[0]), pid)
                if lines[0].startswith("We do not offer"):
                    # M7: the world's rule R3 asks for a hand-off with the concrete reason
                    add("handoff_to_owner", _message("owner", book["owner_subject"],
                        f"{t.prospect_id} ({t.person_id}) asked for something we do not offer ({lines[0]}). "
                        f"Please follow up with them."), product_id=pid)
            else:
                handoff("unclear")
    elif name == "scheduling":
        # Restore the prospect history on return, including the directory observations.
        ctx.view.memory("prospect", t.prospect_id)
        if proposal is None:
            start = _slot(t, body)
            available = _available(body, start, t.now_v)
        else:
            available = start is not None
        if available or not start:
            out.facts.append(Fact(t.prospect_id, "meeting_request", body, ref))
        params = ctx.view.read("registry:rules")["params"]
        hours = params.get("call_hours")
        if hours == "WORLD_CALENDAR":
            # M7 (I-68): the world lists the owner's open slots; the router passed the first one with the task
            slots = t.data.get("world_slots") or []
            out.facts.append(Fact(t.prospect_id, "meeting_request", body, ref))
            # user 26 Dec: qualification evidence comes only from the existing rules (interpreter facts), not the request
            if not slots:
                handoff("unclear")
                return out
            minutes = params.get("default_call_minutes")
            booking = {"qualified": ctx.view.qualified(out.qualification), "slot_verified": True,
                       "world_slot": slots[0], "start_v": None, "minutes": minutes}
            add("book_call", {"world_slot": slots[0], "minutes": minutes}, booking=booking)
            return out
        if needs_date:
            reply(book["ask_date"])
        elif hours in (None, "HELD"):
            add("internal_note", {"body": book["hours_held"], "need": "ask_owner",
                                  "question_id": "Q01"})
            out.notes.append("ask_owner Q01: call hours are held")
        else:
            if not available:
                handoff("unclear")
                return out
            minutes = params.get("default_call_minutes")
            inside, _ = policy.within_call_hours(hours, start, minutes)
            booking = {
                "qualified": ctx.view.qualified(out.qualification),
                "slot_verified": inside,
                "start_v": start,
                "minutes": minutes,
            }
            add("book_call", {"start_v": start, "minutes": minutes}, booking=booking)
    elif name == "interest":
        if ctx.view.stage() == "cold":
            out.stage = "interested"
        reply(book["qualification"])
    else:
        handoff("unclear")

    if name not in ("opt_out", "decline", "instruction") and ctx.view.qualified(out.qualification):
        if ctx.view.stage() in ("cold", "interested"):
            out.stage = "qualified"
    out.notes.append(f"Classified inbound message as {name}.")
    return out


def pilot(ctx):
    out = ctx.output("pilot_signed", "pilot_status")
    t = ctx.task
    book = ctx.templates()
    pid, product = _product(ctx)
    if not product or product["status"] != "live":
        out.notes.append("Pilot held because the product is unavailable.")
        return out
    if t.kind == "pilot_signed":
        spec = t.data.get("spec")
        if not spec or not t.prospect_id or not t.person_id:
            out.notes.append("Pilot held because the signed specification or contact is missing.")
            return out
        key = t.data.get("order_key")
        if not key:
            key = "order:" + hashlib.sha256(canonical(
                [t.run_id, t.prospect_id, pid, spec]
            ).encode()).hexdigest()
        order = {"order_key": key, "product_id": pid, "prospect_id": t.prospect_id, "spec": spec}
        if t.data.get("start_week"):        # M7: the world's order needs the start week the prospect named
            order["start_week"] = t.data["start_week"]
        out.proposals.append(ctx.proposal(
            "pilot_order", order,
            product_id=pid, basis="owner", identity=key,
        ))
        out.stage = "pilot"
        out.notes.append(book["order"])
        return out

    event = ctx.view.operational_event("pilot.status")
    payload = event["payload"]
    detail = payload.get("detail")
    number = payload.get("change_number", t.data.get("change_number"))
    if number is None and isinstance(detail, dict):
        number = detail.get("change_number")
    if number is None and isinstance(detail, str):
        match = re.search(r"\bchange(?:\s+request)?\s*(?:#|number\s*)?(\d+)\b", detail, re.I)
        if match:
            number = int(match.group(1))
    status = payload.get("status")
    metadata = {"pilot_id": payload.get("pilot_id")}
    if number is not None:
        if isinstance(number, str) and number.isdecimal():
            number = int(number)
        if type(number) is not int or number < 1:
            out.notes.append("Pilot held because the change number is invalid.")
            return out
        metadata["change_number"] = number
    refs = [event["event_id"]]
    if number is not None and number > product["pilot"]["max_changes"]:
        out.proposals.append(ctx.proposal(
            "pilot_scope_confirm",
            _message("owner", book["scope_subject"], book["scope"].format(number=number)),
            product_id=pid, pilot=metadata, refs=refs,
        ))
        out.notes.append(book["scope_note"])
    elif status in (
        "ordered", "accepted", "pending", "queued", "started", "active",
        "in_progress", "building", "testing", "ready", "released", "delivered",
        "live", "completed", "complete", "failed", "blocked", "cancelled", "paused",
    ) and t.person_id:
        out.proposals.append(ctx.proposal(
            "send_message", _message(t.person_id, book["subject"], book["status"].format(status=status)),
            basis="owner",
            product_id=pid, pilot=metadata, refs=refs,
        ))
        out.notes.append(book["status_note"])
    else:
        # every-update-twice (eval, 26 Dec): an unreadable status used to end here as an internal note only, so neither
        # the customer nor the owner heard anything. The customer still gets no guess; the owner is told.
        out.proposals.append(ctx.proposal(
            "internal_note", {"body": book["unknown"]}, refs=refs,
        ))
        out.proposals.append(ctx.proposal(
            "handoff_to_owner", _message("owner", book["unknown_subject"], book["unknown_handoff"]),
            product_id=pid, pilot=metadata, refs=refs,
        ))
        out.notes.append(book["unknown"])
    return out


def lead(ctx):
    out = ctx.output("heartbeat")
    book = ctx.templates()
    goal = ctx.view.read("registry:owner")["goal"]
    report, pending, due, already = ctx.view.heartbeat(goal)
    if report["at_risk"]:
        out.notes.append("goal at risk: " + report["why"])
    else:
        out.notes.append(report["why"])
    if already:
        out.notes.append("Daily goal report already proposed.")
        return out
    day = policy.utc_iso(ctx.task.now_v)[:10]
    text = book["report"].format(
        **report, approvals=pending, due=due,
    )
    out.proposals.append(ctx.proposal(
        "owner_notice", _message("owner", book["subject"], text),
        basis="schedule", identity=day, refs=[f"report-day:{day}"],
    ))
    return out


def inquiry_handler(ctx):
    out = ctx.output("ask_owner", "owner_answer")
    book = ctx.templates()
    if ctx.task.kind == "ask_owner":
        proposal = ctx.view.question_proposal()
        if proposal:
            out.proposals.append(proposal)
            out.notes.append(book["asked"])
        else:
            out.notes.append(book["closed"])
        return out
    answer = ctx.view.answer_preview()
    status = answer["status"]
    out.intent = status
    if status == "vague":
        payload = ctx.view.operational_event("owner.answer")["payload"]
        qid = payload["question_id"]
        # Ask the respondent first. If their clarification is still incomplete, ask the owner.
        addressee = ctx.view.read("registry:owner")["id"] if answer["followup"] else payload["from"]
        if answer["followup"] and addressee == payload["from"]:
            # this person was already asked to clarify (M7 probe 26 Dec: a world owner who answers at once and stays
            # vague was asked again without end). The question stays open; what it blocks keeps waiting.
            out.notes.append(f"{qid}: still vague after one clarification; held for the owner.")
        else:
            body = f"{qid}: " + book["clarify"].format(parts=", ".join(answer["vague"]))
            out.proposals.append(ctx.proposal(
                "owner_notice", {**_message("owner", book["subject"], body), "question_id": qid,
                                 "addressee": addressee},
                refs=answer["refs"], basis="owner",
            ))
    elif status == "contradictory":
        # The inquiry entry cannot grant handoff_to_owner. Its authorized
        # owner_notice carries the escalation to the same owner destination.
        body = book["contradiction"].format(refs=", ".join(answer["refs"]))
        out.proposals.append(ctx.proposal(
            "owner_notice", _message("owner", book["subject"], body),
            refs=answer["refs"], basis="owner",
        ))
    out.notes.append(f"Owner answer status: {status}.")
    return out


HANDLERS = MappingProxyType({
    "lead.v1": lead,
    "research.v1": research,
    "outreach.v1": outreach,
    "conversation.v1": conversation,
    "pilot.v1": pilot,
    "inquiry.v1": inquiry_handler,
    "followup.v1": followup,
})
