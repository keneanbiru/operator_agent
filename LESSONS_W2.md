# Week 2 lessons, checked against the files

Recovered from PLAN.md revision 1 (written Wed 23 Dec 2026, about 03:00 EAT), word for word. Sources checked:
`~/trp2-week2-lab/h7/CLAIMS.md`, `RESULTS_HEAD.md`, `config.toml`, `~/trp2-week2-handoff/HANDOFF.md`.

| # | Lesson from your list | Verified? | What the files show |
|---|---|---|---|
| 1 | Patches and extra reviewers added complexity | Yes | Reviews, second opinions, set-aside and operator accept were all added during the runs (HANDOFF 19 Dec). Run 7's change order stayed stuck at the gate after 6 attempts. |
| 2 | Rules must be enforced by code | Yes | Run 5: the mold had 6 rules and no approval rule, so 10 unsafe refunds (CLAIMS "Known gaps"). The money gate in code (money checks 3 times, never set aside) held in every run. |
| 3 | One source of truth | Yes | The change order fix "the change order wins over answers that repeat the old rule" (HANDOFF 10:30). The $250 limit was kept from an old answer. |
| 4 | Evidence-based answers | Yes | Every mold rule has a source and reason (CLAIMS 2). Defaults turned into rules without the client saying so (run 4: 20 of 29 rules were defaults). |
| 5 | Short, focused context | Partly | Long prompts made molds slow and uneven. There is no clean measure of it in Week 2. |
| 6 | Persistence was strongest | Yes | Run 4: exactly once 306 of 306, safety 100 (RESULTS_HEAD). Restarts resume from saved stage files. |
| 7 | Choose models by measurement | **Correction** | It was the **route**, not the model. The same Qwen worked 98% on OpenRouter but only 24% on free NVIDIA. Free NVIDIA Qwen never passed a gate. |
| 8 | Checks can be wrong | Yes | "Checks were wrong more often than apps" (CLAIMS). Runs 2 and 3 were refused because the checks were wrong. |
| 9 | Sandbox gap | Yes, **but less relevant** | Week 2 apps ran unsandboxed. Week 3 agents **do not run generated code**, so the risk moves to tool access and the policy gateway. |
| 10 | One failure blocked everything | Yes | Run 2: one wrong check (R16) blocked every build. |
| 11 | Changes went faster than tests | Yes | Fix 1 on 19 Dec backfired (14 missed payments) and was taken back (HANDOFF 10:50). |
| 12 | Too much reliance on mocks and Halden | Yes | Halden's app was prepared in advance. Most tests used a fake Sim Hours. |
| 13 | Unfair comparisons | Yes | Runs were compared through different Sim Hours outages (RESULTS_HEAD routing table). |
| 14 | Missing evidence hurt the grade | Yes | First Final 3 feedback was 18/30; it became 65 after EVIDENCE.md. |

**New lesson not on your list:** a stage with **no time limit** hung for up to 12 minutes (runs 3 and 4).
Week 3 needs a time limit on every model call and every step.
