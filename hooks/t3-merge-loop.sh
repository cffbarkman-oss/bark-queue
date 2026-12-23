#!/bin/bash
# PR-BQ-C: merge-loop helper. t3-mm-batch.sh and t3-merge-loop.sh are not in this repository (they live on the T3 host).
# This script retries with backoff and logs every failure. It never treats a one-shot marker as a permanent skip of a
# transient error, and it never merges: auto-merge stays in the runner and is off unless settings auto_merge.enabled is true.
set -u
Q=${BQ_HOME:-/home/bark/code/bark-queue}
BQ=${BQ_BIN:-python3 "$Q/bqueue.py"}
LOG=${BQ_MERGE_LOOP_LOG:-$Q/logs/merge-loop.log}
REPO=${1:-BLOOM}
TRIES=${BQ_MERGE_LOOP_TRIES:-5}
mkdir -p "$(dirname "$LOG")"
stamp() { date '+%F %T %Z'; }
run() {
  local n=1 delay=5 rc=0
  while [ "$n" -le "$TRIES" ]; do
    echo "$(stamp) try $n/$TRIES: $*" >> "$LOG"
    # shellcheck disable=SC2086
    if $BQ "$@"; then return 0; fi
    rc=$?
    echo "$(stamp) FAIL rc=$rc try $n/$TRIES: $*" >> "$LOG"
    n=$((n + 1))
    [ "$n" -le "$TRIES" ] && sleep "$delay"
    delay=$((delay * 2))
  done
  echo "$(stamp) ALERT: $* failed after $TRIES tries (rc=$rc); not stalling on a one-shot marker (PR-BQ-C)" >> "$LOG"
  echo "ALERT: $* failed after $TRIES tries (rc=$rc)" >&2
  return "$rc"
}
# Auto-rebind: skip-tried now ignores transient refusals (PR-BQ-C), so a GitHub blip is retried on the next pass.
run rebind --all --apply --skip-tried --done-only --by merge-loop
# Inspect only. Merges, when opted in, are the runner's am_tick.
run auto-merge-check --repo "$REPO" --dry-run
