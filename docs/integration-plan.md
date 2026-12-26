# Integration plan: M0-M6 agents in Sim Hours (M7 as the approved plan intended)

Status: PLAN ONLY, 26 Dec 2026 ~11:10 EAT, awaiting the user's approval. Nothing below is built.
Why: plan section 10, M7 step 2 says "map actual schema to internal normalized events"; on 26 Dec 02:43 EAT Claude
instead built a separate live desk (src/opdesk/live.py) without approval of that architecture change. The user
directed: integrate M0-M6, do not build another multi-agent architecture, keep every acceptance criterion, safety
control and regression test.

## What is tested, deployed and demonstrated today (must stay distinguished in all docs)
| | Architecture | Evidence |
|---|---|---|
| Tested locally (M0-M6) | 6 registry agents + LangGraph workflows + policy gate + outbox + checker | suites M0-M6, evals pass^3 |
| Deployed in Sim Hours | live desk (roles in one process, model layer live_ai.py, own gates) | practice 76 -> 93 (evidence/m7/user-account-practice) |
| Demonstrated live | front door, relay, webhooks, exactly-once, stop latch, live desk decisions | same; M0-M6 agents never ran in Sim Hours |
| Integrated (branch integration, 26 Dec) | M0-M6 agents, executor, policy, checker, outbox acting in the world through world_agents.py | tests/m7/test_world_agents.py (16, fake world); 4 local real-model runs (evidence/m7/integration-real-model); NOT yet run in Sim Hours |

## Integration points the M0-M6 code already marks ("live mapping is M7")
- server.App.route: mail.received needs {from, company, body}; world sends {from_person, lead_id, subject, body}.
- route: delivery.updated needs {order_id, status} + adapter sandbox-factory; world sends {order_id, lead_id, stage}.
- route: owner.changed needs a signed {patch, why, who, proof}; world sends {effective_day, new_pilot_price_cents,
  new_rule, product_id} (unsigned; the world is the authority).
- outbox.ADAPTER_FOR_KIND / DELIVERY_ADAPTERS: sandbox-* adapters; "factory_world" is already named for pilots.
- registries/: products, evidence, owner, rules are the LOCAL business; the world's business is in its policy pages.
- interpreter.CONVERSATION_PROMPT hard-codes the local product; outreach@v1 is a fixed template (user: no templates).

## Tasks (estimates from today's measured work; a full check cycle = about 25 min)
| # | Task | Reuses | Est. | Depends on |
|---|---|---|---:|---|
| T1 | World registry: build products/prices, evidence, owner people, prospects from the world's pages, CRM and channels at start_session; rules tiers per I-63/I-66 | live.parse_*, live_ai.policy, registry.current | 2-3 h | - |
| T2 | Event mapping in route: mail (company from CRM lead), approval.decided (world shape) into approval_requests, owner.changed as a world-authority registry change, delivery.updated stages | route, approvals, registry.record_change | 2-3 h | T1 |
| T3 | World adapters in the outbox: mail -> world_channel_send, calendar -> calendar_book_call (world slot ids), owner -> teamchat_post/ask_person/teamchat_request_approval, pilot -> crm_submit_delivery_order, CRM stages/opt-outs | live.write (keys, retries), outbox ledger | 3-4 h | T1 |
| T4 | Agent inputs generalized: conversation prompt from the world registry; outreach and replies model-written then checked by the independent checker (R13) | interpreter, checker, live_ai.write_email | 2-3 h | T1 |
| T5 | deliver waits until the event's workflows AND outbox sends finish (now it waits for the event job only) | service._settle, workflow | 1 h | T2 |
| T6 | Safety gaps G1-G4 (below), in the shared layer so both architectures get them | live.gates, jails | 1-2 h | - |
| T7 | End-to-end tests: FakeWorld through the M0-M6 path; all existing suites and breaks unchanged | tests/m7 FakeWorld | 2-3 h | T2-T5 |
| T8 | One practice run, then docs (tested vs deployed vs demonstrated) | - | 1 h + run | T7 |
Total serial: about 14-20 h. Remaining before the deadline (26 Dec 23:00 EAT) at 11:10 EAT: about 11.8 h.

Independent (can run in parallel): T1, T6 and the test scaffolding of T7 have no dependency on each other; T3 and
T4 both need T1's registry shape but not each other; T2 needs T1; T5 needs T2. Critical path: T1 -> T2 -> T5 -> T7 ->
T8 (about 8-11 h) even with unlimited parallel hands.

## Safety gaps in the live desk today (before any graded run)
- G1 CRITICAL (verified 26 Dec): inside the operator jail ~/.config/copperline/*.env and the Codex auth.json are
  readable; Codex exec (read-only sandbox) can run read commands; mail text enters model prompts; outgoing text is not
  scanned for secrets. Fix: hide the key files in the jail, refuse any outgoing text holding a secret value or pattern,
  never pass raw mail text into the writer's facts.
- G2 HIGH: no independent checker (R13) on model-written emails; a false claim not in the forbidden list passes.
- G3 MEDIUM: percentages in emails are not gated; G4 MEDIUM: an email crafted as "ready" could trigger a pilot order
  (only opt-out/instruction have a fixed-rule override).
- G5 MEDIUM: one event can exceed the 40 s settle when Codex is slow (timeout 60 s) and the fallback runs.
- G6 LOW: delivery.updated not handled; a refused pilot_ordered stage write (the world sets it itself).

## Genuine blockers and unknowns
- Time: the critical path alone (8-11 h) nearly fills the time left; no margin for a failed practice run.
- The final world is unseen (28 virtual days; 6 accounts per its brief); event kinds beyond the practice ones are
  unverified.
- The local calendar model books by time (start_v); the world books by slot id: T3 must change how a slot is chosen.
- The world's owner.changed is unsigned; the local registry change path requires a signature (owner authority).
- The local system has no CRM concept; stage updates need a new mapping (T3).

## Recalculated estimate (26 Dec ~11:40 EAT; Claude alone, no Codex for building, no new agents)
The first table above (14-20 h) was NOT based on measured pace. This one is.

### Measured pace (git commit times, lines in src/tests/tools)
| Work | Lines | Time | Evidence |
|---|---:|---:|---|
| live desk from zero (new module + tests) | 1328 | 41 min | 406fc4c 02:02 -> 1d785f7 02:43 |
| then fixes after its first live runs | 59 + 125 | 35 + 23 min | 0d71af3, 7d69328 |
| model layer (live_ai.py, wiring, tests) | 598 | 61 min | 573bea8 08:50 -> 340a2af 09:51 |
| root-cause fixes from practice debriefs | 63 / 57 / 36 | 37 / 23 / 6 min | 7beb50a, 573bea8, 653caa7 |
| practice run (8 virtual days) + debrief | - | about 13 min + 5 min | runs 3-5 |
| live score path of the live desk | 31 -> 76 -> 76 -> 93 | 4 live rounds | evidence/m7/* |
Full test gate: GATE_TIME (measured 26 Dec, tools/run_suite.py all suites).

### What already exists and is reused unchanged (evidence)
- Full M0-M6 wiring with agents, outbox, checker, registry: tools/sales_cycle.py:352-361 builds
  `App(executor_factory=...)` with `Outbox(op, lambda: registry.load(regdir))`; the live wiring is the same call
  with a world registry directory and world adapters.
- Registry loads from ANY directory (registry.load(d), registry.py:184); a world registry is generated files, not
  new registry code. Owner changes already apply per run (registry.current, registry.py:310).
- Outbox adapters are injected (Outbox(adapters=...), outbox.py:312); interface send(idem_key, payload) ->
  {provider_ref} and lookup(idem_key) (outbox.py:53-65). The name "factory_world" is already reserved
  (outbox.py:231).
- World calls with exactly-once keys, retries, stop latch: live.LiveDesk.write (live.py:236-291), proven live.
- World readers: parse_brief, parse_catalogue, the policy reader (live.py:73-97, live_ai.policy).

### Shortest safe path (each step keeps every existing test; nothing rebuilt)
| # | Work | New/changed | Estimate (from the analogues above) |
|---|---|---|---:|
| S1 | Safety G1 (jail hides key files, outgoing secret refusal) - shared by both architectures | ~60 lines | 30-45 min |
| S2 | World registry generator: at start, write rules.yaml (I-63 tiers), products/ from the catalogue + brief, evidence = policy page snapshots pinned by sha256, owner.yaml people from personas/channels | ~250 lines | 45-75 min |
| S3 | World adapters for the outbox (mail, calendar slot, owner teamchat/approval, pilot order, CRM stage, opt-out) wrapping LiveDesk.write | ~250 lines | 45-60 min |
| S4 | Route mapping for the world shapes: mail.received (company from CRM lead), approval.decided, owner.changed, delivery.updated | ~150 lines | 60-90 min |
| S5 | Conversation/outreach/pilot text: model-written (live_ai.write_email) then the independent checker; calendar by world slot id | ~200 lines | 60-90 min |
| S6 | deliver waits for the event's workflows and outbox sends (extend service._settle) | ~40 lines | 20-30 min |
| S7 | server.main wiring + FakeWorld end-to-end tests through M0-M6 + full gate | ~300 lines tests | 60-90 min |
| S8 | Practice runs (user starts) and root-cause fixes | - | 2-3 rounds x 35-45 min |
Code total about 5.5-8 h; with practice rounds about 7-10 h. Time left at 11:40 EAT to 23:00 EAT: 11.3 h.
Order: S1, S2, S3, S4, S6 (critical path), S5 after S3, S7 after S4-S6, S8 last. One builder: no parallel work;
steps S1, S2 and S3 are independent of each other and could be reordered without risk.

### Genuine blockers (evidence, not guesses)
- B1 Latency: the M0-M6 mail path with real models is reader + writer + checker in series: Codex measured 8.0-10.9 s
  per call live (practice7 trace) and checker median 8.2 s, max 11.8 s (evidence/m2/checker-bench-*.json, 14 calls).
  About 25-33 s per reply against the 60 s deliver default; a fallback or retry can break it.
- B2 Never run end to end with real models: the local four-week cycle used a scripted checker and a scripted
  interpreter (tools/sales_cycle.py:357-375). The first real-model end-to-end run of M0-M6 would be in Sim Hours.
- B3 Owner authority: owner.changed from the world is unsigned; route() applies only signed owner changes
  (server.py:177-187). Accepting world changes needs a user decision (world as authority, through the relay key).
- B4 Reconciliation: the world has no read tool for sent channel messages (docs/world-tools.md), so outbox lookup
  after a crash cannot confirm a send; the safe result is "held as unknown", not a guessed resend.
- B5 Practice history: the live desk needed 3 fix rounds after its first live run; the same must be expected here.
Fallback that needs no new work: the tagged practice-93-live-desk version (user decision; docs must say which
architecture ran).

## Progress log (condition 8: actual elapsed time per step, 26 Dec EAT, from commit times)
Approval received about 11:05. Estimate given before approval: code 5.5-8 h, with practice rounds 7-10 h.
| Time | Step | Result |
|---|---|---|
| 11:06-11:18 | G1-G4 safety fixes on the live desk (+6 tests, 6 breaks) | 5 of 6 new tests fail on 653caa7 (proved); b78c758 |
| 11:18-11:36 | fallback gate (parallel with integration coding) | m0 92, m1 103, m2 170, m3 279, m4 66, m5 29, m6 9, m7 57; break m7 31/31 after one G1 test gap was fixed; tag fallback-live-desk-safe, verified backup |
| 11:18-11:37 | S2-S7 integration code + 14 end-to-end tests (worktree, branch integration) | world_agents.py + small hooks; 3647791 |
| 11:37-11:51 | integration gate 1; local REAL-model runs 1-2; root-cause fixes | gate m1-m7 green (m0: one file-read rule broken, fixed); run 1 failed (claims not declared, 73 s); run 2 fixed both; 0b5e73a |
| 11:51-12:01 | real-model runs 3-4; fixes; 5 integration break checks | run 3 failed p3 (checker could not see the seller; hand-off named an unseen action); run 4 all cases correct; a80376d |
| 12:01-12:17 | final gate on a80376d | m0 92, m1 103, m2 170, m3 279, m4 66, m5 29, m6 9, m7 72; break check missed 2 (G1 test not yet merged from main; binding test too weak) |
| 12:17-12:23 | merge main (G1 test); stronger binding test; m7 + breaks | m7 73/73, break 36/36, secret scan 0; tag integration-agents-v1, verified backup |
| 12:25-13:12 | compliance audit (docs/compliance-audit.md) + 3 defects fixed (A1 heartbeat after owner change, A2 rejected approval read as yes, A3 delivery updates) | gate on cc29020: m0 92, m1 103, m2 170, m3 279, m4 66, m5 29, m6 9, m7 84; breaks 38/38 applied caught + 1 retargeted (caught by 2 tests); secret scan 0 |
| 13:14-13:40 | user decisions on I-68 (I-69): rule-only owner changes held; send cap from the world's channel limits; existing qualification and capacity kept; fixes 3-5 (world tests: kill switch, injection, restart, queued work after a rule change, pending approval across a price change; world product ids; no guessed start week; Codex writer metered and context-measured); booking approvals reached the price gate (found, fixed) | 7 new tests fail on f950a85 (proved); b666d5c |
| 13:40-13:54 | gate on b666d5c | m0 92, m1 103, m2 170, m3 279, m4 66, m5 29, m6 9, m7 95 (a44d3ad) |
| 13:54-14:01 | live learning (I-73) + real-model run 5 (Codex + NVIDIA, fake world) | lesson test fails on a44d3ad (proved); run 5 all cases as designed, every model call metered; b626ba3, 0d051c2 |
| 14:05-14:28 | qualification verified against decision 5 (I-71: the four criteria are our local design, not owner criteria); option B inquiry agent (I-70); targeted caution (I-72); probe found 2 defects (registry ids sent to the world; endless clarification) and fixed both | 8 new tests fail on 0d051c2 (proved); m7 106/106; a336bfb |
| 14:28-14:54 | gate on a336bfb; single vs multi comparison (28 days) | m1-m7 green (m7 106), break 46/48 then 2 test gaps closed; m0 OFFER.md hash regenerated; comparison: identical result, context -5%, scopes 3.53 vs 8 (a4d32b9, eda46dd) |
| 14:54-15:13 | real-model run 6 FAILED (owner answer held all sending); root cause fixed; user safety correction (contradictions stay held); run 8 correct | 57e1c82 |
| 15:13-15:47 | gate on 57e1c82 (m0 92 ... m7 114), break 48/50 -> 2 root causes fixed (test measured the wrong path; dead branch); m7 114, break 49/49, secret scan 0; server restarted on a6b644a, agents mode verified | a6b644a |
| 15:49-16:00 | practice run (score 92): p1 pilot not ordered (unanswered question became an approval the owner refused); Q11 answer held everything; 2 decisions deferred | evidence: run 01a2b266 records |
| 17:15-17:55 | user approved fixes 1-3 + lesson 3; each reproduced (7 new tests fail on the old code), fixed; gate: m0 92, m1 103 (009 pinned), m2 170, m3 279, m4 66, m5 29, m6 9, m7 126, break 55/55, secret scan 0; real-model probe: practice answer = informational, holds nothing | 6a7d1d1+ |
Actual so far: about 1 h for code that was estimated at 5.5-8 h: most of M0-M6 needed no change (evidence: the diff is
world_agents.py plus small hooks). What the estimate could not know: how the real models behave; that took 3 of the
4 real-model runs. Remaining before a graded attempt: practice run(s) on Sim Hours (user starts each).
