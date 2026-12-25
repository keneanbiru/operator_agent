#!/usr/bin/env bash
# Start the REAL operator process (live use, M7) with the evaluator fixture area hidden but the network kept
# (the relay and the world need it). Read-only file system except the repository, the data folder and /tmp.
# OI-16: every runtime process is started through this script (or runtime_jail.sh for offline tests).
#   OPDESK_DATA_DIR=<dir> tools/operator_jail.sh python -m opdesk.server
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
FIX="${OPDESK_FIXTURES:-$HOME/trp2-week3-fixtures}"
DATA="${OPDESK_DATA_DIR:-$REPO/data}"
mkdir -p "$DATA"
ARGS=(--die-with-parent --ro-bind / / --dev /dev --proc /proc --tmpfs /tmp --bind "$REPO" "$REPO" --bind "$DATA" "$DATA")
[ -e "$FIX" ] && ARGS+=(--tmpfs "$FIX")
exec env OPDESK_RUNTIME_JAIL=1 OPDESK_DATA_DIR="$DATA" PYTHONPATH="$REPO/src" bwrap "${ARGS[@]}" "$@"
