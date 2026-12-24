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
