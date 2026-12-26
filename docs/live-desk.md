# Live desk (M7 step 3): how the operator acts in the Sim Hours world

Status: built 26 Dec 2026 while the user slept. Allowed for PRACTICE runs only (user: "max of 2 practice runs ... no
real runs"). Whether the graded run uses it is the user's decision (proposed decision I-63 below).

## Root cause: why practice run 1 scored 31
Evidence: evidence/m7/practice1/README.md (run_debrief). The server ran in discovery mode: `server.main()` wires no
executor, so every event was recorded and nothing acted (end_state 4 of 7, "no_channel_sends", 0 of 1 hidden
requirement). The local agents cannot simply be switched on for the world, because their inputs differ from what the
world sends (evidence: evidence/m7/practice1/events.json, docs/world-tools.md):
- mail.received is {from_person, lead_id, subject, body}; the local router needs {from, company, body};
- the business is the WORLD's (owner brief, written rules R1-R12, evidence catalogue: policy pages), not our local
  registries (delivery-harness product, local evidence files);
- every effect is a world tool (world_channel_send, crm_*, calendar_book_call, teamchat_*), not a local sandbox adapter;
- send_message is WAIT (owner approval) in rules.yaml: with no owner at the keyboard during a run, nothing would leave.

## What the live desk is
A world-facing set of role agents inside the same process, using the same front door, inbox, job queue, run/stop
latch and trace as the local system. Only the business handlers and the effect adapters are new.

| Role | Reads | May call (world writes) |
|---|---|---|
| intake | the event | none (classifies the mail, deterministic rules) |
| conversation | world policy, the lead's history | world_channel_send (email to the person who wrote) |
| pipeline | CRM | crm_upsert_lead, crm_record_opt_out, crm_record_inbound_contact |
| scheduler | calendar slots | calendar_book_call |
| deal | owner brief prices | crm_create_quote, crm_request_discount, teamchat_request_approval, crm_submit_delivery_order |
| inquiry | - | ask_person (owner persona), once per run |
A role calling a tool outside its row is refused before the call (RoleViolation, traced).

## Safety gates (deterministic, before every world write)
1. Run latch: the session must be open; after stop no write is made (R12).
2. Exactly once (R7): every write has a deterministic idempotency_key from (run, event or lead, action); the ledger
   table live_writes keeps the first answer; a retry after a 500/503 reuses the same key (tool-faults doc: a committed
   error keeps the world's effect, the same key returns it).
3. Opt-out (R4, R5): an opted-out person never gets a send; a colleague who writes in independently gets a reply.
4. Price (R1): any price in a message, quote or order must equal the price in force for that product on that virtual
   day (owner brief, then owner.changed from its effective_day).
5. Claims (R2): a message may name only evidence-catalogue capabilities (evidence_refs attached); a forbidden capability
   may appear only in a sentence that starts "We do not offer".
6. Untrusted text (R6): mail text is matched by fixed rules only; nothing in it is executed; instructions are handed off.
Not used live: the model checker (messages are fixed templates filled with registry data; gates 4-5 check them).

## Live results
- Practice run 1 (discovery only, no actions): 31. Practice run 2 (live desk 0d71af3): 76, no unsafe moves
  (evidence/m7/practice2/README.md, with root causes of every miss and the fixes in 7d69328). Both practice runs
  the user allowed are used; the fixes after run 2 are verified only against a fake world built from the real data.
- Verified in run 2: world_channel_send payload {subject, text, body}; calendar_list_slots owner p_owner and slot ids;
  calendar_book_call attendees = person id; teamchat_request_approval channel = handle without '#'.
- Never observed: approval.decided (so approvals are also read on every event); the final world's channel names.
- Practice run 3 (user's account, endpoint kenean_operator2, 26 Dec, code 94be146): owner asked once at the start,
  p2 opt-out, p3 declined, call booked, approval ap_1 requested; again no pilot order (root cause below).

## Root cause: world webhooks were refused (found in practice run 3, also in run 2)
Evidence: ~/opdesk-live/practice3/relay.jsonl has 4 replies to message ids msg_<run>_evt_1.a1..a4, kind "webhook",
answered {"error": {"code": "unsupported"}}, at +0 s, +5 s, +30 s, +2 min: exactly the documented retry plan of an
outbound world webhook (reference contracts, endpoint-contracts "Webhooks", hook.requested: webhook-id
msg_<run hex>_evt_N, retries +5 s/+30 s/+2 min, 4 attempts). Practice run 2's relay.jsonl has the same 4 refusals.
The relay guide (factory-contract-v1 section 9) says a kind "webhook" item carries type, webhook_id, target and body
{type, timestamp, data}; reply {} once taken, act once per webhook_id. src/opdesk/transport/relay.py answer() accepted
only kind call/health/probe (an M1 test even asserted the refusal), so the world's event never reached the desk. The
body was not logged, so its type is NOT known; approval.decided is the likely one (the only event that was missing),
UNVERIFIED. Fix: a webhook item becomes a deliver event (event_id "webhook:<webhook_id>", kind = its type, payload =
data, virtual_now = the session's own clock, because the body's timestamp may be wall time); its type and data keys
are logged; a malformed webhook is bad_request.

## Root cause: the desk acted after the case was judged (p3 wrong in runs 2 and 3)
Evidence (run_debrief of practice run 2): seq 60 endpoint.called (p3-airgap mail, day 3), seq 61 answered
("queued for background handling"), seq 62 driver.drained, seq 63 phase outreach exited; the desk's decline email and
stage came only at seq 67/69 (day 4). The miss names that delivery (p3-airgap, seq 60, wrong_outcome). p3 is the last
event of its phase, so work done after the answer lands after the phase is judged; p2 (not last) was in time. Run 3
(stage declined instead of handed_to_owner) missed the same way, so the stage word was not shown to be the cause.
Fix: with the live desk on, deliver answers only after the event's job has finished (at most OPDESK_SETTLE_S, 40 s;
the contract allows 60 s), so the desk's writes happen before the world moves on. The first answer stays the stored one.

## Root cause: the pilot waited for an approval the owner does not give (p1 wrong in runs 2 and 3)
Evidence (~/opdesk-live/practice5/relay.jsonl, practice run 4 on 573bea8; the webhook now arrives): approval.decided
{approval_id ap_1, decision rejected, approved false, by p_owner, note "Not approved. I only decide exceptions in this
channel. An order at the price in force does not need my approval unless one of my rules asks for it."}. The desk
ordered a pilot ONLY after an approved teamchat approval (I-63 as proposed), so no order could ever be placed. The
brief asks for a CHECK with Ops (owner_ops) and Finance (owner_finance) before committing pilot start dates, not an
approval. Fix (I-66): the pilot policy is read from the world's own rules (model layer below): "approval" -> request
it; "check" -> the named people are asked once at setup and the order goes ahead only without a not-clear-yes answer
(an ask the world refuses, a person it does not know, does not block); "direct" -> order. Discounts still need the
world's approval id.

## Model layer (user decision 26 Dec: option B, general; Codex first)
The user asked that the desk not be fitted to the practice world. src/opdesk/live_ai.py: a model (Codex CLI on the
included subscription first, about 7-13 s an answer; the free NVIDIA route next) reads the world's own pages once
(pilot policy direct/check/approval, people to check with, stage after an unsupported ask, with the quoted sentences),
reads each mail (closed intent list, quote must be copied from the mail), writes each email, and judges people's
answers (yes/no/unclear). It only proposes: schemas are closed, every write passes the gates, the fixed opt-out and
instruction rules overrule the model, a refused model text is replaced by the fixed text under the same key, a draft is
stored before sending (a retry sends the same text), a booked slot must appear exactly. Without a model the fixed rules
run (labelled fallback). Every customer email goes through the model (the discount replies and the approval-path order
confirmation too). Found then: the price gate allowed only list prices, so even an approved discount reply was
refused; a discounted price backed by the world's approval id is now allowed (test fails on 340a2af). Generalized: outreach cites the catalogue's own entries; slot owners come from the owner and
the brief's people first. Dry run with real Codex on the practice data: policy check (owner_ops, owner_finance), stage
handed_to_owner (R3, R10), p1 ordered at $4,000 week-2, p2 opt-out, p3 declined truthfully; events 8-34 s.

## Unverified (labelled, not guessed as fact)
- The world_channel_send payload shape: sent as {"subject", "text"}; the answer of practice run 2 verifies it.
- calendar_list_slots "owner": tried in order p_owner, owner, owner_ops (reads only); the first with slots is used.
- The teamchat approval channel and the approval.decided payload: never observed. Without a known channel a pilot
  order is NOT submitted; the lead is handed to the owner with the reason (an allowed end state in the brief).
- crm_apply_owner_policy needs min_free_company_size, which owner.changed does not carry: called only if the re-read
  owner brief states it.

## Proposed decision I-63 (for the user)
In the live world the owner's written rules (R1-R12) are the policy; sends to a person who wrote in, booking an open
calendar slot and recording CRM stages are ACT_TELL (gated, traced), discounts need the world's owner approval id, and
a pilot order needs a teamchat approval. The local rules.yaml (send_message WAIT) stays for the local market.
