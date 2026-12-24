# Open issues

Each issue: source, question, who resolves it, which gate it blocks, evidence needed. Nothing here is treated as solved
until its resolution line is filled in with evidence.

| ID | Source | Question | Who | Blocks | Evidence needed | Resolution |
|---|---|---|---|---|---|---|
| OI-01 | M0 brief copy | The pasted brief ends inside the last rubric row ("Cost and claims … match what grading find") and omits Appendix A and References. Is there anything there we must meet? | user (paste the rest) | rubric-coverage claim for row "Cost and claims" and Appendix A ideas | full brief text | open |
| OI-02 | §0A | Sim Hours confirmation of uploaded scenario versions: this connection has no content-read tool | user (check Sim Hours page) | baseline-hash claim (M6-01) | screenshot or page values | open; local copy VERIFIED |
| OI-03 | I-10 | May course documents (brief, contract PDF, tutorial, plan) be committed to a repository that may be public? | user | clean-checkout reproduction (M6-06), push | user decision | open; kept local |
| OI-04 | I-10 | May the interim scenarios' sealed halves (sealed.yaml, rubric.yaml) be committed (evals need them for the evaluator)? | user | M6-01 evaluator isolation in a clean checkout | user decision | open; kept local |
| OI-05 | §0A, C3 | OpenRouter account balance (key limit is $3/week; account credit unknown) and authorised spend amount | user | M2-02 benchmark, all paid calls | dashboard value + written amount | open |
| OI-06 | §0A, C3 | Gemini and NVIDIA: currently supported models, free/paid tier, rate limits (free docs only, no test calls) | engineer, before M2 | model selection | docs pages | partly: 24 Dec docs read (no test calls). Gemini: no RPM/TPM/RPD published for gemini-3.5/3.6 flash models on aistudio.google.com/docs/rate-limits; limits are per project; paid Tier 1 needs billing + ~$5 prepay; free-tier content is used to improve Google products, paid is not; gemini-3.6-flash $0.75/$3.75 per 1M until 31 Dec 2026, doubling 1 Jan 2027. NVIDIA: quickstart and build.nvidia.com state no rate limits, credits or production suitability. Remaining: actual limits only observable by authorised calls (C4) |
| OI-07 | plan §12 | Memory retention period and cross-run scope | owner/user | M4 retention behaviour | owner rule | open |
| OI-08 | §0A | Does registering a Week 3 operator endpoint affect the Week 2 endpoint? | tutor/docs | M7-01 | tutor answer or docs | open |
| OI-09 | §0A | Graded-run length and latest safe start; what `duration_ms` means | Sim Hours listing when Week 3 assignment opens (C5) | §11 schedule | assignment listing | open (not yet listed 24 Dec) |
| OI-10 | decision 15 | GitHub bot token expires 2026-12-26 (time unknown); renewal needs separate authorization | user | any push | renewed token | open |
| OI-11 | M0-05 | Pi 1.9.1 not on PATH: router routing-off audit test cannot run | user permission to install | M3-06 router audit claim test | install + test run | open (claim stays limited) |
| OI-12 | C7 | Is a real Week 2 harness build required for pilots? | tutor | optional real build | tutor answer | open; simulated adapter is default |
| OI-13 | brief l.152 (R22) | Practice market must be run before the graded run; practice opening time unknown | tutor/Sim Hours | M7 | listing | open |
| OI-14 | plan §12 (P Q01–30) | Live semantics: event payloads, tick cadence, accepted/deferred completion, restarting, second-run response, resume after stop, approval source | tutor/world at M7 | M7 | captured payloads | open |
