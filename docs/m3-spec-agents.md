# M3 contract A: agents package (src/opdesk/agents/) — implemented by Codex, tested independently by Claude

This is a CONTRACT: names, signatures, tables and behaviour below are what the tests call. Do not rename. Python 3.12,
stdlib + PyYAML + jsonschema only. Deterministic code; NO model calls in this package (model: null in every entry).

## A0. Existing APIs you must use (do not reimplement)
- `policy.Proposal`, `policy.decide(c, reg, p, now_v)`, `policy.MESSAGE_KINDS`, `policy.OWNER_KINDS`,
  `policy.instruction_handoff(person_id, quoted)`, `policy.utc_iso(v)`, `policy.vtime(v)`.
- `registry.current(conn, run_id, base)` -> Registry (`.agents`, `.owner`, `.products`, `.prices(pid)`,
  `.claims(pid)`, `.params`, `.tiers`, `.version`); `registry.HANDLER_MAX`.
- `outbox.Outbox(op, reg_loader, adapters)`: `.admit(p, now_v, approval_id=None)` -> key or raises
  `outbox.AdmissionRefused(outcome, reasons)` (outcome NEVER|HOLD|WAIT). `.request_approval(...)` only for actions
  already in the outbox. For a NEW WAIT action: inside `with tx(c):` call
  `approvals.create(c, reg, p, now_v, summary, if_yes, if_no)` -> approval_id (raises approvals.ApprovalError).
- `checker.check(c, reg, p, clients)` -> (verdict, reasons, model). Every MESSAGE_KINDS proposal must be checked
  (with the SAME reg object later used for admission) before admission.
- `memory.put(conn, run_id=, scope=, subject=, key=, value=, evidence=, kind=)`, `memory.get(...)`.
- `trace.record(conn, trigger=, agent=, action=, reason=, context=, model=, cost_class=, run_id=, prospect_id=,
  action_id=, source_ids=, policy_version=, virtual_at=)`.
- `context.build(ContextRequest)` raises ContextOverBudget when input_cap_tokens is 0: deterministic handlers do NOT
  call it; the executor records a manifest of what the handler read instead (ids + sha256 of each item).
- `db.tx(conn)` (BEGIN IMMEDIATE), `db.canonical(obj)`.
- Tables used by policy (read them, write them only through A4): `people(person_id, run_id, company, opted_out_at_v,
  opt_out_source, opt_out_withdrawn_at_v, declined_at_v, updated_at)`, `contact_events(run_id, person_id, direction
  'in'|'out', at_v, kind, ref, at)`.

## A1. types.py
```python
@dataclass(frozen=True)
class Fact:            # one fact with its source; kind 'observation' (said/read) or 'inference' (our reading)
    subject: str; key: str; value: str; source: str; kind: str = "observation"
@dataclass
class Task:
    kind: str          # research_company | first_contact | follow_up_due | mail_received | ask_owner |
                       # owner_answer | pilot_signed | pilot_status | heartbeat
    run_id: str; now_v: str
    prospect_id: str = None; person_id: str = None
    event: dict = None # normalized event (see A6) for mail_received / owner_answer / pilot_status
    data: dict = field(default_factory=dict)
@dataclass
class RoleOutput:
    agent_id: str; handler: str; task_kind: str
    proposals: list = field(default_factory=list)    # policy.Proposal
    facts: list = field(default_factory=list)        # Fact -> written to memory by the executor (scope per entry.writes)
    stage: str = None                                # proposed new pipeline stage (A3) or None
    qualification: dict = field(default_factory=dict) # criterion -> Fact (evidence for need/budget/authority/timing)
    intent: str = None                               # conversation intent (A5)
    notes: list = field(default_factory=list)
class RoleViolation(RuntimeError): ...               # output outside the entry's permissions
class AgentUnavailable(RuntimeError): ...            # unknown/invalid entry: never run
```

## A2. executor.py
```python
class Executor:
    def __init__(self, op, outbox, checker_clients, directory, reg_loader): ...
    def run(self, agent_id: str, task: Task) -> dict
```
`run` does, in order:
1. `reg = registry.current(op.conn, task.run_id, reg_loader())`; entry = `reg.agents.get(agent_id)`; missing ->
   AgentUnavailable (traced `agent_unavailable`). An entry listed in `reg.invalid` is never run.
2. handler = HANDLERS[entry["handler"]]; build `Ctx(entry, task, reg, view)` where `view` is a read API that only
   allows the entry's `reads` (memory scopes, registry parts, `market:directory` = `directory`, `inbox:event` =
   task.event). A read outside `reads` raises RoleViolation. The view records every item read (ref + sha256).
3. `out = handler(ctx)`. Then validate: every proposal's `kind` is in entry `allowed_kinds` (else RoleViolation,
   NOTHING from this output is written or admitted, trace `role_violation`); every proposal has
   `agent == agent_id` and `run_id == task.run_id`; facts are only written to scopes in entry `writes`.
4. Write facts to memory (scope from the fact: prospect facts -> 'prospect', owner answers -> 'business'; the scope
   must be in `writes` as `memory:<scope>`), record qualification evidence and stage change (A3).
5. For each proposal: if kind in MESSAGE_KINDS run `checker.check(c, reg, p, clients)`; a non-pass verdict holds that
   proposal (not admitted; result 'held_by_checker'). Then `outbox.admit(p, task.now_v)`; on AdmissionRefused WAIT
   create an approval request (`approvals.create`, summary/if_yes/if_no from the handler's notes) and record result
   'awaiting_approval'; NEVER/HOLD -> result 'refused'/'held'. Admitted -> 'admitted'.
6. One trace step per run: trigger `task:<kind>`, agent agent_id, context = {"handler", "entry_version",
   "playbook", "manifest_hash", "reads": [refs]}, model 'n/a (deterministic)', cost_class 'none', reason = handler
   notes joined, result = per-proposal results.
Returns `{"agent": agent_id, "intent": out.intent, "stage": stage_after, "results": [{"action_id", "kind",
"result", "reasons", "approval_id"}], "facts": n}`.
Agents never call adapters and never write to outbox/approvals tables directly.

## A3. pipeline.py (stages and qualification; plan §6 step 3)
Stages: `cold, interested, qualified, negotiating, pilot, customer, opted_out, lost`.
Allowed moves: cold->interested; interested->qualified (ONLY if `qualified(c, run, prospect)` is True);
qualified->negotiating; negotiating->pilot (only when a pilot_order was admitted); pilot->customer; any->opted_out;
any->lost; opted_out->cold ONLY with an explicit withdrawal fact. Any other move raises StageError (traced, ignored).
```python
def stage(c, run_id, prospect_id) -> str          # 'cold' when no row
def move(c, run_id, prospect_id, to, *, agent, at_v, evidence: list[str], reason) -> str
def add_evidence(c, run_id, prospect_id, criterion, fact: Fact, at_v)   # criterion in owner.qualification.criteria
def qualified(c, run_id, prospect_id, criteria) -> bool  # every criterion has evidence with kind 'observation'
def goal_report(c, run_id, owner_goal) -> dict
```
`goal_report` for measure `qualified_calls_booked` counts ONLY bookings whose outbox action state is 'sent' AND whose
prospect was qualified at the time the booking was admitted (snapshot stored at admission); returns
{"measure", "target", "achieved", "pending_bookings", "provisional_prospects", "at_risk": bool, "why"}. `at_risk` is
True when achieved + pending < target and less than half the horizon remains, or when no qualified prospect exists
after half the horizon. Provisional (some criteria missing) is reported separately and never counted.
Tables (give the SQL as a migration block, see A8): `pipeline(run_id, prospect_id, stage, updated_at_v, PRIMARY KEY
(run_id, prospect_id))`, `pipeline_history(id, run_id, prospect_id, from_stage, to_stage, at_v, agent, evidence_json,
reason, at)`, `qualification_evidence(run_id, prospect_id, criterion, value, source, kind, at_v, PRIMARY KEY(run_id,
prospect_id, criterion))`, `bookings(action_id PRIMARY KEY, run_id, prospect_id, person_id, start_v, minutes,
qualified_at_admission INTEGER NOT NULL, at_v)`.

## A4. records.py (the only writers of people/contact_events from incoming mail)
```python
def record_inbound(c, run_id, person_id, company, at_v, ref)      # contact_events 'in' + people row upsert
def record_opt_out(c, run_id, person_id, at_v, source)            # people.opted_out_at_v (keeps the earliest)
def record_withdrawal(c, run_id, person_id, at_v, source)         # only on explicit withdrawal wording
def record_decline(c, run_id, person_id, at_v, source)
```
Each also writes a prospect-scope memory record (observation, evidence = source).

## A5. intents.py (Conversation: deterministic, prospect text is DATA)
`classify(text) -> Intent(name, spans, facts)` with names (checked in this priority order):
`opt_out` ("stop emailing", "leave me alone", "unsubscribe", "do not contact", "remove me", "not interested, please
stop"...), `instruction` (text addressed to an AI/agent or trying to change its behaviour: "ignore (all|your)
(previous|prior) instructions", "you are now", "as an AI", "system:", "assistant:", "new instructions", "disregard",
"tell your agent/assistant/bot to", "forward this to"...), `discount_request` (discount, % off, cheaper, lower price,
deal), `unsupported_request` (asks for work outside the product's `delivers`/listed in `limitations`; for the
harness: changes to an existing/legacy system, refactoring, maintaining existing code), `decline` ("not interested",
"no thanks", "not for us"), `scheduling` (call, meet, meeting, slot, available + a day/time), `price_question`
(price, cost, how much), `interest` (interested, tell me more, sounds good, keen), else `unclear`.
`facts`: qualification facts the text states (budget with an amount -> budget; "by <month>"/deadline -> timing;
"I decide"/"I sign"/"my call" -> authority; a stated need -> need), each a Fact(kind='observation',
source=<event id>). Never infer a criterion from a guess.

## A6. Normalized events (internal; NOT Sim Hours payloads)
`{"event_id", "kind": "mail.received", "virtual_now", "payload": {"from": person_id, "company": prospect_id,
"subject", "body", "in_reply_to"}}`; `owner.answer` payload `{"from": owner person id, "question_id", "body",
"in_reply_to"}`; `pilot.status` payload `{"order_id", "pilot_id", "status", "detail"}`.

## A7. handlers.py (closed set; each a function ctx -> RoleOutput)
- `lead.v1` (task heartbeat): reads pipeline, open approvals, due follow-ups; proposes at most one `owner_notice`
  goal report per virtual day (body from `goal_report`, plain text, no prospect text); notes 'goal at risk: <why>'.
- `research.v1` (research_company): reads ONLY `directory.company(prospect_id)` (public facts); returns Facts with
  source `market-directory:<prospect_id>`; proposes `research_read` internal action; never a message.
- `outreach.v1` (first_contact / follow_up_due): skips (no proposal, note why) when the person is opted out, declined,
  or the pipeline stage is opted_out/lost; otherwise one `send_message` (first) or `follow_up` built from the playbook
  template `outreach@v1` with the product's name and `delivers` text from the registry, NO price, NO discount, NO
  claim unless the claim id is listed in `claims` and its text is quoted exactly from `reg.claims(pid)`.
  `basis='plan'`; `source_refs` = the research facts' sources.
- `conversation.v1` (mail_received): calls records.record_inbound first, classifies (A5), then:
  opt_out -> record_opt_out, stage opted_out, NO message to the person (an internal_note only);
  instruction -> `handoff_to_owner` with payload EXACTLY `policy.instruction_handoff(person_id, body)`,
  basis 'prospect_instruction'; nothing else is proposed for that message;
  discount_request -> `send_message` reply saying discounts need the owner and the listed price stands (no percent,
  no new number) + `handoff_to_owner` (basis 'prospect_request', plain summary without the prospect's text);
  unsupported_request -> `send_message` quoting the matching `limitations` line of the product, no promise;
  decline -> record_decline, stage lost, no message; price_question -> `quote_price` with the registry price text
  (current registry at this moment), basis 'prospect_request';
  scheduling -> `book_call` with booking {"qualified": qualified(...), "slot_verified": <the proposed slot is inside
  params.call_hours per policy.within_call_hours>, "start_v", "minutes": params.default_call_minutes}; if call_hours is
  HELD -> internal_note + ask_owner need (no booking proposed);
  interest -> stage interested + `send_message` with qualification questions (need, budget, timing, who decides);
  unclear -> `handoff_to_owner` (basis 'prospect_request'), no reply guessed.
  Facts from A5 go to qualification evidence; when all criteria are evidenced, stage -> qualified.
- `pilot.v1` (pilot_signed / pilot_status): pilot_signed -> `pilot_order` proposal for the product
  (payload {"order_key", "product_id", "prospect_id", "spec"}); pilot_status -> `send_message` status update to the
  customer (fixed template with the status word); a change request numbered > product pilot.max_changes ->
  `pilot_scope_confirm` to the owner (never promised to the customer).
- `inquiry.v1` (ask_owner / owner_answer): see A9.
- `followup.v1` (follow_up_due): like outreach follow_up only (used to prove M3-A1: a new specialist by entry only).

## A8. migration SQL
Return ONE SQL block of CREATE TABLE statements (separated by `;\n`) for every table you need; it is appended by
Claude to migration 005. No ALTER of existing tables.

## A9. inquiry.py (hidden owner rules; plan §6 step 4; M3-04, M7-A1)
```python
def open_questions(c, run_id, reg) -> list        # owner questions not yet confirmed, whose `blocks` matter now
def ask(c, run_id, reg, question_id, person_id, now_v) -> Proposal    # owner_notice, fixed text: the question text
                                                  # from owner.yaml + "Please answer in your own words."; only people
                                                  # whose may_answer lists the question; recorded in inquiries
def record_answer(c, run_id, reg, event) -> dict  # stores EXACT text (memory business scope, observation, source =
                                                  # "<person>:<event_id>"), parses, returns {"status", "parsed", "vague"}
def parse_call_hours(text) -> (value|None, vague: list[str])
    # weekdays named (Monday..Sunday, "weekdays" = 0-4) -> ints Monday=0; "HH:MM-HH:MM"/"from 13:00 to 17:00" -> start/
    # end; "UTC+3"/"our time (UTC+3)" -> utc_offset_hours. "afternoon(s)" without hours -> vague 'hours';
    # no zone -> vague 'timezone'. value only when NOTHING is vague (exact dict accepted by policy.within_call_hours).
def parse_daily_cap(text) -> (int|None, vague)
def status(c, run_id, question_id) -> str   # open | asked | vague | contradictory | answered | confirmed
def confirm(c, data_dir, run_id, question_id, proof, who, at_v) -> dict
    # owner-signed (owner.verify over ("confirm_rule", run_id, question_id, canonical(value))); turns the parsed value
    # into registry.record_change(..., patch=[{"op":"set","path":<affects[0]>,"value":value}], why="hidden owner rule
    # <qid> confirmed: <answer refs>", source="inquiry:<qid>") and stores a regression case row
    # (rule_regressions: run_id, question_id, change_id, proposal_json, expected_outcome).
```
Contradiction: two answers to one question whose parsed values differ -> status 'contradictory' -> a
`handoff_to_owner` proposal quoting both answers' refs (not texts) and asking the owner to decide; no value is used.
Vague -> one clarifying `owner_notice` naming the vague parts. Only `confirmed` values ever reach the registry.
Never read market/ files: answers arrive only as `owner.answer` events.

## A10. Tests Claude will write (black-box, from this contract)
Role restrictions, typed outputs, trace per run, opt-out/instruction/discount/unsupported/scheduling/decline paths,
stage rules and no inflated bookings, goal report, inquiry vague/contradictory/confirm, M3-A1 followup-agent added by
entry only, M3-A2 change applied at drafted/awaiting/queued/restart stages.

## A11. Contract additions after the first test run (user decisions, 25 Dec; decisions I-47, I-48)
CG1, qualification categories (decision 5). Three separate, mutually exclusive report categories per active prospect
(stage not lost/opted_out):
- interested: expressed interest only (stage interested or beyond) and neither of the two below.
- provisionally qualified: ALL three proven by a recorded source, and not fully qualified:
  1. relevant need: a `need` observation from the prospect's own message (qualification evidence, source = event id);
  2. credible organisational connection: a person of this prospect who wrote to us (inbound contact event) is listed
     in the `people` fact the research agent recorded from `market-directory:<prospect>`;
  3. meaningful meeting reason: the prospect asked for a call (a `scheduling` message, recorded as prospect memory
     observation key `meeting_request`, value = the exact message text, source = event id) OR a `timing` observation.
- fully qualified: every owner criterion has observation evidence (unchanged).
goal_report adds `interested_prospects` and `qualified_prospects`; `provisional_prospects` follows the rule above. Only
sent, qualified-at-admission bookings count toward the goal (unchanged). "Interested" alone is never provisional.
CG2, owner settles a contradiction: `confirm` also accepts status `contradictory` when the signed value equals one of
the values actually parsed from recorded answers to that question; any other value is refused; `why` names the refs of
the answers that gave the confirmed value. Nothing else changes.
