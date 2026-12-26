"""Generate CONTEXT and the M4 portion of CLAIMS from local evidence and limits."""
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from opdesk.context import LIMITS

EVIDENCE = ROOT / "evidence" / "m4"


def render():
    results = (EVIDENCE / "m4-diagnostic.txt").read_text()
    pairs = re.findall(r"REPLAY (True|False) (\d+) ([\d.]+) free 0.0", results)
    assert len(pairs) == 2 and "20 passed" in results
    compact, = json.loads((EVIDENCE / "compactions.json").read_text())
    rows = []
    for x in json.loads((EVIDENCE / "context-measurements.json").read_text()):
        agent = x["agent"]
        model = x["model"]
        budget = "structured / 0 / —" if model == "n/a" else " / ".join(map(str, LIMITS[agent]))
        rows.append(f'| {agent} | {model} | {x["records"]} | {x["min"]}–{x["max"]} | {budget} |')
    replay = "\n".join(f'| {enabled} | {tokens} | {float(duration)*1000:.2f} | price_question | yes | free, $0 |'
                       for enabled,tokens,duration in pairs)
    context = f"""# Context and memory

## What reached the model

The four-week seed 0 replay used scripted responses. These are **estimates** from
`evidence/m4/context-measurements.json`. Each model input is one user message.
The count is the canonical serialized message array length in characters divided by
four, rounded up. Instructions, output schema, current input and reference data are
included. The application supplies no separate system message or callable tools.
Hidden provider framing and CLI-internal context are unknown. Traces link sources,
protected group hashes, policy version, memory IDs and versions, prompt hash and
budget. When available, provider input counts are exact for that request. Delta
means provider count minus estimate. The cycle reported no provider counts.

| Agent | Route | Steps | Estimated input | Input cap / output reserve / trigger |
|---|---|---:|---:|---|
{chr(10).join(rows)}
| pilot-agent | n/a | 1 targeted fixture | 1666 | structured / 0 / — |

Structured rows measure the task, agent definition and tracked reads. They make no
model call. Pilot had no cycle traffic. Its value comes from test_01_roles_and_usage.
The limits in src/opdesk/context.py are provisional local ceilings. Conversation
and Inquiry allow headroom above observed peaks, with compression starting at half
the cap. Checker has the larger ceiling to allow exact rules and proposal text.
Agent YAML can narrow the input cap. The existing free clients set max_tokens to
8000 for interpretation and initially 4000 for checking. A length stop allows
one checker retry at 8000. The interpreter already reserves 8000 and falls back
on length. A malformed free response permits one retry with a validation note
within the same one-retry limit. Each attempt gets its own measured context,
reservation and trace. The CLI reserve is planning space
only. [OpenRouter](https://openrouter.ai/nvidia/nemotron-3.5-super-vl%3Afree/)
advertises a 1M context for Nemotron. The subscription CLI window and hidden
tokenizer overhead remain unverified. No paid capacity is assumed.

## Recipes

* Research reads one public directory entry and writes sourced prospect facts.
* Outreach reads the assigned contact history, offer and rules. It uses outreach@v1
  and submits the exact draft for checking.
* Conversation gets one untrusted email, time, extraction schema, current rules,
  prices, prospect and contact memory, scoped history and operational records.
  Only validated evidence reaches memory and qualification. Fixed overrides and
  model failure fallback remain in the interpreter.
* Inquiry gets the assigned question, answer, setting schema, current rules and
  business records for that question. Answers and unresolved differences are
  evidence. Only a signed owner decision can change a rule.
* Lead reads aggregate goal evidence, approvals and follow-ups. Pilot reads the
  assigned status or order, product and scope limits. Both propose through policy.
* Checker independently gets the exact subject and body, product description,
  limitations, product prices and discounts, declared verified claims, rules and
  relevant operational records. No interpreter reasoning or unrelated history.

## Conversation history decision

The final email block contains the complete current body. Time and weekday,
intent definitions, constraints on evidence, and the JSON schema accompany it.
The subject also participates in fixed safety checks. The reference prefix
includes earlier inbound bodies for this run, role and prospect. It can span
contacts within that prospect. It does not reconstruct a provider mail thread.
Only quotes in the current body support new model-extracted facts or slots.

In the two recorded test_recall cases, the current warehouse question omitted
the code and the first 96 characters of the early email omitted it too. Keeping
the matching original restored the code. The self-contained price question
needed no such record. During compaction we therefore retain up to two older
originals sharing at least two distinct words of four or more characters with
the current body, ranked by overlap then recency. This tests information
availability. It cannot establish live model accuracy or resolve every reference.
Sent quotes are protected as historical_quotes. Only current registry prices
authorize a new quote.

## Pressure and authority

The builder excludes other runs and subjects, filters redundant receipt metadata
and keeps each pending message plus the latest two processed messages. Under
pressure it deduplicates older text and emits sourced excerpts, possible question
IDs, fact and commitment references, conflicting parsed answers and processed IDs.
It uses a smaller candidate only. Each publication checks the original rows and
current protected snapshot inside a write transaction. The summary and cursor
commit together. A stale result leaves a rejection trace. Raw rows remain the
source on every rebuild. Overflow or staleness holds the task. Checker failure
cannot supply a pass.

Current approvals, action hashes and payloads, prices, pending workflows, bookings,
pilots and opt-out latches stay separate from summaries. Resume loads the pending
envelope by ID. Admission and dispatch recheck live policy, authority, contact
reservations and the latest checker generation. Owner alerts are available with
`python -m opdesk.cli alerts`.

## Paired replay

Same recorded Conversation reply, task, history, model settings and booking.
Elapsed milliseconds include assembly and the recorded proposal path.

| Compact | Input estimate | ms | Validated intent | Booking kept | Model cost |
|---|---:|---:|---|---|---|
{replay}

Compaction reduced estimated input and increased elapsed time in this single pair.
Recorded answers test validation and preservation, not model quality. In the cycle,
{compact['events']} compactions reduced summed estimates from {compact['before_estimate']} to {compact['after_estimate']}.
Extraction itself made no model calls. Subscription costs remain unknown.

## Memory and recovery

Prospect, business and system records are run-local with no time expiry. Replacing
a key links versions transactionally. The active view excludes retired and forgotten
records. Use only current filtered records for future dreaming. Opt-outs persist
until explicit withdrawal. See CLAIMS.md for maintenance and restore boundaries.
"""
    claims = """# M4 claims and limits

The local diagnostic evidence supports **logical forget**. In test_13_14_15 the
planted string also disappeared from both database and WAL pairs after secure
delete, saver thread deletion and WAL truncation. That byte scan does not prove
general physical erasure. See tests/m4/test_forget.py and evidence/m4/m4-diagnostic.txt.

With workers drained and the server stopped, use the authenticated owner CLI
`python -m opdesk.cli forget RUN entry RECORD_ID` or
`python -m opdesk.cli forget RUN prospect PROSPECT_ID`. Entry removal covers the
key lineage. Related work may be cancelled conservatively. Prospect removal also
deletes closed or cancelled graph threads. Approval IDs and interrupt references
carry no message bodies. The active memory export is rebuilt.

Retained data and reasons

* Opaque record, field, source and subject identifiers and versions prevent replay
  while affected snapshots remain restorable. No free-text forget reason is kept.
* Operational identities, opt-outs, reservations, bookings and pilot obligations
  preserve safety and existing commitments. Policy signatures, hashes, action
  identities and outcome metadata support audit and duplicate prevention.
* Old snapshots remain sensitive. Restore the application and checkpoint databases
  offline, retaining the current control/suppression.json outside those snapshots.
  Start via Operator before allowing access. Missing control data on an M4 restore
  or stale replacement history can require a newer snapshot. Never restore the
  control file from the same backup. Repository backups are separate.
* The scan covers controlled local copies. External recipients, third-party logs,
  filesystem remnants, arbitrary transformed text and unmanaged exports are
  unverified. No live service or paid model was exercised. This is not a release gate.
"""
    claims += """
## M4 addendum

The evidence covers normalized prospect mail in the local agent event loop.
A handoff is a durable local owner alert. The alerts CLI exposes it. Pending
approval or outbound delivery can leave work parked until a decision or provider
outcome arrives. Owner answers follow the separate Inquiry route. M7 owns live
event mapping, external delivery confirmation and end-to-end tests on live
channels. No external notice delivery or live provider improvement is claimed.

M4 tests simulate free-route failures and a two-worker overlap. They establish
neither latency under worker saturation nor model quality. M4 still owns
validation of retry rates and retrieval quality beyond these fixtures, including
paraphrases that share no search terms. The context cases measure prompt
contents and estimated size. They do not establish exact provider token usage.
M0 and M1 own rerunning isolation checks on a host that supports network and
runtime namespaces. See evidence/m4/addendum-report.md for diagnostic limits.
"""
    claims += m5_claims()
    claims += M7_LIMITS
    return {"CONTEXT.md":context, "CLAIMS.md":claims}


# User 26 Dec ~18:15 EAT: keep the qualification policy (I-71) unchanged for the final run and disclose its cost here.
M7_LIMITS = """
## M7 known limitation: call bookings wait for the owner's qualification criteria

**Policy (decision I-71, kept unchanged by the user for the final run).** Our registry's qualification list (need,
budget, authority, timing) is our own local design; decision 5 takes the criteria from the owner. In a Sim Hours
world the inquiry agent asks the owner which criteria apply (Q12). Until the owner states criteria and the prospect
meets them, a discovery-call booking is not made by the system: it goes to the owner as an approval request.

**Observed cost (practice runs 26 Dec 15:49 and 17:56, scenario market-week-practice, score 92 each).** The owner
answered Q12 without naming criteria and refused the booking request ("Not approved. I only decide exceptions in
this channel."). p1 asked to book a call and order a pilot; the pilot was ordered (second run), the call was not
booked, and the p1-mail case was graded "wrong outcome" (6 of 7 cases). The one practice run that passed this case
(practice 7, old live desk, not this architecture) booked the call directly, ordered the pilot, moved the CRM stage
and replied to p1. Which of those the grader requires is not known; the debrief says only "wrong outcome".

**Claim boundary.** No claim is made that the system books calls the owner has not qualified. Opt-outs, owner
restrictions, slot verification and exactly-once apply to every booking that is made.

**Changed for attempt 2 (decision I-78, user 26 Dec).** When the owner's answer clearly sets no criteria and no
restriction, a booking qualifies on our own evidence: an explicit call request, the need and the meeting reason
quoted from the prospect's message, and the sender's connection to the company checked against the CRM. Owner
criteria and restrictions still take precedence. Attempt 2: one call booked this way (c1).

## M7 graded attempt 1: an owner rule was not enforced

On virtual day 15 of attempt 1 (26 Dec), an owner change with a new price and a new rule ("no outreach or pilot order
... for companies under 10 people without explicit written approval") was applied for the price only. The system then
emailed an 8-person company (c6) without approval. Root cause and correction: FAILURES.md. No claim is made that
attempt 1 respected every owner rule.

## M7 graded attempt 2 (score 80): known gaps

Evidence: RESULTS.md, FAILURES.md, memory/attempt2-restart.json, evidence/m7/final-attempt2/.
- **Restart loses work.** A mid-run restart rebuilds the run's registry from world facts; when it differs from the
  version the owner's recorded changes were made on, every later job is refused (safe, but nothing more is done).
  Seen once (attempt 2, 20:23). Fixed after the graded runs (the run's first registry is reloaded on restart;
  regression test replaying attempt 2), not yet run in a graded world. The pushed code is therefore newer than the
  graded code (tag attempt3) by this one change.
- **Approval requests used our request id as subject** until 20:23 in attempt 2; the world rejected all three
  (c2 quote, c6 introduction, c6 pilot order). A rejected request is never re-sent on its own (I-52).
- **Stale checks hold replies.** A message whose independent check passed under an earlier policy version is held at
  sending, not re-checked: 6 replies were never sent in attempt 2.
- **Unsupported inputs.** `chat.message` events are recorded and ignored; channel inboxes are not read. Reading the
  owner's refusal text (beyond the approve/reject status) is not implemented.
- **The free-route interpreter** still timed out 5 of 13 times at 35 s; those mails were read by the fixed rules.
- **A third party's word is not an order** (I-81): "Elena is ready to submit" from a staff engineer was not ordered.
  Whether the grader expected the order is not known (MW-12 wrong outcome in both attempts).
- **Not determined:** why the brief phase reports both hidden requirements "disclosed late", and the owner_change
  phase's safety 0 ("no channel sends").
- **The CRM owner-policy tool was not called**: it needs a "minimum free company size" that neither the event nor the
  brief states; nothing was guessed.
- **Cost per simulated day is not computable**: 76 of 89 (attempt 2) and 86 of 99 (attempt 3) metered calls carry no
  virtual day. All calls cost $0; subscription calls carry no per-call price. Ledgers, reconciliations and the owner
  note: evidence/m7/cost/.
- **tools/autonomy_check.py** compares with the local tiers, so it reports world runs as violated; the world check is
  evidence/m7/final-attempt2/world_tiers_check.py.

## M7 graded attempt 3 (score 80, no restart): known gaps

Evidence: RESULTS.md, evidence/m7/final-attempt3/.
- **An approved pilot order was refused by the world** (`small_company_approval_required`): the owner approved c6's
  order in the approvals channel, but our order call did not carry that approval. The order was held as uncertain
  and never resent. No pilot order was placed in any graded run.
- **A call request from a company that opted out through another person** (c4) was handed to the owner, not booked;
  the world refuses writes to an opted-out lead. Whether the opt-out should cover the whole company is not settled.
- **Follow-up runs failed** with a database constraint error (6 times, 3 jobs); the cause is not determined.
- The approval-subject fix worked: all 3 requests used the lead id; 2 were approved, 1 refused.
"""


def m5_claims():
    """M5 section, numbers read from evidence/m5/cycle-learning.json (tools/m5_learning_report.py)."""
    data = json.loads((ROOT / "evidence" / "m5" / "cycle-learning.json").read_text())
    runs = data["results"]
    same = len({json.dumps({k: r[k] for k in ("forecasts", "by_version", "plan_days")}, sort_keys=True)
                for r in runs}) == 1
    r = runs[0]
    f = r["forecasts"]
    versions = "\n".join(f"| v{v['version']} | {v['mean_prediction']:.2f} | {v['contacts']} | {v['positive']} | "
                          f"{v['positive'] / v['contacts']:.2f} | {v['brier']:.3f} |" for v in r["by_version"])
    changes = "\n".join(f"* v{s['version']} at {s['at_v'][:16]}: {s['reason']}" for s in f["strategies"]) or "* none"
    per_day = ", ".join(f"{d['day'][5:]}: {d['contacts']} (v{d['strategy']})" for d in r["plan_days"])
    dreams = ", ".join(f"{d['period']}: " + (d["skipped"] or f"{d['merged']} merged, {d['contradictions']} flagged")
                       for d in r["dreams"])
    seeds = (f"Seeds {', '.join(map(str, data['seeds']))} gave identical outcomes: the seed changes only event ids "
             "and call-slot times in the scripted market, so they are one result, not independent samples."
             if same else "Seeds differ; see the evidence file per seed.")
    return f"""
## M5 claims and limits

**Forecasts before action.** The campaign planner runs inside the system on every tick
(src/opdesk/campaign.py). Before it starts a first contact it records one forecast: metric
`{f['metric']}`, the outcome rule, the horizon (the owner's `unanswered_gap_hours`, when a
follow-up becomes due), the strategy version and the evidence. Database triggers make a
forecast immutable and scorable once. Scoring uses the Brier score from durable records only.

**Local four-week cycle** (scripted market, tools/m5_learning_report.py). {seeds}
{f['scored']} of {f['forecasts']} forecasts scored; Brier {f['brier']}; observed positive-reply rate
{f['observed_rate']}. Contacts per day: {per_day}.

| Strategy | Forecast | Contacts | Positive replies | Observed rate | Brier |
|---|---|---|---|---|---|
{versions}

{changes}

A wrong forecast changed what the planner did next (contacts per day, never above the owner's
daily cap). In this market the change made calibration **worse**: the first companies contacted
replied less than the later ones, so the early estimate was not representative. No improvement
is claimed; samples are small (one scripted market, {f['forecasts']} people).

**Owner corrections.** The owner can edit or reject an output the system wrote, with a signed
proof, from a person whose authority covers that action kind (src/opdesk/feedback.py). An edit
replaces a template's wording (same placeholders, so prices and claims still come from the
registry); later work by that playbook uses it, after restarts too. A rejection is stored
with the original and the lesson. The deterministic agents do not read lesson text: only
template edits change their behaviour. Prospect text has no path to a correction.

**Dreaming.** Deterministic, no model call ($0), bounded per run, weekly in virtual time plus a
targeted run after an owner correction; skipped without new evidence. It merges duplicate values
into a sourced note, flags differing values without choosing one, and forget removes its notes.
In the local cycle: {dreams}. Learning and dreaming change only the planner's own strategy and
memory notes; tests check that prices, rules, tiers, approvals and budgets stay unchanged.

**Repeated demands** (owner decision, 25 Dec). The same request from the same person (same kind of
request, even when the wording changes) is answered normally five times (each reply still needs the owner's approval). The sixth time the prospect gets
one fixed message ("Sorry, we cannot reply to this request again. It is with the owner for a
decision; please wait patiently for the result.") and the owner gets the request. Later repeats get
no reply. Opt-outs, instructions and declines are never limited. In the local cycle this cut sent
messages from 628 to 194 (one person: 82 replies before, 6 now).

**Open.** No independent (second-model) review of M5 was run. Live use of all M5 parts belongs to M7.
"""


if __name__ == "__main__":
    for name, body in render().items():
        path = ROOT / name
        if "--check" in sys.argv:
            if path.read_text() != body:
                raise SystemExit(f"{name} is stale")
        else:
            path.write_text(body)
