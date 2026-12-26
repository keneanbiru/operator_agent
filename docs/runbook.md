# Runbook — exact commands

All commands from the repository root. Environment variables are named, never their values.

| Purpose | Command |
|---|---|
| Create env | `micromamba create -y -n operator -c conda-forge python=3.12` |
| Install | `micromamba run -n operator python -m pip install -r requirements.lock` |
| Inventory | `micromamba run -n operator python -I tools/inventory.py evidence/m0/inventory.json` |
| M0 tests + evidence (no network, evaluator jail) | `micromamba run -n operator python -I tools/run_suite.py m0 tests/m0 -m "not install"` |
| M0 runtime-jail suite (fixtures hidden) | `micromamba run -n operator python -I tools/run_suite.py --runtime-jail m0 tests/m0_runtime` |
| Clean-install test (only suite with network: PyPI) | `micromamba run -n operator python -I tools/run_suite.py --allow-network m0 tests/m0/test_m0_04_environment.py -m install` |
| Verify fixtures | `micromamba run -n operator python -I tools/fixtures.py verify` |
| Interim regression (evaluator) | `micromamba run -n operator python -I tools/run_interim_regress.py <scenarios-folder>` |
| Run anything with no network | `tools/netjail.sh <cmd>`; runtime code: `tools/runtime_jail.sh <cmd>` |
| Secret scan | `micromamba run -n operator python -I tools/secret_scan.py` |
| Backup | `micromamba run -n operator python -I tools/backup.py make <label>` |
| Verify backup | `micromamba run -n operator python -I tools/backup.py verify ~/backups/trp2-week3-operator/<file>.tar.gz` |
| Restore from bundle | `git clone ~/backups/trp2-week3-operator/<file>.bundle restored` |
| Week 2 offline baseline (scratch copy, inside the network jail) | `tools/run_week2_baseline.sh <scratch_dir> <evidence_dir> [rootcause]` |

Modes: `OPDESK_MODE` = UNIT_TEST (default) | LOCAL_SIM | SIM_HOURS. Live writes also need
`OPDESK_LIVE_WRITES=I_HAVE_USER_APPROVAL`, set only by the user for an approved live run.
Keys stay in ~/.config/copperline/*.env and are loaded only into a subshell.
| Regenerate lockfile | `micromamba run -n operator python -m pip list --format=freeze > requirements.lock` (not `pip freeze`) |

## M1: the operator process (added 25 Dec)

Tests (offline, inside the jails; nothing reaches the network):
```
micromamba run -n operator python -I tools/run_suite.py m1 tests/m1                    # evaluator netjail
micromamba run -n operator python -I tools/run_suite.py --runtime-jail m1 tests/m1_runtime   # fixtures hidden
```

Owner key (once per data folder; the owner runs this, never an agent):
```
OPDESK_DATA_DIR=<data> micromamba run -n operator python -m opdesk.cli init-owner
```

Local start (no relay, loopback only):
```
OPDESK_DATA_DIR=<data> PORT=8090 tools/operator_jail.sh ~/micromamba/envs/operator/bin/python -m opdesk.server
```

Live start (M7, ONLY after the user's approval; the user registers the endpoint and types the key in the shell):
```
OPDESK_MODE=SIM_HOURS OPDESK_DATA_DIR=<data> SIMHOURS_RELAY_KEY=<typed by the user> \
  tools/operator_jail.sh ~/micromamba/envs/operator/bin/python -m opdesk.server
```
World writes stay refused unless OPDESK_LIVE_WRITES=I_HAVE_USER_APPROVAL is also set (src/opdesk/mode.py).

Before the graded run (OI-19): check `status`; if a practice run is still open, the next run_id is HELD (tool error),
not started. Close the practice run first:
```
OPDESK_DATA_DIR=<data> micromamba run -n operator python -m opdesk.cli close-session <practice_run_id> "practice finished"
```
Approve or refuse a waiting action (local test workflows):
```
OPDESK_DATA_DIR=<data> micromamba run -n operator python -m opdesk.cli decide <approval_id> approved|refused
```

One server per data folder: a second `opdesk.server` on the same folder exits with "another operator process is
using ..." (decision I-29). The owner commands (`opdesk.cli decide`, `close-session`) may run while the server runs.

## Graded run (Market Week final) — the user starts it; Claude never does
1. Start the operator (live desk, fresh data folder):
   `PORT=8091 tools/run_live.sh $HOME/opdesk-live/final desk`
   The first line must say `relay on; discovery False; live desk True`.
2. Contract check on the website account's endpoint **kenean_operator2** (operator@1.0.0): must pass.
   Two Sim Hours accounts exist (verified 26 Dec): the claude.ai connector is signed in to a different account
   (endpoints kenan-delivery-harness, 627aa17c, kenan-operator-desk a83fcb45, and both practice runs) than the
   website account the user submits from (kenean-trp2-week2-harness, kenean-operator [wrong contract
   contract-check@1.0.0, unused], kenean_operator2). operator-relay.env holds kenean_operator2's key since 07:44 EAT.
   The connector cannot see the website account: the user clicks everything there.
3. Start the run from the website, on kenean_operator2: scenario `market-week-final` (6 attempts, best counts,
   due 26 Dec 20:00 UTC; the assignment id 4a2726de… seen through the connector belongs to the other account).
   Practice took about 13 real minutes for 8 virtual days; the final has 28.
4. Watch: `trace_steps` rows with trigger 'live_desk' in $HOME/opdesk-live/final/operator.db.
5. Kill switch: the Sim Hours stop, or stop the server by the python pid on port 8091 (`ss -ltnp | grep ':8091 '`).
6. After it closes: run_debrief for the run id; stop the server by pid.
