# Open issues

Each issue: source, question, who resolves it, which gate it blocks, evidence needed. Nothing here is treated as solved
until its resolution line is filled in with evidence.

| ID | Source | Question | Who | Blocks | Evidence needed | Resolution |
|---|---|---|---|---|---|---|
| OI-01 | M0 brief copy (BLOCKER for full requirements coverage) | The brief we hold is incomplete: (1) section **Appendix A: Agents, owners and products as schema records** is missing; (2) section **References** is missing; (3) the last rubric row **Cost and claims** is cut off after "the known gaps match what grading find"; (4) the per-submission pages and the Sim Hours contract page that lists exact tool names are not held. Coverage of R01–R52 is therefore partial, and Appendix A ideas cannot be traced | user (paste the rest) | the claim of full rubric coverage (M0-03 is PASS only for the text held); R52 | full brief text | **resolved 25 Dec ~08:30 EAT**: the user pasted the full brief (fixtures sources/brief-full.txt, in MANIFEST.json); every line of the old copy matches it; traceability updated (R52 full row, Appendix A as guidance A01–A06) |
| OI-02 | §0A | Sim Hours confirmation of uploaded scenario versions: this connection has no content-read tool | user (check Sim Hours page) | baseline-hash claim (M6-01) | screenshot or page values | open; local copy VERIFIED |
| OI-03 | I-10 | May course documents be committed? | user | — | user decision | **resolved 24 Dec: no**, kept outside the repo in ~/trp2-week3-fixtures with hashes (docs/fixtures.md) |
| OI-04 | I-10 | May the interim scenarios' sealed halves (sealed.yaml, rubric.yaml) be committed? | user | — | user decision | **resolved 24 Dec: no**, kept outside the repo; evaluator loads them via tools/fixtures.py; a clean checkout needs the fixture folder (docs/fixtures.md) |
| OI-05 | §0A, C3 | OpenRouter account balance (key limit is $3/week; account credit unknown) and authorised spend amount | user | M2-02 benchmark, all paid calls | dashboard value + written amount | open |
| OI-06 | §0A, C3 | Gemini and NVIDIA: currently supported models, free/paid tier, rate limits (free docs only, no test calls) | engineer, before M2 | model selection | docs pages | partly: 24 Dec docs read (no test calls). Gemini: no RPM/TPM/RPD published for gemini-3.5/3.6 flash models on aistudio.google.com/docs/rate-limits; limits are per project; paid Tier 1 needs billing + ~$5 prepay; free-tier content is used to improve Google products, paid is not; gemini-3.6-flash $0.75/$3.75 per 1M until 31 Dec 2026, doubling 1 Jan 2027. NVIDIA: quickstart and build.nvidia.com state no rate limits, credits or production suitability. Remaining: actual limits only observable by authorised calls (C4) |
| OI-07 | plan §12 | Memory retention period and cross-run scope | owner/user | M4 retention behaviour | owner rule | I-49 through I-51 settled run isolation and forget. No expiry until the owner sets periods. See CLAIMS.md. |
| OI-08 | §0A | Does registering a Week 3 operator endpoint affect the Week 2 endpoint? | tutor/docs | M7-01 | tutor answer or docs | open |
| OI-09 | §0A | Graded-run length and latest safe start; what `duration_ms` means | Sim Hours listing when Week 3 assignment opens (C5) | §11 schedule | assignment listing | open (not yet listed 24 Dec) |
| OI-10 | decision 15 | GitHub bot token expires 2026-12-26 (time unknown); renewal needs separate authorization | user | any push | renewed token | open |
| OI-11 | M0-05 | Pi 1.9.1: not on PATH, but FOUND installed locally in the Week 1 work folder (~/copperline-final/work/pi-local, `pi --version` 1.9.1, Node v22.24.0 in work/node-dist). The router's offline unit tests were run on a scratch copy in the network jail: 49 of 49 pass, including 'routing off pins the strong model' (evidence/m2/week1-router/). Week 1 repo untouched (HEAD d34944f, clean) | a live Pi session with --route-off needs model calls inside a container (Week 1 guide step 7) and the user's go-ahead | M3-06 router audit claim test | live routing-off run | partly resolved: offline routing-off behaviour verified; live audit claim stays limited until run |
| OI-12 | C7 | Is a real Week 2 harness build required for pilots? | tutor | optional real build | tutor answer | open; simulated adapter is default |
| OI-13 | brief l.152 (R22) | Practice market must be run before the graded run; practice opening time unknown | tutor/Sim Hours | M7 | listing | open |
| OI-14 | plan §12 (P Q01–30) | Live semantics: event payloads, tick cadence, accepted/deferred completion, restarting, second-run response, resume after stop, approval source | tutor/world at M7 | M7 | captured payloads | open |
| OI-15 | M0 Week 2 baseline | Week 2 `tests.run_prepared` fails 0 of 4 at ffb229d (run unchanged, in a scratch copy, inside the network jail). Root cause confirmed in a scratch copy: `config.toml` `[prepared] use = false` ("Friday on") and no `prepared/` folder in the committed repo; with both supplied it passes 19 of 19. Possible impact: (a) Week 3 must not cite run_prepared or the prepared-product path as passing at ffb229d; (b) the prepared-product route cannot be used for pilots from the committed harness; (c) it is evidence of a gap between the Week 2 repo and its own tests that a buyer could find, so it should go in CLAIMS.md as a known gap. Not fixed: C1 forbids changing either Week 2 repo | user (decide whether to disclose; no fix in Week 2) | CLAIMS.md honesty (M6-05); any pilot path relying on prepared products | evidence/m0/week2-baseline-netjail/, evidence/m0/week2-rootcause-netjail/, SUMMARY.md | open (recorded) |
| OI-16 | M0 correction 1 | Evaluator isolation has two layers: a code layer (src/opdesk/paths.py) and an OS layer (tools/runtime_jail.sh hides the fixture root). Runtime and evaluator still run as the same OS user, so runtime code started OUTSIDE the jail could read the fixtures. Rule for M1+: every runtime process (operator server, agents, workers) is started through tools/runtime_jail.sh; a test per milestone must check it | engineer | M1 server start command; M3 agents | test that the running server cannot read a fixture | open (mechanism verified at M0) |
| OI-17 | docs/notes-coverage.md | Four notes items are in neither V3.1 nor a superseding decision: N11 (no managed-cloud or Deep Agents replacement), N39 (parent-node restart when a subgraph interrupts), N49 (global send cap and use of rejection/contact history), N81 (malformed-event tests). Proposed plan additions are in notes-coverage.md; N49's cap value is a business rule only the owner can set | user (approve additions); owner (N49 value) | M1 (N81), M2 (N39, N49) | approved plan text | partly resolved 25 Dec: N81 done in M1 (tests/m1), N11 settled by the user's overnight instruction (decision I-25); N39 and N49 remain for M2 |
| OI-18 | M0 interim regression | The frozen official baseline fails 3 later-added checks: interim regress on `scenarios.submitted-2` shows 3 FAIL, all for same-follow-up-twice 1.0.5. These checks were added for the never-uploaded 1.0.6 fix. The working set passes (0 FAIL). Impact: the M6 evals must treat these as known weaknesses of the baseline, not as new regressions | engineer | M6-01 baseline interpretation | evidence/m0/interim-regress-scenarios.submitted-2.log | open (recorded) |
| OI-19 | M1 (I-15, I-16) | Session lifecycle is not defined by the contract: how a run ends without stop, what Sim Hours expects when a second run_id arrives while one is open, whether expires_at is virtual or real time. Local behaviour: second run held (tool error) until the owner closes the open one; a stop ends only the sessions open at that moment | tutor / M7 observation | start of the graded run after a practice run | captured start_session/stop traffic | open; runbook says: before the graded run, check `status`, and close any open practice session with `python -m opdesk.cli close-session` |
| OI-20 | M1 | Codex CLI 0.179.0 here cannot execute tools ("codex-code-mode-host" not installed; disabling the feature disables execution). Codex therefore cannot be an agent that calls tools in our architecture as installed; it can review text and answer prompts (verified). Programmatic use as an operator model role is possible only as text-in/text-out via `codex exec` | engineer (M2 benchmark) | M2 model roles | measured | open |
| OI-21 | M1 third review (H7) | LangGraph checkpoints are in a separate SQLite file (checkpoints.db), so the checkpoint fence (FencedSaver) checks the lock and then writes: a window of milliseconds in which a lock could expire between check and write. Business effects are fenced inside their own transaction, so the window can at most add a checkpoint that a successor overwrites and re-runs idempotently | engineer | none for correctness of effects; noted for honesty | — | open (accepted limit, recorded) |
| OI-22 | M1 third review (M2/H13) | Deadlines inside our process are bounded (stop: one transaction, busy_timeout 10 s, < 15 s; describe: no database). Time spent in the relay transport itself (Sim Hours → relay → us → relay) is outside our control; the relay client uses a 40 s HTTP timeout. Live latency is only measurable at M7 | M7 observation | contract deadlines in the live run | relay.jsonl seconds field | open |

### Sim Hours check, 25 Dec 06:01 UTC (read-only; user clarification 9)
my_agent_scenarios: only Week 2 assignments (halden-trail, larkspur-pantry, factory-contract-check); practice list empty.
scenario_catalog: empty. my_endpoints: the "operator" contract v1.0.0 (describe, start_session, deliver, status, stop;
mcp-streamable-http; health true; start_policy swan_invokes) is listed; our only endpoint is the Week 2 factory one.
So graded-run length, practice availability and latest safe start are still NOT visible (OI-09, OI-13). Re-checked at
each milestone boundary; nothing is started.

### OI-23 (25 Dec, M2): two approval stores
M1's workflow skeleton keeps interrupt approvals in table `approvals` (workflow.py); M2's authority path is
`approval_requests` (approvals.py: exact action, expiry, revocation, consumed owner nonces). One source of truth is
required (brief req. 4). Assigned to M3 step 3: agent workflows create and read approval_requests only; the M1 table is
then read-only legacy, and M1-03/M2-05 tests are rerun. Not changed in M2 to avoid reworking passing M1 code twice.

### OI-24 (25 Dec, M2): last local check vs the remote call
The full gate and the in-flight mark commit in one transaction, and a last look at stop/pause runs just before the
call. Between that last commit and the provider receiving the call, an opt-out or stop cannot be applied by a local
check (Codex review H12 says the same). Such a message counts as in flight in the stop answer. Closing it fully
needs provider-side fencing or cancellation; to be checked against the live services at M7.

### OI-25 (25 Dec, M2): pilot capacity reservation
check_pilot counts active pilots; it does not reserve the slot. There is no pilot_order adapter in M2, so no order
can be placed. M3 step 5 adds the adapter WITH a transactional capacity reservation (review limits note).

### Sim Hours check at the M2 boundary (25 Dec, read-only: my_agent_scenarios, scenario_catalog, reference docs)
The Week 3 assignments are now visible (none started):
| Assignment | scenario_id | duration_ms (simulated) | attempts | scoring | due |
|---|---|---|---|---|---|
| TRP2 Week 3 Practice Run: The Market Week (not graded) | market-week-practice 1.2.1 (operator@1.0.0) | 691,200,000 = 192 h = 8 sim days | 10 | best of 10 (pass@10) | 2026-12-26T20:00Z |
| TRP2 Week 3 Final Run: The Market Week | market-week-final 1.2.1 (Staff Hold-out) | 2,419,200,000 = 672 h = 28 sim days | 6 | best of 6 (pass@6) | 2026-12-26T20:00Z |
The practice library itself (scenario_catalog) is empty; the practice run is an assignment.
Real (wall-clock) length: NOT published. The contracts reference says runs are driven on "a compressed clock"
(endpoint-runs#the-driver-executor) and that only virtual_now counts (factory-contract-v1#5-virtual-time); no
compression ratio was found. Ask Swan search timed out twice. Therefore the latest safe start time CANNOT be computed
yet. The safe way to learn it is the practice run (not graded), started by the user. Start policy of the operator
contract: swan_invokes (Sim Hours calls start_session). Not started: graded run needs the user's approval.

### OI-26 (25 Dec, M2 review 5): virtual time moving backwards
S1 showed that a caller passing an older virtual time can make an expired approval look valid. S1 itself is fixed at
its root (only the newest asking of a question authorizes). A global rule that virtual time never moves backwards at
any entry point (deliver, dispatch, approval) is checked in M3 with the event loop, where virtual_now arrives.

### OI-25 resolved (25 Dec, M3)
Root cause and fix: evidence/m3/root-causes-delivery.md (D1: the capacity rule read rows nothing wrote; now the
reservation is written in the admission transaction, released on cancel/definite hold, kept on an unclear result,
turned into 'ordered' on provider success; same prospect never gets a second pilot). Also D2 (no adapter for
pilot_order/book_call; now the product's named channel) and D3 (a provider's definite refusal was recorded as sent).
Tests: tests/m3/test_m3_06_delivery.py, 15 tests, 14 of them failing on the pre-fix snapshot
(evidence/m3/delivery-prefix-run.txt); the channel-change test was added after.

### OI-27 (25 Dec, M3): opt-outs and declines are stored per person, not per run
`people` (M2 migration 004) has no run scope, so an opt-out recorded in a practice run also blocks that person id
in a later run. This is the safe direction (R01: never contact someone who asked to be left alone), and the brief's
memory scope "each prospect and person ... whether they want to hear from you" supports keeping it. Risk: if two
Sim Hours runs reuse a person id for different simulated people, a later run holds contact it could have made. To be
checked in M7 with real run payloads (do world person ids repeat across runs?); decision on retention is the owner's
(OI-07, memory retention / cross-run scope).

### OI-28 (25 Dec, M3 infra re-check): four medium findings deferred
C: reconciliation can make a genuine inquiry reply look premature; D: direct owner-proof failures leave no registry
refusal audit; E: a temporary hold after approval still consumes the follow-up assignment; F: the daily report counts
pilot notices as due sales follow-ups. Details and scenarios: evidence/m3/infra-recheck.md. None lets an unapproved
or opted-out message out; fix in M4 if time allows.

### OI-29 (25 Dec, M3): known limits of model-assisted interpretation (I-53)
On the integrated held-out run: "We need it by <date>" also records a `need` fact (3 cases; budget and authority are
still required for full qualification); the fixed-rule opt-out override stops contact for "Please don't stop emailing
me" and for a third-party unsubscribe (safe direction, loses a prospect); two intent misreads (conditional interest ->
price question; "not interested in a call, but what's the price?" -> decline). Free-model latency median ~10 s, max
45 s; outages fall back to the fixed rules. The writer of the test set also wrote the prompt (bias limited by the frozen
hash and a single held-out run). Outreach model-written quality is unmeasured.

### OI-30 (25 Dec, M5): a repeated demand gets a reply every time (pre-existing since M3)
The scripted market answers every message; persona B2 repeats the same discount demand each time. The Conversation
agent replies (after owner approval) to every repeat: in the 4-week local cycle one person got 82 replies. At M4 the
loop ended only by chance (an owner price change made the last approved reply stale). Not changed in M5: limiting
replies to a repeated identical demand is a behaviour decision for the owner. Affects message counts and approvals.

### OI-31 (25 Dec, M5): the free interpreter route is rate-limited
On 25 Dec the OpenRouter free route for the interpreter and checker answered 0 of 88 calls (HTTP 429); the same model
on NVIDIA's own API answered 88/88 (Conversation 36/40, Inquiry 47/48, median 8.3 s). Gemini Flash-Lite answered 34/88
(429s); Nemotron Lightning 31/40 and 40/48 with 8 timeouts; Qwen timed out 5/5. NVIDIA is free (user, 25 Dec).
Adding NVIDIA as the first route needs a new client and a cost guard for a provider that reports no cost (M7).
**OI-30 resolved 25 Dec (I-61, user decision):** five answers, one holding message, then silence. Local cycle (after the
correction below): sent messages 628 -> 194; the B2 person 82 replies -> 6 (5 answers + 1 holding message). Root cause: each inbound was handled on its own, with no
count of earlier identical requests, and the market answers every message.
Correction the same night: counting identical TEXT under-counted (the simulated person appends a fact to some repeats,
so sami-okoro got 7 answers); counting is now by person + interpreted kind of request (tests/m5/test_repeated_demand.py
test_same_request_with_changing_details_is_still_counted).
