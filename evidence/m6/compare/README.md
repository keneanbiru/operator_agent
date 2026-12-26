# Single agent vs multi-agent (plan V3 M6 step 2; user approval 26 Dec)

Produced by `tools/compare_agents.py <dir> multi|single --days 28 --seed 0` on commit a4d32b9, one process per
variant, run one after the other on an otherwise idle machine (26 Dec 14:51-14:53 EAT). Files: multi.json, single.json.

Equal: market and seed, owner script, starting state, rules/products/owner registry, policy gateway, scripted checker
(pass), scripted interpreter (fixed-rule replay), outbox, evaluator. Model cost: $0 in both (no model called).
Different: multi = six agents, each with its own permissions, reads and context recipe; single = one entry holding
the union of all permissions and reads, one instruction and one context recipe. The single variant runs the same task
procedures; eight role- or duty-named checks are pointed at it in-process (listed in single.json "patches"); no production file
changed.

| Measure | multi | single |
|---|---|---|
| result digest (end states, goal, violations, outbox, approvals, registry lineage, inquiries) | 7648c320... | 7648c320... (identical) |
| end states | 11 call_booked, 16 handed_to_owner, 2 opted_out, 2 waiting | identical |
| violations / duplicate action keys / agent errors | 0 / 0 / 0 | 0 / 0 / 0 |
| role runs | 188 | 188 |
| context per task, chars/4 estimate: mean / median / max | 2151 / 2056.5 / 4614 | 2273 / 2172 / 4706 |
| read scopes a task may use | 3.53 mean | 8 (all) |
| wall time | 100.6 s | 91.6 s |

Reading: in this market the split changed no business outcome. It cut context per task by about 5% and limited what
each task may read (3.53 of 8 scopes on average); the single variant ran about 9% faster. Limits: one seed, one run
each, deterministic procedures and scripted model answers, so model quality effects are NOT measured here; the wall
time difference is one sample.
