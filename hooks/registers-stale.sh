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
# queue-51c (T3 owner decision under Charlie's delegation, 16 Dec 2026): every BLOOM command (npm ci, the node scripts, npm run
# build, npm test) runs under env -i with only PATH, LANG, TZ, CI=1 and a throwaway HOME made with mktemp -d in the private
# directory, so the queue's gh config and tokens are not in BLOOM's environment or under its HOME. (The Unix user is the same:
# this hides credentials from env and $HOME, it is not a sandbox against absolute paths.)
# Read-only on GitHub (gh run view only); never pushes. Fails closed: anything unexpected is "not".
set -u
RID=$1; SHA=$2
Q=${MAIN_WATCH_Q:-/home/bark/code/bark-queue}
REPO=${MAIN_WATCH_REPO:-cffbarkman-oss/BLOOM}
SRC=${REGSTALE_CHECKOUT:-/home/bark/code/BLOOM-host-runners}
# main-watch kills this after 1800 s; every step gets at most what is left of this budget (plus timeout's 30 s -k grace), so a
# slow build or test run is a cached "not" (never a verification that is killed, leaves no verdict and starts again).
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
# need <cap-seconds> <what>: T=min(cap, budget left), or a cached "not out of time" (timeout 0 would mean no limit at all).
need() { T=$(left "$1"); [ "$T" -gt 0 ] || { put "not out of time before $2 (budget ${BUDGET}s)"; exit 0; }; }
W=""; H=""; cpid=""
cleanup() { [ -n "$W" ] || return 0; git -C "$SRC" worktree remove --force "$W/src" 2>/dev/null; rm -rf "$W"; }
# main-watch's TERM: kill the running step's process group (timeout leads its own group, so the signal would never reach a
# step that ignores TERM), then exit, which removes the checkout.
on_signal() { [ -n "$cpid" ] && { kill -KILL -- "-$cpid" 2>/dev/null; kill -KILL "$cpid" 2>/dev/null; }; exit 1; }
trap cleanup EXIT
trap on_signal TERM INT HUP
# bloom <seconds> <command...>: a BLOOM command in the checkout with BLOOM's environment only (no gh config, no tokens, a throwaway
# HOME), killed 30 s after its time-out if it ignores TERM. Returns its exit code (124 or 137: timed out).
bloom() {
  local t=$1; shift
  timeout -k 30 "$t" env -i PATH="$PATH" HOME="$H" LANG=C.UTF-8 TZ=UTC CI=1 "$@" >/dev/null 2>&1 </dev/null &
  cpid=$!; wait "$cpid"; local rc=$?; cpid=""; return "$rc"
}
# step <cap-seconds> <what> <command...>: a BLOOM command within min(cap, budget left); a failure or a time-out is a cached
# "not <what> ...".
step() {
  local cap=$1 what=$2 rc; shift 2
  need "$cap" "$what"
  bloom "$T" "$@"; rc=$?
  case "$rc" in 0) ;; 124|137) put "not $what timed out after ${T}s"; exit 0;; *) put "not $what"; exit 0;; esac
}
need 600 "regstale"
r=$(cd "$Q" && timeout -k 10 "$T" python3 -I "$Q/hooks/regstale.py" "$REPO" "$RID" 2>/dev/null | head -1)
case "$r" in stale-only*) ;; unknown*|"") tmpno "regstale: ${r:-no answer}";; *) put "not ${r#not }"; exit 0;; esac
AGG="README.md docs/package-index.md docs/architecture.md docs/state-of-the-project.md docs/research/bark-map.md"
need 120 "git fetch"
timeout -k 10 "$T" git -C "$SRC" fetch -q origin main 2>/dev/null
git -C "$SRC" cat-file -e "$SHA^{commit}" 2>/dev/null || tmpno "commit $SHA not readable"
# BLOOM's registers mode is main for a detached HEAD on origin/main, as in CI; map, selftest and npm test take it from Git.
git -C "$SRC" merge-base --is-ancestor "$SHA" origin/main 2>/dev/null || tmpno "commit $SHA is not on origin/main yet"
# Under the lock no other verification runs, so any wt.* left here is from one that was killed (SIGKILL skips the trap).
for o in "$D"/wt.*; do
  [ -d "$o" ] || continue
  git -C "$SRC" worktree remove --force "$o/src" 2>/dev/null; git -C "$SRC" worktree remove --force "$o" 2>/dev/null; rm -rf "$o"
done
git -C "$SRC" worktree prune 2>/dev/null
# A private, unpredictable directory under the queue home (never a guessable /tmp path): the checkout in src, BLOOM's HOME in it.
W=$(mktemp -d "$D/wt.XXXXXX") || tmpno "mktemp failed"
H=$(mktemp -d "$W/home.XXXXXX") || tmpno "mktemp failed"
git -C "$SRC" worktree add -q --detach "$W/src" "$SHA" 2>/dev/null || tmpno "worktree failed"
cd "$W/src" || tmpno "checkout not readable"
[ -f scripts/registers-refresh.mjs ] || { put "not no scripts/registers-refresh.mjs at $SHA"; exit 0; }
[ -f scripts/selftest.mjs ] || { put "not no scripts/selftest.mjs at $SHA"; exit 0; }
need 600 "npm ci"
bloom "$T" npm ci --no-audit --no-fund || tmpno "npm ci failed"
need 300 "registers-refresh --check"
bloom "$T" node scripts/registers-refresh.mjs --check; rc=$?
case "$rc" in
  0) put "not aggregates are current at $SHA: the red gates are something else"; exit 0;;
  124|137) put "not registers-refresh --check timed out after ${T}s"; exit 0;;
esac
step 300 "registers-refresh failed" node scripts/registers-refresh.mjs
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
