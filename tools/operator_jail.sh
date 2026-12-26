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
# G1 (26 Dec): key files are read by tools/run_live.sh BEFORE the jail and passed as environment; inside, the folders
# and files that hold keys or logins are hidden, so neither the server nor a model tool it starts can read them.
for d in "$HOME/.config/copperline" "$HOME/.ssh" "$HOME/.config/gh" "$HOME/.codex" "$HOME/.gnupg"; do
  [ -d "$d" ] && ARGS+=(--tmpfs "$d")
done
for f in "$HOME/.git-credentials" "$HOME/.netrc"; do
  [ -f "$f" ] && ARGS+=(--ro-bind /dev/null "$f")
done
# desk mode only (tools/run_live.sh): Codex must write its own session files in its login folder; that one folder is
# made writable, nothing else. The login file never enters the repository or the data folder.
if [ -n "${OPDESK_JAIL_CODEX_HOME:-}" ] && [ -d "$OPDESK_JAIL_CODEX_HOME" ]; then
  ARGS+=(--bind "$OPDESK_JAIL_CODEX_HOME" "$OPDESK_JAIL_CODEX_HOME")
fi
exec env OPDESK_RUNTIME_JAIL=1 OPDESK_DATA_DIR="$DATA" PYTHONPATH="$REPO/src" bwrap "${ARGS[@]}" "$@"
