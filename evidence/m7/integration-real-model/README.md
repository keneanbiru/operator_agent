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
