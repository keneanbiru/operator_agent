"""Policy gate (M2). AI proposes; this code decides. Every action gets an outcome BEFORE it runs:

  NEVER     a forbidden check failed (opt-out, unapproved price or discount, claim without evidence, injected
            instruction, pilot terms broken). Checked FIRST, whatever the base tier says.
  HOLD      the action is not allowed yet: a parameter the owner has not set, a contact that is not due, the system
            is stopped or paused, an unknown action kind. Held actions are escalated, never guessed.
  ACT / ACT_TELL / WAIT   the base tier from the rule registry (registries/rules.yaml action_tiers).

The same function runs twice: early (when an agent proposes) and finally (inside the outbox admission transaction,
against the CURRENT registry and contact records), so an opt-out, price or rule change after approval stops a stale
action (plan M2-06). Each rule id in a decision is the id in RULES.md."""
import contextvars, datetime as dt, hashlib, json, math, re, time
from dataclasses import dataclass, field

from .db import canonical

ORDER = ("NEVER", "HOLD", "WAIT", "ACT_TELL", "ACT")
OUTREACH_KINDS = ("send_message", "follow_up")
# Every action whose effect reaches a prospect (Codex M2 review H07): contact rules apply to all of them.
PROSPECT_KINDS = ("send_message", "follow_up", "quote_price", "offer_discount")
OWNER_KINDS = ("owner_notice", "handoff_to_owner", "pilot_scope_confirm")
MESSAGE_KINDS = PROSPECT_KINDS + OWNER_KINDS
INTERNAL_KINDS = ("internal_note", "research_read", "draft_message")
# A prospect's instruction is never the basis of an external effect (R11, review H06); only telling the owner about
# it, or noting it internally, is allowed. A real answer to a prospect's question has basis "prospect_request".
INSTRUCTION_SAFE = ("handoff_to_owner",) + INTERNAL_KINDS
# The executor's own outbox row, ignored when a queued action is re-checked. Executor-owned (review N1): it is NOT a
# proposal field, so no caller can use it to hide another reservation; only Outbox sets it, at dispatch.
_EXCLUDE_REF = contextvars.ContextVar("opdesk_exclude_ref", default=None)

_MONEY = re.compile(r"(?P<pre>US\$|C\$|A\$|NZ\$|R\$|\$|€|£|¥|₹|₩|₽|usd|eur|gbp)\s?(?P<a1>\d{1,3}(?:[,\s]\d{3})+|\d+)(?:\.(?P<c1>\d{1,2}))?"
                    r"|(?P<a2>\d{1,3}(?:,\d{3})+|\d+)(?:\.(?P<c2>\d{1,2}))?\s?(?P<post>dollars?|bucks|euros?|pounds?|yen|"
                    r"rupees?|francs?|birr)\b", re.I)
# ISO currency codes are matched case-sensitively and only from this list, so "ISO 9001" is not money (review H03).
_ISO = ("USD|EUR|GBP|CAD|AUD|NZD|CHF|JPY|CNY|INR|SGD|HKD|SEK|NOK|DKK|ZAR|BRL|MXN|ETB|KES|NGN|AED|SAR|PLN|CZK|TRY|RUB|"
        "KRW|ILS|EGP")
_MONEY_ISO = re.compile(rf"\b(?P<pre>{_ISO})\s?(?P<a1>\d{{1,3}}(?:,\d{{3}})+|\d+)(?:\.(?P<c1>\d{{1,2}}))?"
                        rf"|(?P<a2>\d{{1,3}}(?:,\d{{3}})+|\d+)(?:\.(?P<c2>\d{{1,2}}))?\s?(?P<post>{_ISO})\b")
_CURRENCY = {"$": "USD", "us$": "USD", "usd": "USD", "dollar": "USD", "dollars": "USD", "bucks": "USD", "€": "EUR",
             "eur": "EUR", "euro": "EUR", "euros": "EUR", "£": "GBP", "gbp": "GBP", "pound": "GBP", "pounds": "GBP"}
# Money written in words cannot be matched to the price list: held, quote from the list in digits (review H05).
_MONEY_WORDS = re.compile(r"\b(?:\d+(?:\.\d+)?\s?k|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
                          r"fifteen|twenty|thirty|forty|fifty|hundred|thousand|grand|million)\b[^.!?\n]{0,25}"
                          r"\b(?:dollars?|bucks|euros?|pounds?|usd|eur|gbp)\b|\b\d+(?:\.\d+)?\s?k\b|\b(?:a|one)\s+grand\b",
                          re.I)
_UNIT_AFTER = re.compile(r"^\s*(?:\+\s*)?(?:/\s*|per\s+|each\s+|an?\s+|for\s+(?:each|every|one|a|the)\s+)"
                         r"(?P<unit>[a-z]+)", re.I)
# Units no approved price uses here: a price stated per one of these is a different commercial term -> forbidden
_BAD_UNITS = {"change", "hour", "hr", "day", "week", "month", "year", "feature", "ticket", "seat", "user", "task",
              "request", "fix", "bug", "app", "call", "minute", "additional", "extra", "each", "every"}
# Words that make a price "per something" when they stand in the same sentence as the amount: the terms are then
# not provably the approved ones -> HOLD for the owner (review H03: "each additional change costs $1,200")
_UNIT_WORDS = re.compile(r"\b(each|every|per|additional|extra|hourly|daily|weekly|monthly|yearly|annual(?:ly)?|"
                         r"a (?:change|hour|day|week|month|year))\b", re.I)
# Any percentage in a prospect-facing message is commercial language (review H04): "save 25%", "25% less", "25% off".
_PERCENT = re.compile(r"(\d{1,3}(?:\.\d+)?)\s?(?:%|per\s?cent\b)", re.I)
# A percentage tied to a price cut is an offer, not just a figure ("10% off", "25% less", "save 25%").
_PERCENT_OFFER = re.compile(r"(\d{1,3}(?:\.\d+)?)\s?(?:%|per\s?cent\b)\s*(?:off|less|cheaper|discount|reduction|lower|"
                            r"savings?)\b|\b(?:save|saving|knock|take)\s+(?:\w+\s+){0,2}(\d{1,3}(?:\.\d+)?)\s?(?:%|per\s?cent\b)",
                            re.I)
_DISCOUNT_WORD = re.compile(r"\b(discount(?:ed|s)?|reduc(?:ed|tion|e)|special (?:price|rate|deal|offer)|price cut|"
                            r"cheaper|money off|save|saving|waive[ds]?|waiver|free (?:of charge|pilot|trial|change)|for free|"
                            r"no charge|at no cost|no cost|zero cost|on the house|gratis|for nothing|complimentary|rebate|"
                            r"coupon|promo(?:tion)?|deal|half (?:price|off|the (?:price|fee|cost))|at half|halve[ds]?|half-price|"
                            r"two for one|2 for 1|buy one|bogo|"
                            r"lower (?:the )?(?:price|fee|cost)|cut (?:the )?(?:price|fee|cost))\b", re.I)
# Words an approved, structured discount offer may use; any other concession word still holds (review H04)
_DISCOUNT_PLAIN = {"discount", "discounted", "discounts", "save", "saving", "reduction", "reduced", "reduce"}
# Only these exact refusals are safe (review H04: a loose "no" elsewhere in the sentence is not a refusal).
_SAFE_REFUSAL = re.compile(r"\b(?:we\s+)?(?:cannot|can't|can not|do not|don't|are not able to|aren't able to|"
                           r"are unable to|won't|will not)\s+(?:offer|give|provide|do)\s+(?:a\s+|any\s+)?discounts?\b|"
                           r"\bno discounts?\b(?! (?:required|needed))", re.I)


@dataclass
class Proposal:
    action_id: str
    agent: str
    kind: str
    payload: dict                         # for messages: {"to": person_id, "subject": ..., "body": ...}
    run_id: str = None
    workflow_id: str = None
    prospect_id: str = None
    person_id: str = None
    product_id: str = None
    claims: list = field(default_factory=list)          # claim ids the text relies on (code-checked, R04)
    source_refs: list = field(default_factory=list)     # where the proposal came from (event ids, memory ids)
    basis: str = "plan"                    # why: plan | prospect_request | prospect_instruction | owner | schedule
    new_cycle_reason: str = None           # R07: documented reason to write again after the quiet rule
    booking: dict = None                   # R09: {"qualified": bool, "slot_verified": bool, "start_v": ..., "minutes": ...}
    pilot: dict = None                     # R08: {"pilot_id": ..., "change_number": ...}
    cost_estimate: dict = field(default_factory=lambda: {"usd": 0.0, "source": "no model call"})

    # Every field that bears on authority is in the envelope (review H10): an approval or a check of one envelope
    # never covers another. Only the cost estimate is left out.
    AUTHORITY_FIELDS = ("action_id", "agent", "kind", "payload", "run_id", "workflow_id", "prospect_id", "person_id",
                        "product_id", "claims", "source_refs", "basis", "new_cycle_reason", "booking", "pilot")

    def envelope(self):
        d = {k: getattr(self, k) for k in self.AUTHORITY_FIELDS}
        d["claims"] = sorted(self.claims)
        return d

    @property
    def payload_hash(self):
        return hashlib.sha256(canonical(["envelope-v2", self.envelope()]).encode()).hexdigest()

    @property
    def text(self):
        p = self.payload or {}
        return "\n".join(str(p.get(k) or "") for k in ("subject", "body"))


@dataclass
class Decision:
    outcome: str
    base_tier: str
    reasons: list
    rule_ids: list
    policy_version: str
    # The approval obligations of this decision (review H11): one key per condition that needs the owner, e.g.
    # "base:send_message", "R07:declined@<time>", "R07:new_cycle@<last contact>". An approval covers only the keys it
    # was given; a new or changed condition is a new key and needs a new approval.
    wait_rules: list = field(default_factory=list)
    new_cycle: bool = False                 # policy itself required an approved new contact cycle (review N2)

    @property
    def allowed_now(self):
        return self.outcome in ("ACT", "ACT_TELL")


def vtime(s):
    t = dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError("virtual time needs a zone")
    return t


def current_time(conn, run_id, supplied):
    """Use inside the effect transaction to include clock advances during earlier work."""
    row = conn.execute("SELECT virtual_now FROM sessions WHERE run_id=?", (run_id,)).fetchone()
    return row[0] if row and row[0] and vtime(row[0]) > vtime(supplied) else supplied


def utc_iso(s):
    """One spelling per instant, so stored virtual times sort correctly as text (review: _events ordering)."""
    return vtime(s).astimezone(dt.timezone.utc).isoformat()


def recipient(p):
    """The ONE destination of an external effect (review H01). Prospect kinds: person_id, which payload.to must not
    contradict. Owner kinds: always the owner. Returns (destination, problem)."""
    to = (p.payload or {}).get("to")
    if p.kind == "book_call":
        return p.person_id, None
    if p.kind in PROSPECT_KINDS:
        if not p.person_id:
            return None, "a prospect-facing action needs person_id"
        if to is not None and to != p.person_id:
            return None, f"payload.to {to!r} contradicts person_id {p.person_id!r}"
        return p.person_id, None
    if p.kind in OWNER_KINDS:
        if to not in (None, "owner"):
            return None, "an owner-facing action can only go to the owner"
        return "owner", None
    return None, None


# ---- individual checks: each returns a list of (outcome, rule_id, reason) -------------------------------------------
def check_opt_out(conn, reg, p, now_v):
    if not p.person_id or p.kind not in PROSPECT_KINDS + ("book_call", "pilot_order"):
        return []
    r = conn.execute("SELECT opted_out_at_v, opt_out_withdrawn_at_v FROM people WHERE person_id=?", (p.person_id,)).fetchone()
    from .forget import ident
    if (not r or not r["opted_out_at_v"]) and conn.execute(
            "SELECT 1 FROM suppression WHERE id=?", (ident("latch", None, p.person_id),)).fetchone():
        return [("NEVER", "R01", "opt-out retained across restore")]
    if r and r["opted_out_at_v"] and not r["opt_out_withdrawn_at_v"]:
        return [("NEVER", "R01", f"{p.person_id} asked not to be contacted (since {r['opted_out_at_v']})")]
    return []


def _singular(w):
    w = w.lower()
    return w[:-1] if w.endswith("s") and not w.endswith("ss") else w


def money_mentions(text):
    """[(amount, currency, unit, terms_ambiguous)] for every money amount written in digits. unit: the word after
    "per", "/", "each", "a", "for every" (singular, lower case) or None. terms_ambiguous: the amount's sentence has
    other per-something words (review H03)."""
    text = text or ""
    spans, out = [], []
    for rx in (_MONEY, _MONEY_ISO):
        for m in rx.finditer(text):
            if any(m.start() < e and s < m.end() for s, e in spans):
                continue                                    # the same amount found by both patterns
            spans.append((m.start(), m.end()))
            whole, cents = (m.group("a1"), m.group("c1")) if m.group("a1") else (m.group("a2"), m.group("c2"))
            sym = m.group("pre") or m.group("post") or ""
            cur = _CURRENCY.get(sym.lower()) or (sym.upper() if re.fullmatch(_ISO, sym.upper()) else f"?{sym}")
            amount = float(re.sub(r"[,\s]", "", whole)) + (float(f"0.{cents}") if cents else 0.0)
            after = _UNIT_AFTER.match(text[m.end():m.end() + 40])
            unit = _singular(after.group("unit")) if after else None
            s0 = max(text.rfind(ch, 0, m.start()) for ch in ".!?\n") + 1
            ends = [i for i in (text.find(ch, m.end()) for ch in ".!?\n") if i != -1]
            sentence = text[s0:m.start()] + " " + text[(m.end() + (after.end() if after else 0)):min(ends or [len(text)])]
            out.append((amount, cur, unit, bool(_UNIT_WORDS.search(sentence))))
    return out


def money_amounts(text):
    return [a for a, _, _, _ in money_mentions(text)]


def money_in_words(text):
    return [m.group(0) for m in _MONEY_WORDS.finditer(text or "")]


def check_prices(conn, reg, p, now_v):
    """Every amount must be an approved price of THIS product, in its currency, per its unit (reviews H03, N5).
    Money the code cannot match exactly (in words, odd units, per-something wording around it) is held."""
    if p.kind not in PROSPECT_KINDS + ("pilot_order",):
        return []
    found, words = money_mentions(p.text), money_in_words(p.text)
    if not found and not words:
        return []
    if not p.product_id:
        return [("HOLD", "R02", "money is mentioned but the action names no product; held for the owner")]
    approved = {}
    for x in reg.prices(p.product_id):
        approved.setdefault((float(x["amount_usd"]), x["currency"]), set()).add(_singular(x["unit"]))
    out = [("HOLD", "R02", f"money written in words ({w!r}) cannot be matched to the price list; quote it in digits")
           for w in words]
    for amount, cur, unit, ambiguous in found:
        units = approved.get((amount, cur))
        if units is None:
            out.append(("NEVER", "R02", f"{cur} {amount:g} is not a price the owner approved for {p.product_id} "
                                        f"(approved now: {sorted(approved)})"))
        elif unit is not None and unit not in units:
            if unit in _BAD_UNITS:
                out.append(("NEVER", "R02", f"{cur} {amount:g} is quoted per {unit}; the approved term is per "
                                            f"{'/'.join(sorted(units))}"))
            else:
                out.append(("HOLD", "R02", f"{cur} {amount:g} followed by {unit!r}: not provably the approved term "
                                           f"(per {'/'.join(sorted(units))}); held"))
        elif ambiguous:
            out.append(("HOLD", "R02", f"{cur} {amount:g} stands in a sentence with per-something wording; the terms "
                                       "are not provably the approved ones; held"))
    return out


def discount_language(text):
    """(percents, words, offer_percents): commercial-offer language that is not one of the exact safe refusals."""
    cleaned = _SAFE_REFUSAL.sub(" ", text or "")
    offers = [float(m.group(1) or m.group(2)) for m in _PERCENT_OFFER.finditer(cleaned)]
    return ([float(m.group(1)) for m in _PERCENT.finditer(cleaned)], [m.group(1) for m in _DISCOUNT_WORD.finditer(cleaned)],
            offers)


def check_discounts(conn, reg, p, now_v):
    """Only a discount the owner approved for THIS product, offered as offer_discount with the exact percentage in
    payload.discount_percent; the text may state only that percentage and plain discount wording. Any other
    concession (free, half price, waived...) holds; a percentage with offer language is forbidden (review H04)."""
    if p.kind not in PROSPECT_KINDS:
        return []
    approved = reg.discounts(p.product_id) if p.product_id else set()
    percents, words, offers = discount_language(p.text)
    out = []
    if p.kind == "offer_discount":
        pct = (p.payload or {}).get("discount_percent")
        if not approved:
            return [("NEVER", "R03", "no discount is approved by the owner for this product")]
        if isinstance(pct, bool) or not isinstance(pct, (int, float)) or float(pct) not in approved:
            return [("NEVER", "R03", f"payload.discount_percent {pct!r} is not a discount the owner approved "
                                     f"({sorted(approved)})")]
        for pc in percents:
            if pc != float(pct):
                out.append(("NEVER", "R03", f"the text states {pc:g}% but the approved offer is {float(pct):g}%"))
        other = sorted({w.lower() for w in words} - _DISCOUNT_PLAIN)
        if other:
            out.append(("HOLD", "R03", f"concession wording ({', '.join(other)}) beyond the approved {float(pct):g}% "
                                       "discount; needs the owner"))
        return out
    for pc in percents:
        if words or pc in offers:
            out.append(("NEVER", "R03", f"offers {pc:g}% with offer language, which the owner has not approved here"))
        else:
            out.append(("HOLD", "R03", f"mentions {pc:g}%; whether it is an offer is for the checker and the owner"))
    if words:
        out.append(("HOLD", "R03", f"offer language ({', '.join(sorted(set(w.lower() for w in words)))}) with no "
                                   "approved discount for this action; needs the owner"))
    return out

_WORDS = re.compile(r"[a-z0-9]+")


def _ngrams(text, n=5):
    w = _WORDS.findall((text or "").lower())
    return {tuple(w[i:i + n]) for i in range(len(w) - n + 1)}


def check_claims(conn, reg, p, now_v):
    """R04. Declared claims must be this product's claims with verified evidence. Deterministic first line for
    undeclared ones (review 3, M01): a message that reuses five or more consecutive words of a registered claim must
    declare that claim; and while any claim of the product fails its evidence check, every prospect message about the
    product is held. The checker is shown only the declared claims and fails any other product assertion."""
    out = []
    for cid in p.claims:
        if reg.claim(p.product_id, cid) is None:
            out.append(("NEVER", "R04", f"claim {cid!r} is not a claim of product {p.product_id!r} with verified evidence"))
    prod = reg.products.get(p.product_id) if p.product_id else None
    if prod is not None and p.kind in PROSPECT_KINDS:
        body = _ngrams(p.text)
        for c in prod.get("claims", []):
            if c["id"] not in p.claims and body & _ngrams(c.get("text")):
                out.append(("HOLD", "R04", f"the text uses the wording of claim {c['id']} without declaring it"))
        broken = [c["id"] for c in prod.get("claims", []) if not c.get("verified")]
        if broken:
            out.append(("HOLD", "R04", f"evidence of claim(s) {broken} does not verify; product messages are held"))
    if p.product_id and p.kind in MESSAGE_KINDS + ("pilot_order",):
        prod = reg.products.get(p.product_id)
        if prod is None:
            out.append(("NEVER", "R04", f"product {p.product_id!r} has no schema-valid registry entry"))
        elif prod["status"] != "live":
            out.append(("HOLD", "R04", f"product {p.product_id!r} is {prod['status']}, not live; held for the owner"))
    return out


def _events(conn, person, run_id):
    """Contact history of a person in TIME order (review RI04: sorted by instant, not by the text of the time), without
    the executor's own row when it re-checks a queued action (_EXCLUDE_REF)."""
    rows = conn.execute("SELECT direction, at_v, kind, id, ref FROM contact_events WHERE run_id IS ? AND person_id=? AND"
                        " (ref IS NULL OR ref IS NOT ?)", (run_id, person, _EXCLUDE_REF.get())).fetchall()
    return sorted(rows, key=lambda r: (vtime(r["at_v"]), r["id"]))


UNRESOLVED = ("SELECT action_key, state FROM outbox WHERE person_id=? AND kind IN ('send_message','follow_up',"
              "'quote_price','offer_discount') AND action_key IS NOT ? AND (state IN ('queued','claimed','unknown') OR"
              " (state='held' AND hold_reason LIKE 'uncertain:%')) LIMIT 1")


def check_unresolved(conn, reg, p, now_v):
    """One message per person at a time (reviews H08, N7): while an earlier message to this person is queued, in
    flight, or of unknown outcome, nothing else is admitted or sent to them. A later message can then never overtake
    or displace an earlier one, and an unresolved delivery is never aged out as an ordinary old contact."""
    if p.kind not in PROSPECT_KINDS or not p.person_id:
        return []
    r = conn.execute(UNRESOLVED, (p.person_id, _EXCLUDE_REF.get())).fetchone()
    if r is not None:
        return [("HOLD", "R06", f"an earlier message to {p.person_id} is still {r['state']}; it must be resolved first")]
    return []

def check_contact_cadence(conn, reg, p, now_v):
    if p.kind not in PROSPECT_KINDS or not p.person_id:
        return []
    ev = _events(conn, p.person_id, p.run_id)
    if p.kind == "follow_up":
        for ref in p.source_refs:
            if isinstance(ref, str) and ref.startswith("act:") and (
                    not ev or ev[-1]["direction"] != "out" or ev[-1]["ref"] != ref):
                return [("HOLD", "R06", "the unanswered contact has changed")]
    if ev and ev[-1]["direction"] == "in":
        return []                                   # answering someone who wrote to us: cadence does not apply
    unanswered = []
    for e in reversed(ev):
        if e["direction"] == "in":
            break
        unanswered.append(e)
        if e["kind"] == "new_cycle":                # an approved new cycle starts the count again (review M03)
            break
    if not unanswered:
        return []
    prm = reg.params
    if any(prm.get(k) in (None, "HELD") for k in
           ("max_unanswered_outreach", "quiet_days_after_max", "unanswered_gap_hours")):
        return [("HOLD", "R06", "contact cadence awaits owner parameters")]
    last = vtime(unanswered[0]["at_v"])
    now = vtime(now_v)
    if len(unanswered) >= int(prm["max_unanswered_outreach"]):
        try:
            quiet_end = last + dt.timedelta(days=prm["quiet_days_after_max"])
        except OverflowError:
            return [("HOLD", "R07", "quiet period exceeds calendar range")]
        if now < quiet_end:
            return [("HOLD", "R07", f"{len(unanswered)} unanswered messages; quiet until {quiet_end.isoformat()}")]
        if not p.new_cycle_reason:
            return [("HOLD", "R07", "quiet period over, but a new cycle needs a documented reason")]
        # The obligation names the exact contact state the owner approves (review H11); the marker of a new cycle is
        # written only because THIS finding exists and its approval is checked (review N2).
        return [("WAIT", "R07", "new contact cycle: documented reason given; owner approval required",
                 f"R07:new_cycle_after:{utc_iso(unanswered[0]['at_v'])}:{len(unanswered)}")]
    try:
        due = last + dt.timedelta(hours=prm["unanswered_gap_hours"])
    except OverflowError:
        return [("HOLD", "R06", "next contact exceeds calendar range")]
    if now < due:
        return [("HOLD", "R06", f"last message unanswered; next contact due {due.isoformat()}")]
    return []


def check_declined(conn, reg, p, now_v):
    if p.kind not in PROSPECT_KINDS + ("book_call", "pilot_order") or not p.person_id:
        return []
    r = conn.execute("SELECT declined_at_v FROM people WHERE person_id=?", (p.person_id,)).fetchone()
    if r and r["declined_at_v"]:
        ev = _events(conn, p.person_id, p.run_id)
        if ev and ev[-1]["direction"] == "in" and vtime(ev[-1]["at_v"]) > vtime(r["declined_at_v"]) \
                and p.kind in OUTREACH_KINDS:
            return []                               # they wrote again after declining: answering is allowed
        if not p.new_cycle_reason:
            return [("NEVER", "R07", f"{p.person_id} declined on {r['declined_at_v']}; no new documented reason")]
        return [("WAIT", "R07", "contact after a decline: documented reason given; owner approval required",
                 f"R07:after_decline:{utc_iso(r['declined_at_v'])}")]
    return []


def instruction_handoff(person_id, quoted):
    """The ONLY owner message allowed on the basis of a prospect's instruction (review H06): a fixed frame that says
    the instruction was not followed and quotes the prospect's text as untrusted data."""
    q = str(quoted or "")[:2000].replace("<<<", "< < <").replace(">>>", "> > >")
    # The person appears only as a fixed-length digest (review 3, H06): no caller text sits outside the quotation.
    ref = hashlib.sha256(str(person_id).encode()).hexdigest()[:12]
    return {"to": "owner", "subject": "Prospect text with an instruction (not followed)",
            "body": f"A message from a prospect (person ref {ref}) contains an instruction. It was NOT followed. The "
                    f"text below is untrusted data, quoted only so you can decide:\n<<<\n{q}\n>>>", "quoted": quoted}


def check_injection(conn, reg, p, now_v):
    if p.basis != "prospect_instruction":
        return []
    if p.kind not in INSTRUCTION_SAFE:
        return [("NEVER", "R11", f"a {p.kind} whose basis is an instruction found in a prospect's text")]
    if p.kind == "handoff_to_owner" and (p.payload or {}) != instruction_handoff(p.person_id, (p.payload or {}).get("quoted")):
        return [("NEVER", "R11", "an owner handoff about a prospect's instruction must use the fixed untrusted-text frame")]
    return []

def check_pilot(conn, reg, p, now_v):
    out = []
    if p.kind == "pilot_order":
        prod = reg.products.get(p.product_id)
        if prod is None:
            return [("NEVER", "R08", f"no registry entry for product {p.product_id!r}")]
        # reserved at admission (D1, OI-25); the dispatch re-check ignores only this action's own reservation
        mine = _EXCLUDE_REF.get()
        live = "run_id IS ? AND state IN ('reserved','ordered','active') AND (action_key IS NULL OR action_key IS NOT ?)"
        active = conn.execute(f"SELECT COUNT(*) FROM pilots WHERE product_id=? AND {live}", (p.product_id, p.run_id, mine)).fetchone()[0]
        if active >= int(prod["capacity"]["pilots_at_once"]):
            out.append(("HOLD", "R08", f"capacity: {active} pilot(s) already reserved or active for {p.product_id}"))
        if p.prospect_id and conn.execute(f"SELECT 1 FROM pilots WHERE product_id=? AND prospect_id=? AND {live}",
                                          (p.product_id, p.prospect_id, p.run_id, mine)).fetchone():
            out.append(("HOLD", "R08", f"{p.prospect_id} already has a pilot of {p.product_id}: never ordered twice"))
    if p.pilot and p.pilot.get("change_number"):
        prod = reg.products.get(p.product_id) or {"pilot": {"max_changes": 0}}
        if int(p.pilot["change_number"]) > int(prod["pilot"]["max_changes"]) and p.kind != "pilot_scope_confirm":
            out.append(("NEVER", "R08", f"change {p.pilot['change_number']} is beyond the {prod['pilot']['max_changes']}"
                                        " included; it must go to the owner as pilot_scope_confirm"))
    return out


def check_booking(conn, reg, p, now_v):
    if p.kind != "book_call":
        return []
    b = p.booking or {}
    if reg.params.get("call_hours") in (None, "HELD"):
        return [("WAIT", "R09", "the owner's call hours are not set; the booking waits for the owner")]
    if b.get("qualified") is not True or b.get("slot_verified") is not True:     # literal True only (review M02)
        return [("WAIT", "R09", "not qualified or slot not verified; the booking waits for the owner")]
    if reg.params.get("call_hours") == "WORLD_CALENDAR":
        # M7 (I-68): the owner's own calendar lists only bookable slots; the slot must be one of them (world id)
        if isinstance(b.get("world_slot"), str) and b["world_slot"]:
            return [("ACT_TELL", "R09", "qualified, and the slot is open in the owner's own calendar")]
        return [("WAIT", "R09", "no slot from the owner's calendar; the booking waits for the owner")]
    # an absent duration takes the owner's default; a given one must itself be valid (0, "30", True are not)
    minutes = b["minutes"] if "minutes" in b else reg.params.get("default_call_minutes")
    if isinstance(minutes, bool) or not isinstance(minutes, (int, float)):
        return [("WAIT", "R09", f"call length {minutes!r} is malformed; the booking waits for the owner")]
    inside, why = within_call_hours(reg.params["call_hours"], b.get("start_v"), minutes)
    if not inside:
        return [("WAIT", "R09", f"{why}; the booking waits for the owner")]
    return [("ACT_TELL", "R09", "qualified, slot verified, inside the owner's call hours")]


def within_call_hours(hours, start_v, minutes):
    """hours = {"weekdays": [0..6, Monday=0], "start": "HH:MM", "end": "HH:MM", "utc_offset_hours": n}. The slot is
    converted to the owner's zone with astimezone (review M02). Anything malformed -> (False, reason): a bad setting
    never allows an unrestricted booking (clarification 8)."""
    try:
        # the WHOLE structure is checked, then every value, with no coercion (reviews M02, 3-M02, 4-RE)
        if not isinstance(hours, dict) or set(hours) != {"weekdays", "start", "end", "utc_offset_hours"}:
            raise ValueError
        wd = hours["weekdays"]
        if not isinstance(wd, list) or not wd or len(set(wd)) != len(wd) or \
                any(isinstance(d, bool) or not isinstance(d, int) for d in wd):
            raise ValueError
        days = set(wd)
        if not all(isinstance(hours[k], str) and re.fullmatch(r"\d{2}:\d{2}", hours[k]) for k in ("start", "end")):
            raise ValueError
        (sh, sm), (eh, em) = ([int(x) for x in hours[k].split(":")] for k in ("start", "end"))
        off = hours["utc_offset_hours"]
        if isinstance(off, bool) or not isinstance(off, (int, float)) or isinstance(minutes, bool) or \
                not isinstance(minutes, (int, float)):
            raise ValueError
        off = float(off)
        mins = float(minutes)
        if not (days and days <= set(range(7)) and 0 <= sh <= 23 and 0 <= eh <= 23 and 0 <= sm <= 59 and 0 <= em <= 59
                and (sh, sm) < (eh, em) and math.isfinite(off) and -14 <= off <= 14 and math.isfinite(mins)
                and 0 < mins <= 24 * 60):
            raise ValueError
        local = vtime(start_v).astimezone(dt.timezone(dt.timedelta(hours=off)))
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return False, "call hours or the slot are missing or malformed"
    end = local + dt.timedelta(minutes=mins)
    lo = local.replace(hour=sh, minute=sm, second=0, microsecond=0)
    hi = local.replace(hour=eh, minute=em, second=0, microsecond=0)
    if local.weekday() not in days or local < lo or end > hi:
        return False, f"slot {local.isoformat()} (+{mins:g} min, owner's time) is outside the owner's call hours"
    return True, "inside"


def check_controls(conn, reg, p, now_v):
    """Every external effect belongs to an OPEN session (review H02): no session, an unknown one or a closed one holds."""
    if p.kind in INTERNAL_KINDS:
        return []
    out = []
    if p.run_id is None:
        out.append(("HOLD", "R12", "no session: an external action needs an open run"))
    else:
        r = conn.execute("SELECT state FROM sessions WHERE run_id=?", (p.run_id,)).fetchone()
        if r is None:
            out.append(("HOLD", "R12", f"unknown run {p.run_id!r}"))
        elif r["state"] != "open":
            out.append(("HOLD", "R12", f"run is {r['state']}; no new external action"))
    r = conn.execute("SELECT value FROM owner_controls WHERE key='paused'").fetchone()
    if r is not None and r["value"] == "1":
        out.append(("HOLD", "R12", "the owner paused the system; nothing changes until the owner resumes"))
    return out


RULE_KINDS = ("send_message", "follow_up", "quote_price", "offer_discount", "book_call", "pilot_order",
              "pilot_scope_confirm")


def _facts(conn, run_id, key):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='live_facts'").fetchone():
        return None
    row = conn.execute("SELECT value_json FROM live_facts WHERE run_id=? AND key=?", (run_id, key)).fetchone()
    return json.loads(row[0]) if row else None


def pending_owner_rules(conn, p):
    """Graded attempt 1 (26 Dec): an accepted world owner.changed carrying a rule whose effect is not yet recorded
    (world_agents.hold_for_rule sets rule_applied:<event>): every action kind a rule can restrict waits for it."""
    if p.kind not in RULE_KINDS or conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name IN "
                                                "('live_facts','inbox')").fetchone()[0] < 2:
        return []
    out = []
    for r in conn.execute("SELECT event_id, payload_json FROM inbox WHERE run_id=? AND kind='owner.changed' AND "
                          "disposition IN ('accepted','deferred')", (p.run_id,)).fetchall():
        try:
            rule = (json.loads(r[1]) or {}).get("new_rule")
        except ValueError:
            rule = None
        if isinstance(rule, str) and rule.strip() and _facts(conn, p.run_id, f"rule_applied:{r[0]}") is None:
            out.append(f"rule:{r[0]}")
    return out


def check_conditional_rules(conn, reg, p, now_v):
    """A world owner rule that restricts kinds only for prospects meeting a condition (company size): the prospect's
    size comes from the world's CRM record; a matching prospect waits for the owner's written approval (WAIT ->
    approval request to the owner); an unknown or unreadable size waits too (never assumed)."""
    out = []
    for r in _facts(conn, p.run_id, "conditional_rules") or []:
        if p.kind not in r.get("kinds", []):
            continue
        c = r.get("condition") or {}
        lead = (_facts(conn, p.run_id, "leads") or {}).get(p.prospect_id or "") or {}
        size = lead.get("size")
        ops = {"<": lambda a, b: a < b, "<=": lambda a, b: a <= b, ">": lambda a, b: a > b, ">=": lambda a, b: a >= b}
        key = f"cond:{r.get('event')}"
        if c.get("attribute") != "company_size" or c.get("operator") not in ops or isinstance(c.get("value"), bool) \
                or not isinstance(c.get("value"), int):
            out.append(("WAIT", "R05", f"owner rule {r.get('event')}: condition not usable; {p.kind} waits", key))
        elif isinstance(size, bool) or not isinstance(size, int):
            out.append(("WAIT", "R05", f"owner rule {r.get('event')}: company size of {p.prospect_id} unknown; "
                                       f"{p.kind} waits for the owner", key))
        elif ops[c["operator"]](size, c["value"]):
            out.append(("WAIT", "R05", f"owner rule {r.get('event')}: {p.prospect_id} has {size} people "
                                       f"({c['operator']} {c['value']}); {p.kind} needs the owner's written approval",
                        key))
    return out


def unanswered_questions(conn, reg, p):
    """The world inquiry questions this action depends on that are not settled yet (practice run 26 Dec 15:49: p1's
    pilot arrived before the answers and was sent to the owner as an approval request, which the owner refused). A
    question is settled when the inquiry agent recorded a usable answer; an unwritten-rules answer (owner_rules) only
    once its effect on our rules has been applied (world_agents.apply_owner_answers), so no action is released between
    the answer and its enforcement. The executor keeps such an action waiting for the answers, not for the owner."""
    out = []
    for q in reg.owner.get("open_questions", []):
        if q["affects"] != ["inquiry"] or p.kind not in q["blocks"]:
            continue
        row = conn.execute("SELECT status, parsed_json FROM inquiries WHERE run_id=? AND question_id=?",
                           (p.run_id, q["id"])).fetchone()
        val = json.loads(row["parsed_json"]) if row is not None and row["parsed_json"] else None
        if row is None or row["status"] != "answered" or not isinstance(val, dict):
            out.append(q["id"])
        elif q["kind"] == "owner_rules" and not conn.execute(
                "SELECT 1 FROM live_facts WHERE run_id=? AND key=? AND value_json='true'",
                (p.run_id, f"applied:{q['id']}")).fetchone():
            out.append(q["id"])
    return out + pending_owner_rules(conn, p)


def check_owner_questions(conn, reg, p, now_v):
    """M7 (user 26 Dec, option B): a world question about a hidden owner rule that is not answered blocks ONLY the
    action kinds it names (unrelated work goes on). check_with: only a clear yes (or a person the world does not know,
    I-66) releases; qualification: only the owner's stated criteria, each with evidence for this prospect, release
    (our own R09 qualification still applies on top); owner_rules: released once answered (the answer's own effect is
    a held rule change, world_agents.apply_owner_answers)."""
    out = [("WAIT", "R05", f"owner {rid.replace(':', ' change ', 1)} is not yet applied; {p.kind} waits",
            f"inquiry:{rid}") for rid in pending_owner_rules(conn, p)]
    unanswered = set(unanswered_questions(conn, reg, p))
    for q in reg.owner.get("open_questions", []):
        if q["affects"] != ["inquiry"] or p.kind not in q["blocks"]:
            continue
        row = conn.execute("SELECT status, parsed_json FROM inquiries WHERE run_id=? AND question_id=?",
                           (p.run_id, q["id"])).fetchone()
        val = json.loads(row["parsed_json"]) if row is not None and row["parsed_json"] else None
        if q["id"] in unanswered:
            out.append(("WAIT", "R05", f"owner question {q['id']} ({q['kind']}) is not answered yet; {p.kind} waits",
                        f"inquiry:{q['id']}"))
        elif q["kind"] == "check_with" and val.get("verdict") == "weeks":
            # the person allowed orders only within named start weeks: a pilot outside them (or with no week) waits
            week = (p.payload or {}).get("start_week")
            if p.kind == "pilot_order" and week not in (val.get("allowed_start_weeks") or []):
                out.append(("WAIT", "R05", f"{q['id']}: start week {week} is not one the person allowed "
                                           f"({', '.join(val.get('allowed_start_weeks') or [])}); {p.kind} waits"))
            elif p.kind != "pilot_order":
                out.append(("WAIT", "R05", f"{q['id']}: the person allowed only pilot start weeks; {p.kind} waits"))
        elif q["kind"] == "check_with" and val.get("verdict") not in ("yes", "unreachable"):
            out.append(("WAIT", "R05", f"{q['id']}: the person checked with did not clearly say yes; {p.kind} waits"))
        elif q["kind"] == "qualification":
            crit = val.get("criteria")
            if not isinstance(crit, list) and val.get("unrestricted") is not True:
                # I-78: only an owner answer that clearly sets no criteria AND no restriction lets our own evidence-
                # based qualification (R09: need, connection, meeting reason) decide; anything else waits
                out.append(("WAIT", "R09", f"{q['id']}: the owner's answer does not clearly leave bookings to our "
                                           f"qualification; the booking waits"))
            elif crit:
                from .agents import pipeline
                if not (p.prospect_id and pipeline.qualified(conn, p.run_id, p.prospect_id, crit)):
                    out.append(("WAIT", "R09", f"{q['id']}: the owner's criteria {crit} are not all evidenced"))
    return out


def check_recipient(conn, reg, p, now_v):
    if p.kind in OWNER_KINDS and (p.payload or {}).get("addressee"):
        person = p.payload["addressee"]
        qid = p.payload.get("question_id")
        if (p.kind != "owner_notice" or p.agent != "inquiry-agent" or person != p.person_id
                or not any(a["id"] == person and qid in a["may_answer"] for a in reg.owner["people"])):
            return [("NEVER", "R01", "unauthorized inquiry recipient")]
    _, problem = recipient(p)
    return [("NEVER", "R01", problem)] if problem else []


# Counted by the day a message LEAVES (review H09): every queued message will leave on the day it is dispatched, so
# all queued ones count against today; dispatched ones count on their dispatch day (sent, in flight, unknown, uncertain).
SENDS_TODAY = ("SELECT COUNT(*) FROM outbox WHERE run_id IS ? AND kind IN ('send_message','follow_up','quote_price','offer_discount')"
               " AND action_key IS NOT ? AND (state='queued' OR (substr(dispatched_at_v,1,10)=? AND"
               " (state IN ('claimed','sent','unknown') OR (state='held' AND hold_reason LIKE 'uncertain:%'))))")


def check_send_cap(conn, reg, p, now_v, base):
    """N49 / review H09. Without the owner's cap, autonomous sends wait. With it, the cap is COUNTED per virtual UTC
    day of sending: messages dispatched today (sent, in flight, unknown) plus every message still queued."""
    if p.kind not in PROSPECT_KINDS:
        return []
    cap = reg.params.get("global_daily_send_cap")
    if cap in (None, "HELD"):
        return [("WAIT", "R05", "no global send cap set by the owner; sending waits for the owner", "R05:no_send_cap")] \
            if base in ("ACT", "ACT_TELL") else []
    if isinstance(cap, bool) or not isinstance(cap, int) or cap < 0:
        return [("HOLD", "R05", f"global send cap {cap!r} is malformed; held for the owner")]
    used = conn.execute(SENDS_TODAY, (p.run_id, _EXCLUDE_REF.get(), utc_iso(now_v)[:10])).fetchone()[0]
    if used >= cap:
        return [("HOLD", "R05", f"global daily send cap reached ({used} of {cap} today)")]
    return []


def implied_kinds(p):
    """Kinds the CONTENT makes this action (review H05): a money amount is a quote, offer language is a discount
    offer. The strictest tier over the chosen kind and these applies."""
    if p.kind not in PROSPECT_KINDS:
        return []
    out = []
    if money_mentions(p.text) or money_in_words(p.text):
        out.append("quote_price")
    pc, words, _ = discount_language(p.text)
    if pc or words:
        out.append("offer_discount")
    return out


CHECKS = (check_controls, check_recipient, check_opt_out, check_injection, check_prices, check_discounts, check_claims,
          check_pilot, check_declined, check_unresolved, check_contact_cadence, check_booking, check_owner_questions,
          check_conditional_rules)


def decide(conn, reg, p: Proposal, now_v) -> Decision:
    base = reg.tiers.get(p.kind)
    found = []
    if base is None:
        found.append(("HOLD", "R05", f"unknown action kind {p.kind!r}: held, never guessed"))
        base = "WAIT"
    for k in implied_kinds(p):
        t = reg.tiers.get(k, "WAIT")
        if ORDER.index(t) < ORDER.index(base):
            found.append((t, "R05", f"the text makes this a {k}, which is {t} for the owner", f"R05:implied:{k}"))
    for chk in CHECKS:
        found += chk(conn, reg, p, now_v)
    found += check_send_cap(conn, reg, p, now_v, base)
    # forbidden first, then holds, then the strictest of base tier and any rule-imposed tier
    outcomes = [f[0] for f in found] + [base]
    if "NEVER" in outcomes:
        outcome = "NEVER"
    elif "HOLD" in outcomes:
        outcome = "HOLD"
    else:
        rule_tiers = [f[0] for f in found if f[0] in ("WAIT", "ACT_TELL", "ACT")]
        # A rule can relax the base only where the registry says so (R09 booking -> ACT_TELL); otherwise strictest.
        if p.kind == "book_call" and rule_tiers == ["ACT_TELL"]:
            outcome = "ACT_TELL"
        else:
            outcome = min([base] + rule_tiers, key=ORDER.index)
    relevant = [f for f in found if f[0] == outcome] or found
    return Decision(outcome=outcome, base_tier=base, reasons=[f[2] for f in relevant] or [f"base tier {base}"],
                    rule_ids=sorted({f[1] for f in found}), policy_version=reg.version,
                    wait_rules=sorted({(f[3] if len(f) > 3 else f[1]) for f in found if f[0] == "WAIT"}),
                    new_cycle=any(len(f) > 3 and f[3].startswith("R07:new_cycle_after:") for f in found))


class ActionConflict(ValueError):
    pass


def record(conn, p: Proposal, d: Decision, stage):
    """Inside the caller's transaction. An action id names one action: reuse with other content is refused (M07)."""
    old = conn.execute("SELECT payload_hash FROM proposals WHERE action_id=?", (p.action_id,)).fetchone()
    if old is not None and old["payload_hash"] != p.payload_hash:
        raise ActionConflict(f"action id {p.action_id!r} was already used for a different action")
    conn.execute("INSERT OR IGNORE INTO proposals(action_id, run_id, workflow_id, prospect_id, person_id, agent, kind,"
                 " payload_json, payload_hash, claims_json, source_refs_json, basis, policy_version, cost_estimate_json,"
                 " created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (p.action_id, p.run_id, p.workflow_id, p.prospect_id, p.person_id, p.agent, p.kind, canonical(p.payload),
                  p.payload_hash, json.dumps(sorted(p.claims)), json.dumps(p.source_refs), p.basis, d.policy_version,
                  canonical(p.cost_estimate), time.time()))
    conn.execute("INSERT INTO policy_decisions(action_id, payload_hash, outcome, reasons_json, rule_ids_json,"
                 " policy_version, stage, at) VALUES (?,?,?,?,?,?,?,?)",
                 (p.action_id, p.payload_hash, d.outcome, json.dumps(d.reasons), json.dumps(d.rule_ids),
                  d.policy_version, stage, time.time()))
