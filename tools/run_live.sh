#!/usr/bin/env bash
# Start the operator front door for a LIVE Sim Hours run over the relay (M7).
#   tools/run_live.sh <data_dir> discovery     read-only: world writes stay forbidden (mode.LiveWriteForbidden)
#   tools/run_live.sh <data_dir> desk          the live desk acts (world writes): only for a run the user approved
# Reads ONLY ~/.config/copperline/operator-relay.env (OPERATOR_RELAY_KEY, mode 600): the Week 3 operator endpoint's
# relay key. The Week 2 factory endpoint's key (simhours.env) is never read here. Keys are never printed.
set -euo pipefail
data="${1:?usage: tools/run_live.sh <data_dir> discovery|desk}"
mode="${2:?usage: tools/run_live.sh <data_dir> discovery|desk}"
case "$mode" in discovery|desk) ;; *) echo "mode must be discovery or desk" >&2; exit 2;; esac
keyfile="$HOME/.config/copperline/operator-relay.env"
[ -f "$keyfile" ] || { echo "missing $keyfile (register the operator endpoint first)" >&2; exit 2; }
perm=$(stat -c %a "$keyfile")
[ "$perm" = "600" ] || { echo "$keyfile must be mode 600 (is $perm)" >&2; exit 2; }
cd "$(dirname "$0")/.."
mkdir -p "$data"
(
  set -a; . "$keyfile"; set +a
  [ -n "${OPERATOR_RELAY_KEY:-}" ] || { echo "OPERATOR_RELAY_KEY not set in $keyfile" >&2; exit 2; }
  export SIMHOURS_RELAY_KEY="$OPERATOR_RELAY_KEY"; unset OPERATOR_RELAY_KEY
  # desk mode: the model layer (src/opdesk/live_ai.py) uses Codex (its own login, CODEX_HOME) and, as fallback, the
  # free NVIDIA route. ONLY NVIDIA_API_KEY is taken from keys.env (mode 600); no other key is loaded.
  models="$HOME/.config/copperline/keys.env"
  if [ "$mode" = "desk" ]; then
    export OPDESK_JAIL_CODEX_HOME="$HOME/trp2-week2-lab/codex-home" OPDESK_CODEX_HOME="$HOME/trp2-week2-lab/codex-home"
  fi
  if [ "$mode" = "desk" ] && [ -f "$models" ] && [ "$(stat -c %a "$models")" = "600" ]; then
    NVIDIA_API_KEY="$(sed -n 's/^NVIDIA_API_KEY=//p' "$models" | head -1 | tr -d "\"'\r")"; export NVIDIA_API_KEY
  fi
  export OPDESK_DATA_DIR="$data" OPDESK_MODE=SIM_HOURS PYTHONPATH="$PWD/src"
  unset OPDESK_LIVE_WRITES OPDESK_LIVE_DESK OPDESK_DISCOVERY
  if [ "$mode" = "discovery" ]; then export OPDESK_DISCOVERY=1; else export OPDESK_LIVE_WRITES=I_HAVE_USER_APPROVAL OPDESK_LIVE_DESK=1; fi
  # OI-16: every runtime process starts through the operator jail (fixtures hidden, read-only system, network kept)
  exec tools/operator_jail.sh "$HOME/micromamba/envs/operator/bin/python" -m opdesk.server     # no -I: it would drop PYTHONPATH (our own code)
)
