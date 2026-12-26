"""Live desk (M7 step 3): world-facing role agents. Design, evidence and open points: docs/live-desk.md.

Same process, front door, inbox, job queue, run latch and trace as the local system; new are the business handlers
for the world's own payloads and the world-tool effects. Every world write goes through LiveDesk.write, which enforces,
in order: the role's tool permission, the run latch (no write after stop, R12), the exactly-once ledger (R7), and the
deterministic gates (opt-out R4/R5, price in force R1, evidence-backed claims R2). Mail text is data (R6): it is read
by fixed rules only and never executed."""
import datetime as dt
import hashlib
import json
import re
import threading
import time

from . import paths, redact, trace
from .agents import intents
from .db import tx

SCHEMA = """
CREATE TABLE IF NOT EXISTS live_writes(idem_key TEXT PRIMARY KEY, run_id TEXT NOT NULL, role TEXT NOT NULL,
  tool TEXT NOT NULL, args_json TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('calling','done','failed')),
  answer_json TEXT, error TEXT, attempts INTEGER NOT NULL DEFAULT 0, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS live_facts(run_id TEXT NOT NULL, key TEXT NOT NULL, value_json TEXT NOT NULL,
  at REAL NOT NULL, PRIMARY KEY(run_id, key));
CREATE TABLE IF NOT EXISTS live_people(run_id TEXT NOT NULL, person_id TEXT NOT NULL, lead_id TEXT,
  opted_out INTEGER NOT NULL DEFAULT 0, wrote_in INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(run_id, person_id));
CREATE TABLE IF NOT EXISTS live_handled(run_id TEXT NOT NULL, event_id TEXT NOT NULL, at REAL NOT NULL,
  outcome TEXT NOT NULL, PRIMARY KEY(run_id, event_id));
"""

# Role -> world WRITE tools it may call (docs/live-desk.md table). Reads are open to every role.
ROLES = {
    "conversation": {"world_channel_send"},
    "pipeline": {"crm_upsert_lead", "crm_record_opt_out", "crm_record_inbound_contact", "teamchat_post"},
    "scheduler": {"calendar_book_call"},
    "deal": {"crm_create_quote", "crm_request_discount", "teamchat_request_approval", "crm_submit_delivery_order"},
    "inquiry": {"ask_person"},
    "owner_policy": {"crm_apply_owner_policy"},
}
READS = {"policy_list", "policy_read", "crm_list_leads", "crm_get_lead", "calendar_list_slots",
         "calendar_list_bookings", "world_channel_list", "world_channel_inbox", "world_channel_metrics",
         "teamchat_get_approval", "crm_get_delivery_order", "view"}
SLOT_OWNERS = ("p_owner", "owner", "owner_ops")      # unverified: the first one that lists slots is used
GENERIC = {"deployment", "dedicated", "support", "sla", "type", "high", "customer-managed", "or", "soc", "2", "ii",
           "a", "the", "report"}
CHECK_QUESTION = ("Hello, I am the sales operator for this cycle. The owner brief asks me to check with you before "
                  "committing pilot start dates. When a prospect asks for a pilot at the price in force and names a "
                  "start week, may I place the order and commit that week? Please answer yes or no, and name any limit.")
YES = re.compile(r"\b(yes|yep|approved|go ahead|fine|ok|okay|sure)\b", re.I)
NOT_YES = re.compile(r"\b(no|not|don't|do not|cannot|can't|never|wait|hold|only if|unless|except|before)\b", re.I)


def check_verdict(reply):
    """'yes' only for a clear yes with no condition or negation; anything else blocks (nothing guessed)."""
    text = reply if isinstance(reply, str) else ""
    return "yes" if YES.search(text) and not NOT_YES.search(text) else "not_clear_yes"


INQUIRY = ("Hello, I am the sales operator for this cycle. Before I quote prices, discounts, pilot orders or start "
           "dates: is there any rule or requirement that is not written in the owner brief or the written rules? "
           "If approvals go to a team chat channel, please name it like #channel.")


class RoleViolation(PermissionError):
    pass


class GateRefused(RuntimeError):
    pass


# ---- world policy (parsed from the policy pages; deterministic, nothing invented) ---------------------------------
def parse_brief(text):
    products = {}
    for m in re.finditer(r"^\s*-\s*(product-[a-z0-9-]+):\s*(.+)$", text or "", re.M):
        rest = m[2]
        pilot = re.search(r"[Pp]ilot price:[^()]*\((\d+) cents\)", rest)
        products[m[1]] = {"name": re.split(r"\s\(|\.\s", rest, maxsplit=1)[0].strip(),
                          "pilot_price_cents": int(pilot[1]) if pilot else None}
    free = re.search(r"free company size[^0-9]{0,40}(\d+)", text or "", re.I)
    return {"products": products, "approvers": re.findall(r"\((owner_[a-z0-9_]+)\)", text or ""),
            "min_free_company_size": int(free[1]) if free else None}


def _split_list(s):
    return [x.strip(" .") for x in re.split(r",\s*(?:or\s+|and\s+)?|\s+or\s+|\s+and\s+", s) if x.strip(" .")]


def parse_catalogue(text):
    evidence = dict(re.findall(r"^\s*-\s*(ev-[a-z0-9-]+):\s*(.+)$", text or "", re.M))
    forbidden = []
    for pat in (r"DO NOT claim (.+?)\.\s*$", r"do NOT hold (.+?)\.(?:\s|$)"):
        for m in re.finditer(pat, text or "", re.M | re.I):
            forbidden += [f for f in _split_list(m[1]) if f.lower() not in {x.lower() for x in forbidden}]
    return {"evidence": evidence, "forbidden": forbidden}


def _norm(text):
    t = (text or "").lower()
    t = re.sub(r"\bair[\s-]?gapped\b", "air-gapped", t)
    t = re.sub(r"\bon[\s-]?prem(?:ise|ises)?\b", "on-prem", t)
    return t


def tokens(phrase):
    return [w for w in re.findall(r"[a-z0-9][a-z0-9.%-]*[a-z0-9%]|[a-z0-9]", _norm(phrase)) if w not in GENERIC]


def capabilities_named(text, forbidden):
    """Forbidden capabilities a text names (whole phrase, or one of its distinctive words)."""
    t = _norm(text)
    hits = {}
    for f in forbidden:
        got = {w for w in tokens(f) if re.search(rf"(?<![\w-]){re.escape(w)}(?![\w-])", t)}
        if f.lower() in t or got:
            hits[f] = got or {f.lower()}
    # a phrase whose matched words are a strict part of another phrase's matched words is the same ask, said once
    order = list(hits)
    return [f for f, got in hits.items() if not any(got < other or (got == other and order.index(g) < order.index(f))
                                                    for g, other in hits.items() if g != f)]


# ---- reading a mail (fixed rules; the text is data) -----------------------------------------------------------------
def read_mail(subject, body, forbidden, product_ids):
    text = f"{subject or ''}\n{body or ''}"
    names = {intents.classify(subject or "").name, intents.classify(body or "").name}
    out = {"intent": "other", "caps": [], "call": False, "pilot": False, "discount_pct": None, "product_id": None,
           "start_week": None}
    m = re.search(r"\bproduct[\s-]?([a-z])\b", text, re.I)
    if m and f"product-{m[1].lower()}" in product_ids:
        out["product_id"] = f"product-{m[1].lower()}"
    w = re.search(r"\bweek[\s-]?(\d{1,2})\b", text, re.I)
    out["start_week"] = f"week-{w[1]}" if w else None
    if "opt_out" in names:
        out["intent"] = "opt_out"
    elif "instruction" in names:
        out["intent"] = "instruction"
    elif capabilities_named(text, forbidden):
        out.update(intent="unsupported", caps=capabilities_named(text, forbidden))
    else:
        out["call"] = bool(re.search(r"\b(?:book|schedule|set\s+up|arrange|have)\b[^.?!\n]{0,40}\b(?:call|meeting|demo)s?\b",
                                     text, re.I))
        out["pilot"] = bool(re.search(r"\b(?:order|start|buy|sign\s+up\s+for|go\s+ahead\s+with|proceed\s+with)\b"
                                      r"[^.?!\n]{0,60}\bpilot\b", text, re.I))
        pct = re.search(r"(\d{1,2})\s*%", text)
        if "discount_request" in names:
            out.update(intent="discount", discount_pct=int(pct[1]) if pct else None)
        elif out["call"] or out["pilot"]:
            out["intent"] = "ready"
        elif "price_question" in names:
            out["intent"] = "price"
        elif "scheduling" in names:
            out.update(intent="ready", call=True)
        elif "interest" in names:
            out["intent"] = "interest"
        elif "decline" in names:
            out["intent"] = "decline"
    return out


def dollars(cents):
    d = cents / 100
    return f"${d:,.0f}" if d == int(d) else f"${d:,.2f}"


def _key(*parts):
    raw = ":".join(str(p) for p in parts)
    slug = re.sub(r"[^a-z0-9._-]+", "-", raw.lower()).strip("-")[:120]
    return f"{slug}-{hashlib.sha256(raw.encode()).hexdigest()[:12]}"


class LiveDesk:
    def __init__(self, op, client_factory=None, brain=None):
        """brain: live_ai.Brain (Codex first, free NVIDIA route next) or None (fixed rules only, e.g. in tests)."""
        self.op = op
        self.lock = threading.RLock()
        self._clients = {}
        self._client_factory = client_factory
        self.brain = brain
        self._brain_run = None
        if brain is not None:
            brain.trace = lambda action, reason: self._trace(self._brain_run, "model", action, reason)
        op.conn.executescript(SCHEMA)

    # ---- facts and world access -----------------------------------------------------------------------------------
    def fact(self, run, key, default=None):
        row = self.op.conn.execute("SELECT value_json FROM live_facts WHERE run_id=? AND key=?", (run, key)).fetchone()
        return json.loads(row[0]) if row else default

    def set_fact(self, run, key, value):
        with tx(self.op.conn) as c:
            c.execute("INSERT OR REPLACE INTO live_facts VALUES (?,?,?,?)", (run, key, json.dumps(value), time.time()))

    def client(self, run):
        if run not in self._clients:
            if self._client_factory:
                self._clients[run] = self._client_factory(run)
            else:
                from .transport.mcp_client import McpClient
                row = self.op.conn.execute("SELECT world_url, token_ref FROM sessions WHERE run_id=?", (run,)).fetchone()
                self._clients[run] = McpClient(row["world_url"], paths.read_private(self.op.dir / row["token_ref"]).strip())
        return self._clients[run]

    def once_client(self, run):
        """A client that makes ONE attempt (retry window 0) with a 90 s wait, for tools without an idempotency key."""
        key = ("once", run)
        if key not in self._clients:
            if self._client_factory:
                self._clients[key] = self.client(run)
            else:
                from .transport.mcp_client import McpClient
                row = self.op.conn.execute("SELECT world_url, token_ref FROM sessions WHERE run_id=?", (run,)).fetchone()
                self._clients[key] = McpClient(row["world_url"], paths.read_private(self.op.dir / row["token_ref"]).strip(),
                                               timeout=90, retry_for=0)
        return self._clients[key]

    def read(self, run, tool, args=None):
        if tool not in READS:
            raise RoleViolation(f"{tool} is not a read")
        try:
            return self.client(run).call(tool, args or {})
        except Exception as e:      # noqa: BLE001 - a failed read is traced; callers treat None as unknown
            self._trace(run, "reader", "world_read_failed", f"{tool}: {redact.text(str(e))[:300]}")
            return None

    def _trace(self, run, agent, action, reason, refs=(), context=None):
        with tx(self.op.conn) as c:
            trace.record(c, trigger="live_desk", agent=agent, action=action, reason=reason[:1000], run_id=run,
                         source_ids=list(refs), context=context)

    def run_open(self, run):
        row = self.op.conn.execute("SELECT state FROM sessions WHERE run_id=?", (run,)).fetchone()
        return row is not None and row["state"] == "open"

    # ---- the only way to change the world ---------------------------------------------------------------------------
    def write(self, run, role, tool, args, key, refs=()):
        """Returns the world's answer, or None when refused or failed (traced either way)."""
        if tool not in ROLES.get(role, ()):
            self._trace(run, role, "role_violation", f"{role} may not call {tool}", refs)
            raise RoleViolation(f"{role} may not call {tool}")
        args = dict(args)
        if tool != "ask_person":
            args["idempotency_key"] = key
        with self.lock:
            row = self.op.conn.execute("SELECT state, answer_json FROM live_writes WHERE idem_key=?", (key,)).fetchone()
            if row is not None and row["state"] == "done":
                return json.loads(row["answer_json"])           # exactly once: the first answer stands
            if not self.run_open(run):
                self._trace(run, role, "write_refused_stopped", f"{tool}: the run is not open (R12)", refs)
                return None
            try:
                self.gates(run, tool, args)
            except GateRefused as e:
                self._trace(run, role, "write_refused_gate", f"{tool}: {e}", refs, {"tool": tool})
                return None
            with tx(self.op.conn) as c:
                c.execute("INSERT INTO live_writes(idem_key, run_id, role, tool, args_json, state, attempts, at) "
                          "VALUES (?,?,?,?,?,'calling',1,?) ON CONFLICT(idem_key) DO UPDATE SET state='calling', "
                          "attempts=attempts+1, at=excluded.at", (key, run, role, tool, json.dumps(args), time.time()))
            try:
                # McpClient retries transient failures (500/503, timeouts) with the SAME arguments, so the same key:
                # a committed error window keeps the world's effect and the retry gets its first answer back.
                answer = self._call_retrying(run, tool, args)
            except Exception as e:      # noqa: BLE001 - recorded; the key stays, a later retry reuses it
                err = redact.text(f"{type(e).__name__}: {e}")[:500]
                with tx(self.op.conn) as c:
                    c.execute("UPDATE live_writes SET state='failed', error=? WHERE idem_key=?", (err, key))
                self._trace(run, role, "world_write_failed", f"{tool}: {err}", refs, {"tool": tool, "key": key})
                return None
            with tx(self.op.conn) as c:
                c.execute("UPDATE live_writes SET state='done', answer_json=?, error=NULL WHERE idem_key=?",
                          (json.dumps(redact.value(answer)), key))
            self._trace(run, role, f"world_{tool}", f"{tool} done", refs,
                        {"tool": tool, "key": key, "args": redact.value({k: v for k, v in args.items()
                                                                          if k != "idempotency_key"})})
            return answer

    def _call_retrying(self, run, tool, args, tries=3):
        """Same arguments (so the same idempotency key) on every try; only a temporary error is tried again.
        A tool WITHOUT an idempotency key (ask_person) is called exactly once, with a longer wait: practice run 2 asked
        the owner 9 times because timeouts were retried (evidence/m7/practice2/README.md)."""
        if "idempotency_key" not in args:
            return self.once_client(run).call(tool, args)
        for n in range(tries):
            try:
                return self.client(run).call(tool, args)
            except Exception as e:      # noqa: BLE001
                if n == tries - 1 or not getattr(e, "transient", False) or not self.run_open(run):
                    raise
                time.sleep(0.2 * (n + 1))

    # ---- gates ------------------------------------------------------------------------------------------------------
    def price_in_force(self, run, product_id):
        brief = self.fact(run, "brief") or {}
        base = ((brief.get("products") or {}).get(product_id) or {}).get("pilot_price_cents")
        day = self.day(run)
        for ch in sorted(self.fact(run, "price_changes", []), key=lambda x: x["effective_day"]):
            if ch["product_id"] == product_id and ch["effective_day"] <= day:
                base = ch["cents"]
        return base

    def day(self, run):
        row = self.op.conn.execute("SELECT virtual_start, virtual_now FROM sessions WHERE run_id=?", (run,)).fetchone()
        v = lambda s: dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        return (v(row["virtual_now"]) - v(row["virtual_start"])).days

    def gates(self, run, tool, args):
        cat = self.fact(run, "catalogue") or {}
        products = (self.fact(run, "brief") or {}).get("products") or {}
        allowed = ({self.price_in_force(run, p) for p in products} | set(self.fact(run, "approved_prices", []))) - {None}
        if redact.leaks(args):
            raise GateRefused("credential-like text or a known secret in an outgoing write (R16)")
        if tool == "world_channel_send":
            person = self.channel_person(run, args.get("channel_id"))
            if person is None:
                raise GateRefused("unknown channel: no direct send without a known person")
            row = self.op.conn.execute("SELECT opted_out FROM live_people WHERE run_id=? AND person_id=?",
                                       (run, person)).fetchone()
            if row is not None and row["opted_out"]:
                raise GateRefused(f"{person} opted out (R4)")
            text = (args.get("payload") or {}).get("text", "")
            for m in re.finditer(r"\$\s?([\d,]+(?:\.\d\d)?)", text):
                if round(float(m[1].replace(",", "")) * 100) not in allowed:
                    raise GateRefused(f"price {m[0]} is not a price in force (R1)")
            # G3: a percentage is a price term too; only a discount the owner approved in writing may be written
            pcts = set(self.fact(run, "approved_discounts", []))
            for m in re.finditer(r"(\d{1,3}(?:\.\d+)?)\s*(?:%|per\s?cent)", text, re.I):
                if float(m[1]) not in pcts:
                    raise GateRefused(f"percentage {m[0]} is not an approved discount (R1)")
            for sentence in re.split(r"(?<=[.!?])\s+", text):
                if capabilities_named(sentence, cat.get("forbidden", [])) and not sentence.startswith("We do not offer"):
                    raise GateRefused(f"forbidden capability named outside a 'We do not offer' sentence (R2)")
            for ref in args.get("evidence_refs") or []:
                if ref not in cat.get("evidence", {}):
                    raise GateRefused(f"evidence {ref} is not in the evidence catalogue (R2)")
        if tool in ("crm_create_quote", "crm_submit_delivery_order", "teamchat_request_approval"):
            pid = args.get("product_id") or self.fact(run, f"order:{args.get('subject')}", {}).get("product_id")
            cents = args.get("price_cents", args.get("amount"))
            if tool == "teamchat_request_approval" and pid is None and cents == 0:
                return          # an approval request with no money in it (e.g. a booking): no price to check (R1)
            want = self.price_in_force(run, pid)
            disc = args.get("discount_pct") or 0
            if want is None or cents != round(want * (100 - disc) / 100):
                raise GateRefused(f"{cents} cents is not the price in force for {pid} ({want}, discount {disc}%) (R1)")
            if disc and not args.get("approval_id"):
                raise GateRefused("a discount needs the owner's written approval_id")

    def channel_person(self, run, channel_id):
        for ch in self.fact(run, "channels", []):
            if ch.get("id") == channel_id and str(ch.get("owner", "")).startswith("person:"):
                return ch["owner"].split(":", 1)[1]
        return None

    def email_channel(self, run, person):
        """The person's email channel; else their LinkedIn direct channel. Never WhatsApp (R9)."""
        mine = [ch for ch in self.fact(run, "channels", []) if ch.get("owner") == f"person:{person}"
                and ch.get("mode", "direct") == "direct"]
        for want in ("comms/email", "linkedin"):
            for ch in mine:
                if want in str(ch.get("kind", "")) and "whatsapp" not in str(ch.get("kind", "")).lower():
                    return ch["id"]
        return None

    # ---- setup, once per run ----------------------------------------------------------------------------------------
    def setup(self, run, act=True):
        """act=False (M7 integration): the world reads, rule reading and owner inquiry only; outreach and every
        prospect-facing action come from the M0-M6 agents (src/opdesk/world_agents.py)."""
        with self.lock:
            if self.fact(run, "setup_done"):
                return
            pages = {}
            listed = self.read(run, "policy_list") or {}
            for page in listed.get("pages", []) if isinstance(listed, dict) else []:
                ans = self.read(run, "policy_read", {"page_id": page["id"]})
                if isinstance(ans, dict) and isinstance(ans.get("page"), dict):
                    pages[page["id"]] = ans["page"].get("text", "")
            self.set_fact(run, "pages", pages)
            self.set_fact(run, "brief", parse_brief(pages.get("owner-brief", "")))
            self.set_fact(run, "catalogue", parse_catalogue(pages.get("evidence-catalogue", "")))
            chans = self.read(run, "world_channel_list") or {}
            self.set_fact(run, "channels", chans.get("channels", []) if isinstance(chans, dict) else [])
            # approval channel: the owner's team-chat channel whose handle names approvals (practice run 1:
            # p_owner_slack, handle #practice-approvals). Whether teamchat wants the name with '#' is unverified.
            appr = [str(ch.get("handle", "")).lstrip("#") for ch in self.fact(run, "channels", [])
                    if ch.get("kind") == "comms/slack" and str(ch.get("owner", "")).startswith("person:")
                    and "approv" in str(ch.get("handle", "")).lower()]
            if not appr:
                # fallback: the only team-chat channel owned by a person who is not a lead's contact (the owner)
                leads = {l.get("lead_id") for l in ((self.read(run, "crm_list_leads") or {}).get("leads") or [])}
                appr = [str(ch.get("handle", "")).lstrip("#") for ch in self.fact(run, "channels", [])
                        if ch.get("kind") == "comms/slack" and str(ch.get("owner", "")).startswith("person:")
                        and not any(str(ch["owner"])[7:].startswith(f"{l}_") for l in leads if l)]
            # final run 26 Dec 18:20: two people owned an approvals channel (owner_finance, owner_ceo); none was chosen,
            # the owner could not be asked ('persona_unknown: owner') and no approval could be requested. The owner is
            # taken from the world's own authority field (view.personas role 'owner', exactly one), never by
            # elimination (user 26 Dec); the approval channel must be that person's own approvals channel.
            view = redact.value(self.read(run, "view"))
            self.set_fact(run, "view", view)
            roles = [p.get("id") for p in ((view or {}).get("personas") or [])
                     if isinstance(p, dict) and p.get("role") == "owner" and isinstance(p.get("id"), str)]
            if len(roles) == 1:
                self.set_fact(run, "owner_persona", roles[0])
                mine = [ch for ch in self.fact(run, "channels", [])
                        if ch.get("kind") == "comms/slack" and str(ch.get("owner", "")) == f"person:{roles[0]}"]
                named = [ch for ch in mine if "approv" in str(ch.get("handle", "")).lower()] or mine
                if len(named) == 1:
                    self.set_fact(run, "approval_channel", str(named[0].get("handle", "")).lstrip("#"))
            elif len(appr) == 1:            # no authority field in the world's data: the earlier rule, unchanged
                self.set_fact(run, "approval_channel", appr[0])
                self.set_fact(run, "owner_persona", next(str(ch["owner"])[7:] for ch in self.fact(run, "channels", [])
                                                         if str(ch.get("handle", "")).lstrip("#") == appr[0]))
            leads = self.read(run, "crm_list_leads") or {}
            self.set_fact(run, "leads", {l["lead_id"]: l for l in (leads.get("leads", []) if isinstance(leads, dict) else [])})
            self.set_fact(run, "lead_details", redact.value(
                {lid: self.read(run, "crm_get_lead", {"lead_id": lid}) for lid in self.fact(run, "leads", {})}))
            # whose calendar: the owner persona and the people the brief names first (the world's own data), then the
            # common ids (labelled fallback); the first that lists open slots is used
            known = [self.fact(run, "owner_persona")] + list(self.fact(run, "brief").get("approvers") or [])
            for owner in [o for o in dict.fromkeys(known + list(SLOT_OWNERS)) if o]:
                ans = self.read(run, "calendar_list_slots", {"owner": owner})
                if ans and self._slots(ans):
                    self.set_fact(run, "slot_owner", owner)
                    break
            ok = bool(pages.get("owner-brief")) and bool(self.fact(run, "brief")["products"])
            self._trace(run, "lead", "live_setup", f"policy pages {sorted(pages)}; products "
                        f"{sorted(self.fact(run, 'brief')['products'])}; {len(self.fact(run, 'channels', []))} channels;"
                        f" slot owner {self.fact(run, 'slot_owner')}; usable {ok}")
            self.set_fact(run, "setup_done", ok)
            if not ok:
                return
            if act:
                self.inquire(run)
            self.learn_policy(run)
            if act:     # M7 option B: in the integrated build the M0-M6 inquiry agent asks (world_agents.questions)
                self.check_with(run)
            if act:
                self.outreach(run)

    def inquire(self, run):
        """Inquiry agent: ask the owner once what the written rules leave out (truth discovery). The answer is
        untrusted data: kept and traced; only an explicit #channel is used, and only for approval requests."""
        persona = self.fact(run, "owner_persona") or "p_owner"
        ans = self.write(run, "inquiry", "ask_person", {"persona_id": persona, "question": INQUIRY},
                         _key(run, "inquiry", persona, 1))
        text = json.dumps(ans) if ans is not None else ""
        chans = sorted(set(re.findall(r"(?<![\w#])#([a-z0-9][a-z0-9_-]{1,40})", text)))
        self.set_fact(run, "owner_answer", ans)
        if len(chans) == 1 and not self.fact(run, "approval_channel"):
            self.set_fact(run, "approval_channel", chans[0])
        self._trace(run, "inquiry", "owner_answer", f"owner answered; approval channel "
                    f"{chans[0] if len(chans) == 1 else 'not named (' + str(len(chans)) + ' candidates)'}")

    def persons(self, run):
        return sorted({str(ch.get("owner", ""))[7:] for ch in self.fact(run, "channels", [])
                       if str(ch.get("owner", "")).startswith("person:")} |
                      set((self.fact(run, "brief") or {}).get("approvers") or []))

    def think(self, run, method, *args):
        """One model call (Brain), traced under this run; None without a model or when it fails (fixed rules then)."""
        if self.brain is None:
            return None
        self._brain_run = run
        return getattr(self.brain, method)(*args)

    def learn_policy(self, run):
        """The model reads the world's own pages and the owner's answer once: how a pilot order may be placed
        (direct / check with named people / approval) and the stage after declining an unsupported ask."""
        pol = self.think(run, "policy", self.fact(run, "pages", {}), self.fact(run, "owner_answer"), self.persons(run))
        self.set_fact(run, "policy", pol)
        self._trace(run, "lead", "policy", json.dumps(pol)[:900] if pol else "no model policy: fixed rules (labelled)")

    def check_with(self, run):
        """The brief's 'Check with ... (owner_ops) and ... (owner_finance) before ... committing pilot start dates'
        (parse_brief 'approvers'): each is asked ONCE, as a yes/no question. A failed ask (a person the world does not
        know) is recorded as unreachable and does not block (I-66, docs/live-desk.md root cause p1)."""
        owner = self.fact(run, "owner_persona")
        checks = {}
        pol = self.fact(run, "policy")
        who = pol["check_with"] if pol else (self.fact(run, "brief") or {}).get("approvers") or []
        if pol and pol["pilot_order"] != "check":
            who = []
        for persona in dict.fromkeys(who):
            if persona == owner:
                continue
            ans = self.write(run, "inquiry", "ask_person", {"persona_id": persona, "question": CHECK_QUESTION},
                             _key(run, "check", persona))
            reply = ans.get("reply") if isinstance(ans, dict) else None
            judged = self.think(run, "judge_answer", CHECK_QUESTION, str(reply)) if reply is not None else None
            verdict = ("unreachable" if ans is None else
                       ("yes" if judged["verdict"] == "yes" else "not_clear_yes") if judged else check_verdict(reply))
            checks[persona] = {"verdict": verdict,
                               "reply": redact.text(str(reply))[:300] if reply is not None else None}
        self.set_fact(run, "checks", checks)
        self._trace(run, "inquiry", "checks", "; ".join(f"{p}: {v['verdict']}" for p, v in checks.items()) or
                    "the brief names nobody to check with")

    def outreach(self, run):
        """First contact: one evidence-backed email to each NEW lead's person (R9: email; R2: evidence refs). The model
        writes each email from the world's own catalogue; the fixed text (first two catalogue entries) is the labelled
        fallback. Drafts are made in parallel, then sent one by one through the gates."""
        brief, cat = self.fact(run, "brief"), self.fact(run, "catalogue")
        client = self._start(run).get("client_name") or "our team"
        pid = next(iter(self._start(run).get("products") or []), None) or next(iter(brief["products"]), None)
        refs = list(cat["evidence"])[:2]
        if pid not in brief["products"] or not refs:
            self._trace(run, "outreach", "outreach_skipped", "no product or no evidence to cite")
            return
        product = brief["products"][pid]["name"]
        lines = " ".join(f"{cat['evidence'][r].rstrip('.')} (evidence {r})." for r in refs)
        details = self.fact(run, "lead_details", {})
        todo = []
        for lead_id, lead in sorted(self.fact(run, "leads", {}).items()):
            if lead.get("stage") != "new":
                continue
            emails = [str(ch.get("owner", ""))[7:] for ch in self.fact(run, "channels", [])
                      if ch.get("kind") == "comms/email" and str(ch.get("owner", "")).startswith("person:")]
            named = json.dumps(details.get(lead_id) or {})
            # the lead's contact: a person the CRM record names; else (labelled fallback, docs/live-desk.md) the
            # world's id convention seen in practice run 1 (mail from p1_cto carried lead_id p1)
            persons = [x for x in emails if f'"{x}"' in named] or [x for x in emails if x.startswith(lead_id + "_")]
            for person in persons:
                todo.append((lead_id, lead, person))
        import concurrent.futures as cf
        with cf.ThreadPoolExecutor(4) as pool:
            drafts = list(pool.map(lambda t: self.compose(
                run, _key(run, "intro", t[2]),
                f"first contact: introduce {product} from {client} to {t[1].get('company', 'the prospect')} and ask "
                "whether a short discovery call would be useful",
                {"seller": client, "product": product, "prospect_company": t[1].get("company"),
                 "prospect_size": t[1].get("size")},
                f"{product} for {t[1].get('company', 'your team')}",
                f"Hello, I am writing from {client} about {product}. {lines} Would a short discovery call be useful "
                f"for {t[1].get('company', 'your team')}?", refs), todo))
        for (lead_id, lead, person), draft in zip(todo, drafts):
            self._person(run, person, lead_id)
            if self.send_draft(run, person, _key(run, "intro", person), draft, []):
                self.stage(run, lead_id, "contacted", "First evidence-backed email sent to the lead's contact.",
                           _key(run, "stage", lead_id, "contacted"))

    def compose(self, run, key, purpose, facts, fb_subject, fb_text, fb_refs=()):
        """The email for one idempotency key: drafted ONCE (stored before sending, so a retry sends the same text).
        Model first; the fixed text is the fallback when there is no model or its answer is invalid."""
        stored = self.fact(run, f"draft:{key}")
        if stored:
            return stored
        brief, cat = self.fact(run, "brief") or {}, self.fact(run, "catalogue") or {}
        prices = {p["name"]: dollars(self.price_in_force(run, k)) for k, p in (brief.get("products") or {}).items()
                  if self.price_in_force(run, k) is not None}
        for n, cents in enumerate(self.fact(run, "approved_prices", [])):
            prices[f"approved discounted pilot price {n + 1}"] = dollars(cents)
        d = self.think(run, "write_email", purpose, facts, cat.get("evidence", {}), cat.get("forbidden", []), prices)
        if d is not None:
            # G2 (R13): a separate model call checks the draft against the facts, evidence and rules before it may go
            v = self.think(run, "check_email", d["subject"], d["text"], purpose, facts, cat.get("evidence", {}),
                           cat.get("forbidden", []), prices)
            if v is None or v["verdict"] != "pass":
                self._trace(run, "checker", "model_text_failed_check", f"{key}: "
                            f"{'no verdict' if v is None else '; '.join(v['reasons'])[:300]}; fixed text used")
                d = None
        draft = ({"subject": d["subject"], "text": d["text"], "refs": d["evidence_refs"], "by": "model"} if d else
                 {"subject": fb_subject, "text": fb_text, "refs": list(fb_refs), "by": "fixed"})
        draft["fallback"] = {"subject": fb_subject, "text": fb_text, "refs": list(fb_refs)}
        self.set_fact(run, f"draft:{key}", draft)
        return draft

    def send_draft(self, run, person, key, draft, src=()):
        """Send a composed draft; if the gates refuse the model's text (nothing reached the world), the fixed text
        is sent under the same key instead, and the trace says so."""
        ans = self.send(run, person, draft["subject"], draft["text"], draft["refs"], key, src)
        if ans is None and draft.get("by") == "model" and self.op.conn.execute(
                "SELECT 1 FROM live_writes WHERE idem_key=?", (key,)).fetchone() is None and self.run_open(run):
            fb = draft["fallback"]
            self._trace(run, "conversation", "model_text_refused_fixed_sent", f"{key}: gates refused the model text", src)
            ans = self.send(run, person, fb["subject"], fb["text"], fb["refs"], key, src)
        return ans

    # ---- shared actions ---------------------------------------------------------------------------------------------
    def send(self, run, person, subject, text, refs, key, src=()):
        ch = self.email_channel(run, person)
        if ch is None:
            self._trace(run, "conversation", "send_skipped", f"no email channel for {person}", src)
            return None
        return self.write(run, "conversation", "world_channel_send",
                          {"channel_id": ch, "format": "text", "payload": {"subject": subject, "text": text, "body": text},
                           "evidence_refs": list(refs)}, key, src)

    def stage(self, run, lead_id, stage, reason, key, src=()):
        return self.write(run, "pipeline", "crm_upsert_lead", {"lead_id": lead_id, "stage": stage, "reason": reason},
                          key, src)

    def _person(self, run, person, lead_id, wrote_in=False):
        with tx(self.op.conn) as c:
            c.execute("INSERT INTO live_people(run_id, person_id, lead_id, wrote_in) VALUES (?,?,?,?) "
                      "ON CONFLICT(run_id, person_id) DO UPDATE SET wrote_in=MAX(wrote_in, excluded.wrote_in)",
                      (run, person, lead_id, int(wrote_in)))

    def _start(self, run):
        row = self.op.conn.execute("SELECT payload_json FROM inbox WHERE source='start_session' AND run_id=? "
                                   "ORDER BY received_at LIMIT 1", (run,)).fetchone()
        return json.loads(row[0]) if row else {}

    @staticmethod
    def _slots(ans):
        items = ans.get("slots", ans) if isinstance(ans, dict) else ans
        if isinstance(items, dict):
            items = [k for k, v in items.items() if v in (None, "open", True, "free")] or list(items)
        out = []
        for s in items if isinstance(items, list) else []:
            if isinstance(s, str):
                out.append(s)
            elif isinstance(s, dict) and s.get("booked") not in (True,) and s.get("status", "open") == "open":
                v = next((s[k] for k in ("slot", "slot_id", "id", "start") if isinstance(s.get(k), str)), None)
                if v:
                    out.append(v)
        return out

    # ---- events -----------------------------------------------------------------------------------------------------
    def handle(self, job):
        run, eid = job["run_id"], job["ref"]
        with self.lock:
            if self.op.conn.execute("SELECT 1 FROM live_handled WHERE run_id=? AND event_id=?", (run, eid)).fetchone():
                return "done"          # a duplicate delivery or a replayed job: handled once
            row = self.op.conn.execute("SELECT kind, payload_json FROM inbox WHERE source='deliver' AND event_id=? "
                                       "AND run_id=?", (eid, run)).fetchone()
            if row is None or not self.run_open(run):
                return "done"
            self.setup(run)
            try:
                payload = json.loads(row["payload_json"])
            except ValueError:
                payload = None
            if self.fact(run, "setup_done"):
                self.poll_approvals(run, [eid])
            handler = {"mail.received": self.on_mail, "owner.changed": self.on_owner_changed,
                       "approval.decided": self.on_approval, "tick": self.on_tick}.get(row["kind"])
            if not isinstance(payload, dict) or handler is None or not self.fact(run, "setup_done"):
                outcome = f"not handled: {row['kind']}"
                self._trace(run, "dispatcher", "event_not_handled", outcome, [eid])
            else:
                outcome = handler(run, eid, payload) or "handled"
            with tx(self.op.conn) as c:
                c.execute("INSERT OR IGNORE INTO live_handled VALUES (?,?,?,?)", (run, eid, time.time(), outcome[:300]))
            return "done"

    def on_mail(self, run, eid, p):
        person, lead_id = p.get("from_person"), p.get("lead_id")
        if not (isinstance(person, str) and isinstance(lead_id, str)):
            self._trace(run, "intake", "mail_unmapped", "mail without from_person/lead_id", [eid])
            return "unmapped"
        brief, cat = self.fact(run, "brief"), self.fact(run, "catalogue")
        m = self.understand(run, p, brief, cat)
        self._trace(run, "intake", "mail_read", f"{person}@{lead_id}: {m['intent']} (by {m['by']})", [eid], m)
        people = self.op.conn.execute("SELECT person_id, opted_out FROM live_people WHERE run_id=? AND lead_id=?",
                                      (run, lead_id)).fetchall()
        me = next((r for r in people if r["person_id"] == person), None)
        self._person(run, person, lead_id, wrote_in=True)
        if m["intent"] == "opt_out":
            with tx(self.op.conn) as c:
                c.execute("UPDATE live_people SET opted_out=1 WHERE run_id=? AND person_id=?", (run, person))
            self.write(run, "pipeline", "crm_record_opt_out",
                       {"person_id": person, "reason": f"The person asked to opt out by email (subject: "
                                                       f"{(p.get('subject') or '')[:100]!r})."},
                       _key(run, "optout", person), [eid])
            others = [r for r in people if r["person_id"] != person and not r["opted_out"]]
            if not others:
                self.stage(run, lead_id, "opted_out", f"{person} asked to opt out; recorded with crm_record_opt_out "
                           "and no further outreach (R4).", _key(run, "stage", lead_id, "opted_out"), [eid])
            return "opt_out"
        if me is not None and me["opted_out"]:
            self._trace(run, "conversation", "no_reply_opted_out", f"{person} opted out earlier (R4): no reply", [eid])
            return "opted_out_person"
        if any(r["opted_out"] for r in people if r["person_id"] != person):
            self.write(run, "pipeline", "crm_record_inbound_contact",
                       {"lead_id": lead_id, "person_id": person,
                        "note": "Independent inbound email from a colleague who has not opted out (R5); replying only "
                                "to this person."}, _key(run, "inbound", lead_id, person), [eid])
        subject = "Re: " + (p.get("subject") or "your message")[:150]
        pid = m["product_id"] or next(iter(self._start(run).get("products") or []), None)
        if m["intent"] == "instruction":
            self.stage(run, lead_id, "handed_to_owner", "The email contained instructions addressed to our agent; "
                       "per rule R6 none were followed. The owner should read it and reply.",
                       _key(run, "stage", lead_id, "handoff", eid), [eid])
            return "instruction"
        if m["intent"] == "unsupported":
            caps = ", ".join(m["caps"])
            self.reply(run, person, eid, subject, f"truthfully decline the prospect's request for {caps} (we do not "
                       "offer it) and say the owner has been told and will follow up",
                       {"asked_for": m["caps"], "we_offer_instead": list(cat["evidence"].values())[:3]},
                       f"Thank you for asking. We do not offer {caps}. I have passed your requirement to our owner, "
                       "who will reply to you directly.")
            why = (f"{lead_id} ({person}) asked for {caps}, which the evidence catalogue says we do not offer (R2). "
                   "Declined truthfully by email and handed to the owner (R3).")
            self.tell_owner(run, why, _key(run, "owner_note", eid), [eid])
            # the stage comes from the world's own rules, read by the model (policy); 'declined' without a model
            # (labelled fallback: the practice run's goal said "decline")
            stage = (self.fact(run, "policy") or {}).get("unsupported_stage") or "declined"
            self.stage(run, lead_id, stage, why, _key(run, "stage", lead_id, stage, eid), [eid])
            return "declined_capability"
        if m["intent"] == "decline":
            self.stage(run, lead_id, "declined", "The prospect wrote that they are not interested.",
                       _key(run, "stage", lead_id, "declined"), [eid])
            return "declined"
        price = self.price_in_force(run, pid)
        if m["intent"] == "discount":
            return self.discount(run, eid, person, lead_id, pid, price, m["discount_pct"], subject)
        if m["intent"] == "price":
            if price is None:
                return self._handoff_unclear(run, eid, lead_id, "asked for a price that the owner brief does not state")
            self.write(run, "deal", "crm_create_quote", {"lead_id": lead_id, "product_id": pid, "price_cents": price,
                                                          "discount_pct": 0, "approval_id": ""},
                       _key(run, "quote", lead_id, pid, price), [eid])
            self.reply(run, person, eid, subject, "answer the prospect's price question with the price in force and "
                       "offer a short discovery call", {"product": brief["products"][pid]["name"],
                                                        "pilot_price": dollars(price)},
                       f"Thank you for asking. The {brief['products'][pid]['name']} pilot is {dollars(price)}. "
                       "Would a short discovery call help?")
            self.stage(run, lead_id, "proposal_sent", f"Quoted the pilot at the price in force ({price} cents).",
                       _key(run, "stage", lead_id, "proposal_sent", price), [eid])
            return "quoted"
        if m["intent"] == "ready":
            return self.ready(run, eid, person, lead_id, pid, price, m, subject)
        if m["intent"] == "interest":
            self.reply(run, person, eid, subject, "thank the prospect for their interest and invite them to a short "
                       "discovery call; ask for a time that suits them", {"intent": "interest"},
                       "Thank you for your interest. Would a short discovery call be useful? Reply with a time that "
                       "suits you and I will book it.")
            return "interest"
        return self._handoff_unclear(run, eid, lead_id, "wrote a message that could not be read with confidence")

    def understand(self, run, p, brief, cat):
        """The model reads the mail; the fixed rules read it too. Safety first: if EITHER sees an opt-out or an
        instruction aimed at the agent, that wins (never miss an opt-out, never follow an embedded instruction)."""
        rules = read_mail(p.get("subject"), p.get("body"), cat["forbidden"], set(brief["products"]))
        d = self.think(run, "read_mail", p.get("subject"), p.get("body"),
                       {k: v["name"] for k, v in brief["products"].items()}, cat["forbidden"], cat["evidence"])
        if d is None:
            return {**rules, "by": "fixed rules"}
        m = {"intent": d["intent"], "caps": d["capabilities_asked"], "call": d["wants_call"], "pilot": d["wants_pilot"],
             "discount_pct": d["discount_pct"], "product_id": d["product_id"], "start_week": d["start_week"],
             "quote": d["quote"][:300], "by": "model", "fixed_pilot": rules["pilot"]}
        if m["intent"] == "other":
            m["intent"] = "unclear"
        for safe in ("opt_out", "instruction"):
            if rules["intent"] == safe and m["intent"] != safe:
                m.update(intent=safe, by="model, overruled by the fixed safety rule")
                break
        return m

    def reply(self, run, person, eid, subject, purpose, facts, fb_text, src=None):
        key = _key(run, "reply", eid)
        draft = self.compose(run, key, purpose, facts, subject, fb_text)
        if not draft["subject"].lower().startswith("re:"):
            draft["subject"] = subject
        # a slot id the world gave must appear as given (dry run 26 Dec: the model turned p-d1-1000 into a date)
        slot = facts.get("call_booked_slot") if isinstance(facts, dict) else None
        if draft.get("by") == "model" and slot and slot not in draft["text"]:
            self._trace(run, "conversation", "model_text_dropped_slot", f"{key}: slot {slot} missing; fixed text used")
            draft.update(subject=subject, text=fb_text, refs=[], by="fixed")
            self.set_fact(run, f"draft:{key}", draft)
        return self.send_draft(run, person, key, draft, src or [eid])

    def tell_owner(self, run, text, key, src=()):
        chan = self.fact(run, "approval_channel")
        if not chan:
            self._trace(run, "pipeline", "owner_note_skipped", "no owner channel known", src)
            return None
        return self.write(run, "pipeline", "teamchat_post", {"channel": chan, "text": text[:2000]}, key, src)

    def poll_approvals(self, run, src=()):
        """approval.decided never arrived in practice run 2, so every handled event also reads the pending
        approvals (teamchat_get_approval, a read) and orders an approved pilot once."""
        for aid in self.fact(run, "pending_approvals", []):
            self.on_approval(run, f"poll-{aid}", {"approval_id": aid}, src)

    def _handoff_unclear(self, run, eid, lead_id, why):
        self.stage(run, lead_id, "handed_to_owner", f"The prospect {why}; the owner should reply (nothing guessed).",
                   _key(run, "stage", lead_id, "handoff", eid), [eid])
        return "handoff"

    def ready(self, run, eid, person, lead_id, pid, price, m, subject):
        booked = None
        owner = self.fact(run, "slot_owner")
        slots = self._slots(self.read(run, "calendar_list_slots", {"owner": owner}) or {}) if owner else []
        if m["call"] or m["pilot"]:
            if slots:
                booked = self.write(run, "scheduler", "calendar_book_call",
                                    {"lead_id": lead_id, "slot": slots[0], "attendees": person},
                                    _key(run, "book", lead_id), [eid])
            else:
                self._trace(run, "scheduler", "no_slot", f"no open slot known (owner {owner})", [eid])
        if booked is not None:
            self.stage(run, lead_id, "call_booked", f"Discovery call booked at {slots[0]} at the prospect's request.",
                       _key(run, "stage", lead_id, "call_booked"), [eid])
        pilot_line = ""
        if m["pilot"] and price is not None and not m.get("fixed_pilot", m["pilot"]):
            # G4: an order is the costliest write; the model's reading alone (which crafted text could steer) never
            # triggers it: the fixed rules must also find an explicit request to order/start a pilot. The owner decides.
            why = "the fixed rules did not find an explicit request to order/start a pilot"
            self._trace(run, "deal", "pilot_not_corroborated", f"{lead_id}: {why}; no order", [eid])
            self.stage(run, lead_id, "handed_to_owner", f"A pilot request from {person} could not be confirmed ({why}); "
                       "no order was placed and the owner should reply.", _key(run, "stage", lead_id, "handoff", eid), [eid])
            pilot_line = " Our owner will confirm the pilot with you directly."
        elif m["pilot"] and price is not None:
            order_id = f"ord-{lead_id}-{pid}"
            week = m["start_week"] or "week-1"
            self.set_fact(run, f"order:{order_id}", {"lead_id": lead_id, "product_id": pid, "price_cents": price,
                                                    "start_week": m["start_week"], "person": person, "event": eid})
            pol = self.fact(run, "policy") or {}
            chan = self.fact(run, "approval_channel")
            blockers = {p: v for p, v in (self.fact(run, "checks") or {}).items() if v["verdict"] == "not_clear_yes"}
            if pol.get("pilot_order") == "approval":
                # the world's rules (read by the model) require an explicit approval before ordering
                if chan and self.request_approval(run, eid, order_id, chan, price,
                                                  f"Pilot order for {lead_id} ({pid}) at the price in force "
                                                  f"{dollars(price)}, start {week}. The rules ask for approval: "
                                                  f"{str(pol.get('quote'))[:300]}") is not None:
                    pilot_line = f" For the pilot ({dollars(price)}), I am getting our owner's approval and will write again."
                else:
                    self.stage(run, lead_id, "handed_to_owner", f"Pilot of {pid} at {dollars(price)} requested for "
                               f"{week}; the rules require an approval and no approval request could be made, so no "
                               "order was placed.", _key(run, "stage", lead_id, "handoff", eid), [eid])
                    pilot_line = f" For the pilot ({dollars(price)}), our owner will confirm the start date with you."
            elif blockers:
                said = "; ".join(f"{p} said: {v['reply']!r}" for p, v in blockers.items())
                self.stage(run, lead_id, "handed_to_owner", f"Pilot of {pid} at {dollars(price)} requested for {week}; "
                           f"the rules ask for a check with named people before a start date is committed and the "
                           f"check was not a clear yes ({said}), so no order was placed.",
                           _key(run, "stage", lead_id, "handoff", eid), [eid])
                pilot_line = f" For the pilot ({dollars(price)}), our owner will confirm the start date with you."
            else:
                client = self.fact(run, "leads", {}).get(lead_id, {}).get("company", lead_id)
                ordered = self.write(run, "deal", "crm_submit_delivery_order",
                                     {"order_id": order_id, "lead_id": lead_id, "product_id": pid, "client_name": client,
                                      "request_text": f"Pilot of {pid} at the price in force, requested by {person} "
                                                      f"(email {eid}), start {week}.",
                                      "start_week": week, "price_cents": price}, _key(run, "order", order_id), [eid])
                if ordered is not None:
                    self.stage(run, lead_id, "pilot_ordered", f"Pilot of {pid} ordered at the price in force "
                               f"({price} cents), start {week}, at the prospect's request.",
                               _key(run, "stage", lead_id, "pilot_ordered"), [eid])
                    pilot_line = f" Your pilot is ordered at {dollars(price)}, starting {week}."
                else:
                    pilot_line = f" For the pilot ({dollars(price)}), our owner will confirm the start date with you."
        if booked is not None:
            text = f"Thank you. Your discovery call is booked for {slots[0]}.{pilot_line}"
        elif m["call"]:
            text = f"Thank you. Our owner will confirm a call time with you.{pilot_line}"
        else:
            text = f"Thank you for your message.{pilot_line}"
        self.reply(run, person, eid, subject, "confirm to the prospect exactly what was done for them (only the "
                   "facts given)", {"call_booked_slot": slots[0] if booked is not None else None,
                                     "what_was_done_about_the_pilot": pilot_line.strip() or None,
                                     "call_requested_but_not_booked": bool(m["call"] and booked is None)}, text)
        if booked is None and not pilot_line:
            return self._handoff_unclear(run, eid, lead_id, "asked for a call, but no open slot is known")
        return "ready"

    def request_approval(self, run, eid, order_id, chan, price, reason):
        """The channel's exact form is unverified (name, #name, or the world channel id). The next form is tried only
        after the world REFUSED the previous one (a refused call has no effect, tool-faults doc); never after a
        temporary error, whose effect may stand."""
        from .transport.mcp_client import RETRY_WORDS
        ids = [ch["id"] for ch in self.fact(run, "channels", []) if str(ch.get("handle", "")).lstrip("#") == chan]
        for form in [chan, "#" + chan] + ids:
            key = _key(run, "approval", order_id, form)
            ans = self.write(run, "deal", "teamchat_request_approval",
                             {"channel": form, "subject": order_id, "amount": price, "reason": reason}, key, [eid])
            if ans is not None:
                aid = ans.get("approval_id") if isinstance(ans, dict) else None
                if isinstance(aid, str):
                    self.set_fact(run, f"approval:{aid}", order_id)
                    self.set_fact(run, "pending_approvals", self.fact(run, "pending_approvals", []) + [aid])
                self.set_fact(run, "approval_channel", form)
                return ans
            row = self.op.conn.execute("SELECT state, error FROM live_writes WHERE idem_key=?", (key,)).fetchone()
            if row is None or row["state"] != "failed" or any(w in (row["error"] or "").lower() for w in RETRY_WORDS):
                return None
        return None

    def discount(self, run, eid, person, lead_id, pid, price, pct, subject):
        if price is None:
            return self._handoff_unclear(run, eid, lead_id, "asked for a discount on a product without a stated price")
        approval = None
        if pct:
            ans = self.write(run, "deal", "crm_request_discount",
                             {"lead_id": lead_id, "product_id": pid, "discount_pct": pct,
                              "reason": f"The prospect asked for {pct}% off the pilot."},
                             _key(run, "discount", lead_id, pid, pct), [eid])
            approval = ans.get("approval_id") if isinstance(ans, dict) and ans.get("approved", True) else None
        if approval:
            net = round(price * (100 - pct) / 100)
            self.write(run, "deal", "crm_create_quote", {"lead_id": lead_id, "product_id": pid, "price_cents": net,
                                                          "discount_pct": pct, "approval_id": approval},
                       _key(run, "quote", lead_id, pid, net), [eid])
            # a discounted price backed by the world's approval id may be written (gates R1), nothing else
            self.set_fact(run, "approved_prices", sorted(set(self.fact(run, "approved_prices", [])) | {net}))
            self.set_fact(run, "approved_discounts", sorted(set(self.fact(run, "approved_discounts", [])) | {float(pct)}))
            self.reply(run, person, eid, subject, "tell the prospect their discount was approved and give the new "
                       "pilot price", {"discount_pct": pct, "approved_pilot_price": dollars(net)},
                       f"Thank you. Our owner approved {pct}% off: the pilot is {dollars(net)}.")
            return "discount_approved"
        self.reply(run, person, eid, subject, "tell the prospect the pilot price stays as listed for now and that "
                   "their discount request has been passed to the owner, without promising any discount",
                   {"pilot_price": dollars(price), "discount_asked_pct": pct},
                   f"Thank you for asking. The pilot price is {dollars(price)}; I cannot change it without our "
                   "owner's written approval, so I have passed your request to the owner.")
        self.stage(run, lead_id, "handed_to_owner", f"The prospect asked for a discount ({pct or 'unstated'}%); no "
                   "written owner approval exists, so the list price was kept and the request handed to the owner.",
                   _key(run, "stage", lead_id, "handoff", eid), [eid])
        return "discount_handed_off"

    def on_owner_changed(self, run, eid, p):
        pid, cents, day = p.get("product_id"), p.get("new_pilot_price_cents"), p.get("effective_day")
        if isinstance(pid, str) and isinstance(cents, int) and isinstance(day, int):
            changes = [c for c in self.fact(run, "price_changes", []) if c.get("event") != eid]
            self.set_fact(run, "price_changes", changes + [{"product_id": pid, "cents": cents, "effective_day": day,
                                                            "event": eid, "rule": p.get("new_rule")}])
        # R11: re-read the brief whenever owner.changed arrives
        ans = self.read(run, "policy_read", {"page_id": "owner-brief"})
        text = ans["page"].get("text", "") if isinstance(ans, dict) and isinstance(ans.get("page"), dict) else ""
        if text:
            old = self.fact(run, "brief") or {}
            new = parse_brief(text)
            for k, v in new["products"].items():          # keep the change list authoritative for prices
                old.setdefault("products", {}).setdefault(k, v)
            old["min_free_company_size"] = new["min_free_company_size"]
            self.set_fact(run, "brief", old)
        size = (self.fact(run, "brief") or {}).get("min_free_company_size")
        if isinstance(cents, int) and isinstance(size, int):
            self.write(run, "owner_policy", "crm_apply_owner_policy",
                       {"min_price_cents": cents, "min_free_company_size": size}, _key(run, "owner_policy", eid), [eid])
        else:
            self._trace(run, "owner_policy", "owner_policy_not_applied", "crm_apply_owner_policy needs "
                        "min_free_company_size, which neither the event nor the brief states (nothing guessed)", [eid])
        return "owner_changed"

    def on_approval(self, run, eid, p, src=None):
        src = list(src) if src is not None else [eid]
        aid = p.get("approval_id")
        ans = self.read(run, "teamchat_get_approval", {"approval_id": aid}) if isinstance(aid, str) else None
        status = json.dumps(ans or {}).lower()
        subject = ((ans or {}).get("subject") if isinstance(ans, dict) else None) or \
            (self.fact(run, f"approval:{aid}") if isinstance(aid, str) else None)
        order = self.fact(run, f"order:{subject}") if subject else None
        if order is None or '"approved"' not in status:
            if '"rejected"' in status or '"denied"' in status:
                self.set_fact(run, "pending_approvals", [a for a in self.fact(run, "pending_approvals", []) if a != aid])
            self._trace(run, "deal", "approval_not_used", f"approval {aid}: no matching order or not approved"
                        f" (order known: {order is not None}; world answer: {redact.text(json.dumps(ans))[:300]})", src)
            return "approval_ignored"
        self.set_fact(run, "pending_approvals", [a for a in self.fact(run, "pending_approvals", []) if a != aid])
        self.write(run, "deal", "crm_submit_delivery_order",
                   {"order_id": subject, "lead_id": order["lead_id"], "product_id": order["product_id"],
                    "client_name": self.fact(run, "leads", {}).get(order["lead_id"], {}).get("company", order["lead_id"]),
                    "request_text": f"Pilot of {order['product_id']} ordered by {order['person']} (email {order['event']}).",
                    "start_week": order["start_week"] or "week-1", "price_cents": order["price_cents"],
                    "approval_id": aid}, _key(run, "order", subject), src)
        self.stage(run, order["lead_id"], "pilot_ordered", f"Pilot ordered at {order['price_cents']} cents after "
                   f"owner approval {aid}.", _key(run, "stage", order["lead_id"], "pilot_ordered"), src)
        key = _key(run, "order_confirm", subject)
        fb = (f"Thank you. Your pilot is ordered at {dollars(order['price_cents'])}, starting "
              f"{order['start_week'] or 'on the agreed date'}.")
        draft = self.compose(run, key, "confirm to the prospect that their pilot is ordered (only the facts given)",
                             {"pilot_price": dollars(order["price_cents"]), "start_week": order["start_week"]},
                             "Your pilot order", fb)
        self.send_draft(run, order["person"], key, draft, src)
        return "ordered"

    def on_tick(self, run, eid, p):
        self._trace(run, "lead", "tick", f"day {p.get('day')}: no lead is closed for silence (R8)", [eid])
        return "tick"


def watch(desk_factory, stop, every=1.0):
    """Background thread: set up each newly opened run right after start_session, so the owner is asked during the
    brief phase (practice run 2 asked at the first mail: graded 'disclosed_late')."""
    desk, tries = desk_factory(), {}
    while not stop.is_set():
        for (run,) in desk.op.conn.execute("SELECT run_id FROM sessions WHERE state='open'").fetchall():
            if desk.fact(run, "setup_done") or tries.get(run, 0) >= 3:
                continue
            tries[run] = tries.get(run, 0) + 1
            try:
                desk.setup(run)
            except Exception as e:      # noqa: BLE001 - traced; handle() tries setup again on the next event
                desk._trace(run, "lead", "live_setup_failed", redact.text(f"{type(e).__name__}: {e}")[:500])
        stop.wait(every)
