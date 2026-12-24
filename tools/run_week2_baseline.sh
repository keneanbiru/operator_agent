#!/usr/bin/env bash
# Runs the Week 2 harness's own offline tests UNCHANGED in a scratch copy (never in the original repository),
# with provider and relay keys removed from the environment (unshare -n is not permitted on this machine; the scripts were read: they use a fake relay and fake GitHub on localhost), and records each command's exit code and output.
#   tools/run_week2_baseline.sh <scratch_dir> <evidence_dir>
set -u
SRC="$HOME/trp2-week2-lab/delivery-harness"
WORK="$1/delivery-harness-copy"; EV="$2"
rm -rf "$WORK"; mkdir -p "$1" "$EV"; EV="$(realpath "$EV")"
cp -a "$SRC" "$WORK"
cd "$WORK"
echo "copy of $SRC at $(git rev-parse HEAD) into $WORK" > "$EV/week2-baseline.txt"
for t in "python3 tests/test_github_repo.py" "python3 tests/test_world_down_start.py" "python3 -m tests.run_offline" \
         "python3 -m tests.run_fake_sim" "python3 -m tests.run_prepared"; do
  start=$(date +%s)
  env -u OPENROUTER_API_KEY -u GEMINI_API_KEY -u NVIDIA_API_KEY -u GITHUB_BOT_TOKEN -u SIMHOURS_RELAY_KEY \
    timeout 900 bash -c "$t" > "$EV/out.tmp" 2>&1
  code=$?
  name=$(echo "$t" | tr ' /.' '___')
  mv "$EV/out.tmp" "$EV/week2-$name.log"
  echo "exit=$code seconds=$(( $(date +%s) - start )) cmd=$t" | tee -a "$EV/week2-baseline.txt"
done
