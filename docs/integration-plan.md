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

## Progress log (condition 8: actual elapsed time per step, 26 Dec EAT, from commit times)
Approval received about 11:05. Estimate given before approval: code 5.5-8 h, with practice rounds 7-10 h.
| Time | Step | Result |
|---|---|---|
| 11:06-11:18 | G1-G4 safety fixes on the live desk (+6 tests, 6 breaks) | 5 of 6 new tests fail on 653caa7 (proved); b78c758 |
| 11:18-11:36 | fallback gate (parallel with integration coding) | m0 92, m1 103, m2 170, m3 279, m4 66, m5 29, m6 9, m7 57; break m7 31/31 after one G1 test gap was fixed; tag fallback-live-desk-safe, verified backup |
| 11:18-11:37 | S2-S7 integration code + 14 end-to-end tests (worktree, branch integration) | world_agents.py + small hooks; 3647791 |
| 11:37-11:51 | integration gate 1; local REAL-model runs 1-2; root-cause fixes | gate m1-m7 green (m0: one file-read rule broken, fixed); run 1 failed (claims not declared, 73 s); run 2 fixed both; 0b5e73a |
| 11:51-12:01 | real-model runs 3-4; fixes; 5 integration break checks | run 3 failed p3 (checker could not see the seller; hand-off named an unseen action); run 4 all cases correct; a80376d |
| 12:01- | final gate (all suites, breaks, secret scan) | running |
Actual so far: about 1 h for code that was estimated at 5.5-8 h: most of M0-M6 needed no change (evidence: the diff is
world_agents.py plus small hooks). What the estimate could not know: how the real models behave; that took 3 of the
4 real-model runs. Remaining before a graded attempt: practice run(s) on Sim Hours (user starts each).
