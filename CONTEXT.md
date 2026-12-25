# Context and memory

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
| checker | scripted | 214 | 1125–1964 | 8192 / 4000 / 4096 |
| conversation-agent | local-script:free | 107 | 3256–4495 | 8192 / 8000 / 4096 |
| conversation-agent | n/a | 113 | 518–3302 | structured / 0 / — |
| inquiry-agent | local-script:free | 4 | 2359–2533 | 4096 / 8000 / 2048 |
| inquiry-agent | n/a | 6 | 890–2604 | structured / 0 / — |
| lead-agent | n/a | 29 | 2595–2630 | structured / 0 / — |
| outreach-agent | n/a | 51 | 245–2416 | structured / 0 / — |
| research-agent | n/a | 31 | 314–378 | structured / 0 / — |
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
| False | 6168 | 4.08 | price_question | yes | free, $0 |
| True | 3288 | 5.61 | price_question | yes | free, $0 |

Compaction reduced estimated input and increased elapsed time in this single pair.
Recorded answers test validation and preservation, not model quality. In the cycle,
42 compactions reduced summed estimates from 224433 to 176340.
Extraction itself made no model calls. Subscription costs remain unknown.

## Memory and recovery

Prospect, business and system records are run-local with no time expiry. Replacing
a key links versions transactionally. The active view excludes retired and forgotten
records. Use only current filtered records for future dreaming. Opt-outs persist
until explicit withdrawal. See CLAIMS.md for maintenance and restore boundaries.
