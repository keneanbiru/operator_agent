# Decisions

Approved design decisions are in plan V3.1 (docs/sources/plan-v3.1.md): D01–D16, conversation decisions 1–17 and
conditions C1–C8. This file records only what the implementation decided on top of them, with source and evidence.
Labels: VERIFIED (observed), ASSUMPTION, UNKNOWN.

## M0 implementation decisions (24 Dec 2026)

| ID | Decision | Why / evidence | Alternatives considered |
|---|---|---|---|
| I-01 | Package name `opdesk` (src/opdesk) | `operator` is a Python standard-library module; shadowing it breaks imports | `operator_agent` (longer) |
| I-02 | Environment: micromamba env `operator`, Python 3.12.16 (conda-forge), packages from `requirements.lock` (`pip list --format=freeze`, NOT `pip freeze`: see M0 failure 1) | Plan decision 15/§13; Python 3.12 is the version RESEARCH.md tested on 23 Dec. VERIFIED by tests/m0/test_environment.py | `.venv` only (no pinned interpreter) |
| I-03 | Pinned: langgraph 1.3.6, langgraph-checkpoint 4.4.2, langgraph-checkpoint-sqlite 3.2.0, mcp 2.4.1, httpx 0.29.0, PyYAML 6.0.5, jsonschema 4.26.0, pytest 9.2.0, pytest-timeout 2.4.0 | Versions actually installed 24 Dec (requirements.lock); API behaviour checked by M0-04 smoke tests | — |
| I-04 | Model calls will use plain HTTPS to OpenAI-compatible endpoints via httpx (no provider SDK) | Same three providers expose OpenAI-compatible APIs (Week 2 config.toml base_url values); one code path, fewer dependencies (C6) | provider SDKs |
| I-05 | `mcp` SDK installed for its client, to test our server against a real MCP client (M1-01) | Plan M1-01 "actual local MCP client" | own JSON-RPC client only (as Week 2) |
| I-06 | One traceability file `docs/traceability.yaml` replaces the two planned files docs/requirements.md + docs/traceability.md | C6 simplification; machine-checked by tests/m0/test_traceability.py so it cannot drift | two markdown files (not checkable) |
| I-07 | Evidence format: `tools/run_suite.py <milestone> <tests>` → `evidence/<milestone>/<suite>-<UTC>.junit.xml` + `.json` summary (commit, dirty flag, elapsed, exit code, per-test outcome) | Plan §0 "one machine-readable report per suite"; summary built from pytest's JUnit file, never by hand | hand-written reports |
| I-08 | Every test runs inside tools/netjail.sh (bwrap --unshare-net: own network namespace, loopback only, verified by tests/m0/test_m0_07) plus an in-process socket block (defence in depth only, does not cover subprocesses) and OPDESK_MODE=UNIT_TEST; the clean-install test is the only one outside the jail (PyPI); live world writes need OPDESK_MODE=SIM_HOURS **and** OPDESK_LIVE_WRITES=I_HAVE_USER_APPROVAL (src/opdesk/mode.py) | M0-06 "test environment cannot write to live world"; C4/no external writes | rely on not configuring a token |
| I-09 | Backups: `tools/backup.py make <label>` → ~/backups/trp2-week3-operator/<label>-<time>.tar.gz + .manifest.json + git .bundle; `verify` re-extracts and compares every hash | Plan step 7 per milestone; C8 backup location recorded | plain copies |
| I-10 | (revised by user, M0 corrections) Course documents and sealed/rubric files are kept OUTSIDE the repository in ~/trp2-week3-fixtures; only their hashes are committed (fixtures/MANIFEST.json); loaded by evaluator code via tools/fixtures.py; runtime refused by src/opdesk/paths.py and hidden by tools/runtime_jail.sh (docs/fixtures.md) | User instruction 24 Dec; evaluator isolation | git-ignored inside the repo (first M0 version) |
| I-11 | Original-repository preservation is checked by content digest: evidence/m0/baseline-originals.json holds HEAD, status and a sha256 tree digest of both Week 2 copies and the router; later milestones compare against it | C1; M6-06 | trust that nothing wrote there |
| I-12 | Runtime processes (operator server, agents, workers) are started only through tools/runtime_jail.sh (no network, fixtures hidden) | OS-level evaluator isolation, verified by tests/m0_runtime; same-OS-user limitation is OI-16 | code guard only |

## M1 implementation decisions (25 Dec 2026, overnight autonomous work; user asleep, routine engineering per instruction §8)
| ID | Decision | Why (evidence) | Alternative rejected |
|---|---|---|---|
| I-12a | I-12 refined: offline tests run the server inside tools/runtime_jail.sh (no network); the live operator is started with tools/operator_jail.sh (fixtures hidden, network kept, read-only file system except repo, data folder, /tmp) | the relay and the world need network; evidence/m1/operator-jail-check.txt shows the fixture root empty inside | running live outside any jail (OI-16 risk) |
| I-13 | Claim, durable work and first answer are committed in ONE SQLite transaction (BEGIN IMMEDIATE) for start_session, deliver and stop | removes the half-done-claim state entirely: nothing to reconcile after a crash (M1-11 tests kill after commit) | claim row + later completion (needs crash reconciliation) |
| I-14 | Same key, different payload: answer = first answer, no work, row in claim_conflicts | contract says a repeat returns the first answer; acting on a changed payload could act twice | returning an error (not in the contract) |
| I-15 | A second distinct run_id while one run is open is HELD: recorded in held_sessions and answered with a tool error (not accepted:false, which would end that run, and not a replacement). The owner can close the open run with the authenticated CLI (`close-session`), after which a retry is accepted | plan M1 step 2: never replace the open run, do not invent accepted:false; live semantics OI-14 / OI-19 | auto-replacing the old session |
| I-16 | A contract stop applies to the sessions open at that moment (they never resume); a later start_session with a NEW run_id opens a new session | a global permanent latch would make the graded run after a practice run impossible; the contract defines no resume, and none is offered | permanent global latch |
| I-17 | deliver statuses used locally: accepted = recorded and queued (NOT handled); deferred = held for review (virtual time earlier than an accepted event); ignored = recorded, nothing done (malformed, unsupported kind, no open session, session stopped). "handled" is not used in M1 because no business handler exists yet | honest status; N81; OI-14 | answering handled for queued work |
| I-18 | stop never fails on a malformed request: missing fields are recorded in the stop reason, the stop still happens; without stop_id there is no idempotency key, which is harmless (a second stop has nothing left to stop) | kill switch must always work | rejecting a malformed stop |
| I-19 | Events in M1 are recorded and acknowledged by the dispatcher only; no payload field is read (no verified payload schema). Agents are tested with internal normalized events (plan M3 step 5) | no guessed event payload fields (plan M1 step 4) | parsing guessed fields |
| I-20 | Workflow lock owner = process + worker thread, with lease renewal; stale locks of dead processes are taken back | bug found by M1-03/M1-04 on 25 Dec: a per-process owner let two threads of one process run the same thread twice | per-process owner |
| I-21 | Owner authentication = HMAC-SHA256 proof over the exact action with a 32-byte owner key (mode 600) outside agent reach; nonce accepted once | decision 14; forged, wrong-action and replayed proofs refused (M1-05, M1-10 tests) | unauthenticated CLI |
| I-22 | Standard Webhooks signing implemented and checked against the published Standard Webhooks example vector; used only if an HTTPS endpoint is ever registered (the relay is unsigned) | contract signing rule; D11 | none |
| I-23 | Secrets read from the environment are removed from it at start (take_env) so children cannot inherit them. Limit: /proc/<pid>/environ keeps the start value for the same OS user (OI-16) | defence in depth | — |
| I-24 | Codex as independent reviewer: the installed Codex CLI 0.179.0 cannot run its tools (code-mode host missing), so source files are given to it in the prompt; it reviews but does not edit or run anything. Writer = Claude, checker = Codex (different model families) | instruction §5 (writer/checker independence); measured 25 Dec | Codex reviewing its own code |
| I-25 | No managed-cloud services, no Deep Agents: the local LangGraph architecture stays (notes N11) | user instruction 25 Dec ("Do not replace the approved architecture with managed-cloud services or Deep Agents"); static test test_no_managed_cloud_or_deep_agents | — |
| I-26 | Review fixes (Codex first review, evidence/m1/codex-review-1.txt): one open session enforced in the admission transaction AND by a unique partial index; unique token file per attempt, only the winner referenced; every writing node checks session/cancel/lock-token INSIDE its write transaction; stop cancels running workflows and claimed jobs too; per-claim job lease tokens; jobs of non-open runs never claimed or revived; resume only after approved/refused; relay answers durably before ack and reads only top-level tool/args; redaction at every store/log boundary; failed COMMIT rolled back; webhook-id recorded only for write tools | each finding reproduced by a test that fails on the pre-fix commit c7e0ebf (13 of 16 directly; H3 after placing the pause between check and write; M4 passes on both by design; H8 old-code window not reproducible deterministically) | — |

## Owner parameters (plan M0 step 4)

Defaults below are the user's conversation decisions 3–8 (plan V3.1 §1). They are DEFAULTS for the local market;
in Sim Hours the owner's brief and the owner's people override them (decision 3: "Actual owner rules override defaults").

| Parameter | Value | Source | Status |
|---|---|---|---|
| Gap between unanswered contacts | 48 simulated hours | decision 3 | default |
| Max consecutive unanswered outreach | 3 | decision 3 | default |
| Quiet period after the max | 7 simulated days; new cycle needs a documented legitimate reason | decision 3 | default |
| Opt-out | immediate, until explicitly withdrawn by the person | decision 3; brief R09 | fixed |
| Approval expiry | context-aware, at most 7 simulated days, earlier when time-sensitive; one reminder at halfway; expiry is never approval | decision 4 | default |
| Qualification | interested / provisionally qualified (relevant need, credible organisational connection, meaningful meeting reason) / fully qualified only with evidence for all owner criteria | decision 5 | default; owner criteria from owner brief |
| Booking | act-and-tell only if qualified + verified availability + approved hours/duration; else wait / propose alternatives; default 30-minute introductory call; hours owner-configured, never guessed | decision 6 | default; hours HELD until owner script/brief gives them |
| Forecast scoring | Brier score + business metrics; predeclared outcome and horizon | decision 7 | fixed |
| Dreaming cadence | weekly (virtual) + targeted after significant events; skip when no new evidence | decision 8 | fixed |
| Authorized strategy settings (learning may change) | prioritisation, research approach, follow-up timing within rules | plan M5 step 1 | fixed |
| Pilot | $1,200, one small service app, up to two changes, one pilot at a time; no $350 per change | D06 | fixed |
| Budget reservation upper bounds | HELD: no paid call until the user authorises an amount (C4, decision 17) | C4 | HELD |
| Memory retention / cross-run scope | HELD: owner decision needed (OI-07) | plan §12 | HELD |
| Context limits per agent | measured at M4, not set now | D12 | NOT SET (by design) |
