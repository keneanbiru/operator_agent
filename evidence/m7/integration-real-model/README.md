# Local real-model runs of the M0-M6 integration (26 Dec 2026, no Sim Hours)
run.py drives the integrated system (src/opdesk/world_agents.py + the M0-M6 executor, policy, checker, outbox) against
the fake practice world (tests/m7/fixtures/practice_world.json) with REAL models: Codex CLI writes emails and checks
them (M0-M6 checker chain: Codex, then free NVIDIA, then free OpenRouter), the free NVIDIA route reads mail.

| Run | Code | Result | p1 / p2 / p3 seconds |
|---|---|---|---|
| 1 | 3647791 | checker refused every email (claims not declared); p3 73.0 s (free reader 45.9 s) | 27.4 / 5.0 / 73.0 |
| 2 | fixes (declared claims, reader 15 s) | all emails model-written and checked; p3 hand-off held (text claimed an unseen action) | 16.2 / 4.6 / 41.0 |
| 3 | 0b5e73a | p3 decline failed check (seller name unknown to the checker); hand-off held; p3 got nothing | 16.1 / 5.1 / 41.4 |
| 4 | seller in description, factual hand-off, own-draft recheck | all correct: booking + pilot at $4,000 week-2, opt-out, decline + hand-off + stage, price change | 12.8 / 8.6 / 45.3 |
Limits: one fake world built from the practice data; model answers vary run to run (run 2 vs 3 show it); 4 runs.
| 5 | b626ba3 (rule-only changes held, existing qualification, metered writer, lessons) | all cases as designed: p1 pilot ordered at $4,000 week-2, p1 booking WAITS for the owner (existing qualification rule: no budget/authority/timing stated), p2 opt-out, p3 decline + hand-off; price change versioned; rule-only change: Codex named 6 kinds, 4 held (send_message, follow_up, quote_price, pilot_order -> WAIT); heartbeat ran (goal report, forecasts scored p1=1, p2=0, p3=0); every model call in budget_reservations and traced (writer 10.0-11.8 s, input 2547-2673 of 8192 tokens est.) | 15.9 / 7.4 / 49.1 (rule change 9.5, tick 11.6) |
| 6 | a4d32b9 (inquiry agent restored, option B) | FAILED as found: Q11 answer "Follow the written rules." read by Codex as scope-uncertain -> every kind held -> 0 first contacts sent, pilot order and decline sent to approval | 16.0 / 5.1 / 48.0 |
| 7 | fix v1 (adds_requirement) | all sent; not kept as evidence of safety: the fix let a contradictory reading release (user 26 Dec), corrected before run 8 | - |
| 8 | contradiction-safe fix | Q11 read consistently as adding nothing -> nothing held; 4 emails sent (3 first contacts + p3 decline), p1 pilot ordered at $4,000 week-2, p1 booking waits for the owner (Q12: owner stated no criteria, I-71), check-with people unreachable -> not blocking (I-66), rule-only discount change held only offer_discount; price change versioned | 16.0 / 5.3 / 41.8 |
