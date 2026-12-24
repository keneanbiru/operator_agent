#!/usr/bin/env bash
# Run RUNTIME code (agents, operator server) with no network AND with the evaluator fixture area hidden:
# the fixture root is replaced by an empty tmpfs, so sealed/rubric files and course sources cannot be read at all.
#   tools/runtime_jail.sh <command...>
set -euo pipefail
FIX="${OPDESK_FIXTURES:-$HOME/trp2-week3-fixtures}"
export NETJAIL_HIDE="$FIX"
exec env OPDESK_RUNTIME_JAIL=1 "$(dirname "$0")/netjail.sh" "$@"
