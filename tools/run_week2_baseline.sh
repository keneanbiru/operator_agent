#!/usr/bin/env bash
# Runs the Week 2 harness's own offline tests UNCHANGED in a scratch copy (never in the original repository),
# with NO network: each test runs inside tools/netjail.sh (bwrap --unshare-net; only loopback). Provider and relay
# key variables are also removed (defence in depth, not the isolation mechanism). Records exit code and output.
# Optional 3rd argument "rootcause": also supply prepared/ (from ~/trp2-week2-harness) and set [prepared] use = true
# IN THE SCRATCH COPY ONLY, to confirm the root cause of the run_prepared failure.
#   tools/run_week2_baseline.sh <scratch_dir> <evidence_dir>
set -u
SRC="$HOME/trp2-week2-lab/delivery-harness"
WORK="$1/delivery-harness-copy"; EV="$2"
rm -rf "$WORK"; mkdir -p "$1" "$EV"; EV="$(realpath "$EV")"
cp -a "$SRC" "$WORK"
JAIL="$(cd "$(dirname "$0")" && pwd)/netjail.sh"
if [ "${3:-}" = "rootcause" ]; then
  cp -a "$HOME/trp2-week2-harness/prepared" "$WORK/"
  sed -i 's/^use = false /use = true  /' "$WORK/config.toml"
fi
cd "$WORK"
echo "copy of $SRC at $(git rev-parse HEAD) into $WORK" > "$EV/week2-baseline.txt"
TESTS=("python3 tests/test_github_repo.py" "python3 tests/test_world_down_start.py" "python3 -m tests.run_offline" "python3 -m tests.run_fake_sim" "python3 -m tests.run_prepared")
[ "${3:-}" = "rootcause" ] && TESTS=("python3 -m tests.run_prepared")
for t in "${TESTS[@]}"; do
  start=$(date +%s)
  env -u OPENROUTER_API_KEY -u GEMINI_API_KEY -u NVIDIA_API_KEY -u GITHUB_BOT_TOKEN -u SIMHOURS_RELAY_KEY \
    NETJAIL_RW="$1" timeout 900 "$JAIL" bash -c 'echo "netns=$(readlink /proc/self/ns/net) ifaces=$(tail -n +3 /proc/net/dev | cut -d: -f1 | tr -d " " | tr "\n" ",")"; '"$t" > "$EV/out.tmp" 2>&1
  code=$?
  name=$(echo "$t" | tr ' /.' '___')
  mv "$EV/out.tmp" "$EV/week2-$name.log"
  echo "exit=$code seconds=$(( $(date +%s) - start )) cmd=$t" | tee -a "$EV/week2-baseline.txt"
done
