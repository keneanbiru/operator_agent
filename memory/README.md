# memory/

What the system remembered in a real graded run, and what happened when it was restarted. Both files are
read-only exports of graded attempt 2 (Sim Hours market-week-final, 26 Dec 2026, score 80). Every person and company
in them is one of the world's synthetic personas; there is no real personal data.

## attempt2-memory-records.json: what was remembered (45 records)

Memory is our own SQLite table (src/opdesk/memory.py), not a model's context. Each record has a scope, a subject, a
key, one current value, a version, and the evidence it came from.

| Scope | Records | What | Comes from |
|---|---|---|---|
| prospect | 40 | each company's public facts, its people and their roles | the world's market directory (`market-directory:<lead>`) |
| business | 4 | the owner's people's answers to our questions (unwritten rules, qualification, start weeks, discounts) | the person's reply to that exact question |
| system | 1 | a run-level lesson or note | the trace that produced it |

Why this shape: an agent's context is built from the records it needs for one task, so a fact is stored once, with its
source, and is never re-read from a model's earlier output. Replacing a value keeps the old version linked to the new
one; forgetting is an owner-only action (src/opdesk/forget.py). Opt-outs persist until the person withdraws them.

## attempt2-restart.json: the real restart (20:23 EAT, mid-run)

The full record of that run, including the restart and the three refused jobs (`jobs`, `trace_steps`), is
evidence/m7/final-attempt2/run-records.json.

The worker was stopped and started again on the same data folder to apply a fix the platform's support asked for.

What held:
- The waiting workflow was recovered from the saved state ("recovered 1 workflows") and the worker collected the next
  events.
- Exactly-once: no world write was repeated (0 idempotency keys written twice) and no sent action needed a second
  attempt.

What failed (disclosed in CLAIMS.md and FAILURES.md):
- On start, the run's registry was rebuilt from world facts that can change during a run (it
  reads the brief, prices and CRM leads; which one changed was not determined).
  The owner's recorded changes had been made on the earlier version, so the version chain no longer matched. The
  system refuses to guess how they combine, so every later job was refused (3 jobs failed: one mail, one approval
  decision, one daily tick). Nothing wrong was sent; the work after the restart was lost.
- Fixed after the graded runs (26 Dec, 22:10): the run's registry is written once at the start of the run and
  reloaded unchanged on every restart. Regression test `test_a_restart_after_an_owner_change_reloads_the_runs_registry_and_finishes_work_once`
  replays attempt 2: an owner change (price + rule), a mail accepted but not handled, a restart, then a new mail. On
  the graded code it fails (the rebuilt registry has a different version); with the fix the queued mail and the new
  mail are both answered, no job fails and no world write repeats. Not yet run in a graded world.

Local restart evidence: tests/m1/test_m1_03_05_11_recovery.py (killed before the first checkpoint, after durable
steps, while waiting for the owner, after a world answer was committed), results in evidence/m1/.
