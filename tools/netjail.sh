#!/usr/bin/env bash
# Run a command with NO network: a new network namespace (bwrap --unshare-net) that has only loopback.
# The whole file system is read-only except the repository, an optional extra writable folder ($NETJAIL_RW) and /tmp.
# Verified 24 Dec 2026: inside, /proc/net/dev lists only lo, /proc/net/route is empty, connect() gives ENETUNREACH,
# DNS fails, loopback works, and the namespace id differs from the host's (tests/m0/test_m0_07_isolation.py).
#   tools/netjail.sh <command...>
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
ARGS=(--unshare-net --die-with-parent --ro-bind / / --dev /dev --proc /proc --tmpfs /tmp --bind "$REPO" "$REPO")
if [ -n "${NETJAIL_RW:-}" ]; then mkdir -p "$NETJAIL_RW"; ARGS+=(--bind "$NETJAIL_RW" "$NETJAIL_RW"); fi
if [ -n "${NETJAIL_HIDE:-}" ]; then for d in $NETJAIL_HIDE; do [ -e "$d" ] && ARGS+=(--tmpfs "$d"); done; fi
exec env OPDESK_NETJAIL=1 bwrap "${ARGS[@]}" "$@"
