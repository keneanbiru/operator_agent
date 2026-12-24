# Runbook — exact commands

All commands from the repository root. Environment variables are named, never their values.

| Purpose | Command |
|---|---|
| Create env | `micromamba create -y -n operator -c conda-forge python=3.12` |
| Install | `micromamba run -n operator python -m pip install -r requirements.lock` |
| Inventory | `micromamba run -n operator python -I tools/inventory.py evidence/m0/inventory.json` |
| M0 tests + evidence | `micromamba run -n operator python -I tools/run_suite.py m0 tests/m0` |
| Secret scan | `micromamba run -n operator python -I tools/secret_scan.py` |
| Backup | `micromamba run -n operator python -I tools/backup.py make <label>` |
| Verify backup | `micromamba run -n operator python -I tools/backup.py verify ~/backups/trp2-week3-operator/<file>.tar.gz` |
| Restore from bundle | `git clone ~/backups/trp2-week3-operator/<file>.bundle restored` |
| Week 2 offline baseline (in a scratch copy, never in the original) | `tools/run_week2_baseline.sh <scratch_dir>` |

Modes: `OPDESK_MODE` = UNIT_TEST (default) | LOCAL_SIM | SIM_HOURS. Live writes also need
`OPDESK_LIVE_WRITES=I_HAVE_USER_APPROVAL`, set only by the user for an approved live run.
Keys stay in ~/.config/copperline/*.env and are loaded only into a subshell.
| Regenerate lockfile | `micromamba run -n operator python -m pip list --format=freeze > requirements.lock` (not `pip freeze`) |
