#!/bin/bash
# registers-stale.sh <run-id> <sha> (queue-51, Charlie t253u, 16 Dec 2026): is the red CI run <run-id> on BLOOM main at <sha>
# only stale aggregate registers (BLOOM #283: PRs commit fragments, a ci(docs-registers-refresh) PR renders the aggregates)?
# Prints one line: "stale-only ...", "not ..." (both cached per sha in registers-stale/<sha>.verdict), "pending ..." (another
# verification is running) or "unknown ..." (a transient gh/git/npm failure, not cached). main-watch starts it in the background
# and reads only the cached verdict of the sha it is judging.
# 1. hooks/regstale.py: only gates (22)/(24) failed, check-all's final line names only index, counts, map, selftest and
#    unit tests, and every detail line of each failed gate is an aggregate staleness form (queue-51b).
# 2. A detached checkout of <sha> (the authority): scripts/registers-refresh.mjs --check reports stale; rendering changes
#    nothing but the five aggregate registers; after it index and counts pass in --mode=main and map passes in main mode; then,
#    after npm run build as in CI, node scripts/selftest.mjs passes (the real tree passes all its checks, every mutation is
#    caught) and npm test passes (on a push to main the unit tests run only in the gates job, where the stale pretest stopped
#    them).
# Read-only on GitHub (gh run view only); never pushes. Fails closed: anything unexpected is "not".
set -u
RID=$1; SHA=$2
Q=${MAIN_WATCH_Q:-/home/bark/code/bark-queue}
REPO=${MAIN_WATCH_REPO:-cffbarkman-oss/BLOOM}
SRC=${REGSTALE_CHECKOUT:-/home/bark/code/BLOOM-host-runners}
# main-watch kills this after 1800 s; every step gets at most what is left of this budget, so a slow build or test run is a
# cached "not" (never a verification that is killed, leaves no verdict and starts again on the next tick).
BUDGET=${REGSTALE_BUDGET_S:-1740}
D=$Q/registers-stale; mkdir -p "$D"
case "$SHA" in *[!0-9a-f]*|"") echo "not bad sha"; exit 0;; esac
case "$RID" in *[!0-9]*|"") echo "not bad run id"; exit 0;; esac
case "$BUDGET" in *[!0-9]*|"") BUDGET=1740;; esac
V=$D/$SHA.verdict
[ -s "$V" ] && { cat "$V"; exit 0; }
exec 8>"$D/.lock"
flock -n 8 || { echo "pending verification running"; exit 0; }
[ -s "$V" ] && { cat "$V"; exit 0; }
put() { echo "$*" > "$V.tmp" && mv "$V.tmp" "$V"; cat "$V"; }
tmpno() { echo "unknown $*"; exit 0; }   # a transient failure (gh, git, npm): not cached, the next main-watch tick tries again
left() { local l=$((BUDGET - SECONDS)); [ "$l" -lt "$1" ] && echo "$l" || echo "$1"; }   # min(cap, seconds left)
# step <cap-seconds> <what> <command...>: runs the command in the checkout within min(cap, budget left); a failure or a
# time-out is a cached "not <what> ...".
step() {
  local cap=$1 what=$2 t rc; shift 2
  t=$(left "$cap"); [ "$t" -gt 0 ] || { put "not out of time before $what (budget ${BUDGET}s)"; exit 0; }
  timeout "$t" "$@" >/dev/null 2>&1; rc=$?
  [ "$rc" -eq 124 ] && { put "not $what timed out after ${t}s"; exit 0; }
  [ "$rc" -eq 0 ] || { put "not $what"; exit 0; }
}
r=$(cd "$Q" && timeout "$(left 600)" python3 -I "$Q/hooks/regstale.py" "$REPO" "$RID" 2>/dev/null | head -1)
case "$r" in stale-only*) ;; unknown*|"") tmpno "regstale: ${r:-no answer}";; *) put "not ${r#not }"; exit 0;; esac
AGG="README.md docs/package-index.md docs/architecture.md docs/state-of-the-project.md docs/research/bark-map.md"
git -C "$SRC" fetch -q origin main 2>/dev/null
git -C "$SRC" cat-file -e "$SHA^{commit}" 2>/dev/null || tmpno "commit $SHA not readable"
# BLOOM's registers mode is main for a detached HEAD on origin/main, as in CI; map, selftest and npm test take it from Git.
git -C "$SRC" merge-base --is-ancestor "$SHA" origin/main 2>/dev/null || tmpno "commit $SHA is not on origin/main yet"
W=$(mktemp -d "$D/wt.XXXXXX")   # private, unpredictable checkout under the queue home (never a guessable /tmp path)
git -C "$SRC" worktree add -q --detach "$W" "$SHA" 2>/dev/null || { rmdir "$W" 2>/dev/null; tmpno "worktree failed"; }
cleanup() { git -C "$SRC" worktree remove --force "$W" 2>/dev/null; }
trap cleanup EXIT
trap 'exit 1' TERM INT HUP   # main-watch's timeout: still remove the checkout
cd "$W"
[ -f scripts/registers-refresh.mjs ] || { put "not no scripts/registers-refresh.mjs at $SHA"; exit 0; }
[ -f scripts/selftest.mjs ] || { put "not no scripts/selftest.mjs at $SHA"; exit 0; }
t=$(left 600); [ "$t" -gt 0 ] || { put "not out of time before npm ci (budget ${BUDGET}s)"; exit 0; }
timeout "$t" npm ci --no-audit --no-fund >/dev/null 2>&1 || tmpno "npm ci failed"
node scripts/registers-refresh.mjs --check >/dev/null 2>&1 && { put "not aggregates are current at $SHA: the red gates are something else"; exit 0; }
node scripts/registers-refresh.mjs >/dev/null 2>&1 || { put "not registers-refresh failed"; exit 0; }
changed=$(git status --porcelain | awk '{print $2}')   # before the build, which writes its own outputs
for f in $changed; do case " $AGG " in *" $f "*) ;; *) put "not the refresh changed $f"; exit 0;; esac; done
[ -n "$changed" ] || { put "not the refresh changed nothing"; exit 0; }
step 300 "index still fails after the refresh" node scripts/index.mjs --check --mode=main
step 300 "counts still fail after the refresh" node scripts/counts.mjs --check --mode=main
step 300 "map still fails after the refresh" node scripts/map-check.mjs
step 900 "npm run build failed after the refresh" npm run build
step 600 "selftest still fails after the refresh" node scripts/selftest.mjs
step 900 "npm test (unit tests) fails after the refresh" npm test
put "stale-only $SHA run $RID: $(echo "$r" | cut -d' ' -f2-); refresh renders $(echo $changed | wc -w) aggregate(s); index, counts, map, selftest and npm test pass after it"
