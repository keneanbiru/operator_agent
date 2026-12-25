# What cost time in M3 (measured from the session log, 08:34-10:44 UTC, 130 min) and the M4 process change

| Cause (measured) | Cost | M4 change |
|---|---|---|
| Rework from defects that came from Claude's side: 15 (7 test/data, 2 contract gaps, 1 wrong schema in a prompt, 3 wiring bugs, 1 shadow bug, 1 driver ordering) | ~50 min of fix cycles + 4 extra Codex rounds | Claude writes NO contract and NO tests. Codex reads the approved plan section, decisions and code itself, writes the tests and the code |
| Codex coding blind from pasted code, re-typing whole files -> 7 unrelated edits (3 harmful) to catch and reject | 2 extra review/guard cycles | Codex edits files in place in its box with direct repo access (no full-file output) |
| One giant blind batch (121 KB prompt, 2 reconnects) on the critical path | 39 min | Codex works with tools; M3 remainder took 20 min this way |
| Verification after every small step: 52 jailed pytest runs | 28 min | Claude verifies ONCE at the gate: M0-M4 suites in the jail + break check |
| Polling with sleep loops | 21 min | No polling; wait for the completion notification |
| Contract gaps discovered mid-build needed user decisions (I-47, I-48) | 13.5 min blocked + rework | Questions-first: Codex lists every ambiguity against the approved sources BEFORE building; the user answers once at the start |
| Review cycles: M1 and M2 had 4 rounds each | hours | One independent review round per milestone, run in parallel with the gate; a second round only for high-severity findings |
