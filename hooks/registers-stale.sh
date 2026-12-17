#!/bin/bash
# registers-stale.sh <run-id> <sha> | --prove <sha> (queue-51, Charlie t253u, 16 Dec 2026): is the red CI run <run-id> on BLOOM main at <sha>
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
# queue-52 (T3 owner decision under Charlie's delegation, 16 Dec 2026): registers-stale.sh --prove <sha> runs step 2 alone (the
# same fetch, origin/main check, private checkout, env -i, budget, time-outs and lock) as soon as main moves, while main's CI is
# still running, and writes registers-stale/<sha>.proof: "proof-ok <sha> script=<sha256 of this script> changed=<a,b>",
# "proof-not <reason>" or "proof-current <sha>" (refresh --check says current); a transient failure writes nothing. The normal
# mode still runs step 1 first and still checks that <sha> is on origin/main. Only then does it read the proof: only
# "proof-ok <sha> " with this very script's hash, a non-empty subset of the five aggregates and a line 2 "took=<s>" that fits
# in the budget the verification has left stands in for step 2 (the verdict says "proof precomputed at <time>"). Any other proof (proof-not, proof-current, another sha, another hash, unreadable) runs
# step 2 in full, as before; a proof never makes a verdict by itself.
set -u
if [ "${1:-}" = --prove ]; then MODE=prove; RID=""; SHA=${2:-}; else MODE=verify; RID=${1:-}; SHA=${2:-}; fi
# The running script's hash, read before anything else (a proof is valid only for the script that made it).
SELF=$(sha256sum < "${BASH_SOURCE[0]}" 2>/dev/null | cut -d' ' -f1)
Q=${MAIN_WATCH_Q:-/home/bark/code/bark-queue}
REPO=${MAIN_WATCH_REPO:-cffbarkman-oss/BLOOM}
SRC=${REGSTALE_CHECKOUT:-/home/bark/code/BLOOM-host-runners}
# main-watch kills this after 1800 s; every step gets at most what is left of this budget (plus timeout's 30 s -k grace), so a
# slow build or test run is a cached "not" (never a verification that is killed, leaves no verdict and starts again).
BUDGET=${REGSTALE_BUDGET_S:-1740}
D=$Q/registers-stale; mkdir -p "$D"
case "$SHA" in *[!0-9a-f]*|"") echo "not bad sha"; exit 0;; esac
[ "$MODE" = prove ] || case "$RID" in *[!0-9]*|"") echo "not bad run id"; exit 0;; esac
case "$BUDGET" in *[!0-9]*|"") BUDGET=1740;; esac
V=$D/$SHA.verdict; P=$D/$SHA.proof
# cached: a verdict ends both modes (a proof is no use once there is a verdict); a proof ends only --prove.
cached() {
  [ -s "$V" ] && { [ "$MODE" = prove ] && echo "proof skipped: $SHA already has a verdict" || cat "$V"; exit 0; }
  [ "$MODE" = prove ] && [ -s "$P" ] && { cat "$P"; exit 0; }
  return 0
}
cached
exec 8>"$D/.lock"
flock -n 8 || { echo "pending verification running"; exit 0; }
cached
OUT=$V; [ "$MODE" = prove ] && OUT=$P
put() { echo "$*" > "$OUT.tmp" && mv "$OUT.tmp" "$OUT"; cat "$OUT"; }
# no <reason>: the cached negative answer, "not <reason>" (a verdict) or "proof-not <reason>" (a proof), then exit.
no() { if [ "$MODE" = prove ]; then put "proof-not $*"; else put "not $*"; fi; exit 0; }
tmpno() { echo "unknown $*"; exit 0; }   # a transient failure (gh, git, npm): not cached, the next main-watch tick tries again
left() { local l=$((BUDGET - SECONDS)); [ "$l" -lt "$1" ] && echo "$l" || echo "$1"; }   # min(cap, seconds left)
# need <cap-seconds> <what>: T=min(cap, budget left), or a cached "not out of time" (timeout 0 would mean no limit at all).
need() { T=$(left "$1"); [ "$T" -gt 0 ] || no "out of time before $2 (budget ${BUDGET}s)"; }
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
# "not <what> ..." (or "proof-not <what> ...").
step() {
  local cap=$1 what=$2 rc; shift 2
  need "$cap" "$what"
  bloom "$T" "$@"; rc=$?
  case "$rc" in 0) ;; 124|137) no "$what timed out after ${T}s";; *) no "$what";; esac
}
[ "$MODE" = verify ] || [[ "$SELF" =~ ^[0-9a-f]{64}$ ]] || tmpno "cannot hash ${BASH_SOURCE[0]}"
if [ "$MODE" = verify ]; then   # step 1, exactly as before queue-52: --prove has no run to classify
  need 600 "regstale"
  r=$(cd "$Q" && timeout -k 10 "$T" python3 -I "$Q/hooks/regstale.py" "$REPO" "$RID" 2>/dev/null | head -1)
  case "$r" in stale-only*) ;; unknown*|"") tmpno "regstale: ${r:-no answer}";; *) put "not ${r#not }"; exit 0;; esac
fi
AGG="README.md docs/package-index.md docs/architecture.md docs/state-of-the-project.md docs/research/bark-map.md"
need 120 "git fetch"
timeout -k 10 "$T" git -C "$SRC" fetch -q origin main 2>/dev/null
git -C "$SRC" cat-file -e "$SHA^{commit}" 2>/dev/null || tmpno "commit $SHA not readable"
# BLOOM's registers mode is main for a detached HEAD on origin/main, as in CI; map, selftest and npm test take it from Git.
git -C "$SRC" merge-base --is-ancestor "$SHA" origin/main 2>/dev/null || tmpno "commit $SHA is not on origin/main yet"
# queue-52: step 1 said stale-only for this run and <sha> is on origin/main now. A precomputed step 2 counts only if it is
# "proof-ok <this sha> script=<this script's hash> changed=<a non-empty subset of AGG>" and nothing else, and its line 2
# "took=<s>" fits in the budget left now (so every step would also have fit in this run's budget).
if [ "$MODE" = verify ] && p=$(head -1 "$P" 2>/dev/null) \
   && [[ "$p" =~ ^proof-ok\ ([0-9a-f]+)\ script=([0-9a-f]{64})\ changed=([^\ ]+)$ ]]; then
  psha=${BASH_REMATCH[1]}; phash=${BASH_REMATCH[2]}; pchanged=${BASH_REMATCH[3]}
  if [ "$psha" = "$SHA" ] && [ "$phash" = "$SELF" ]; then
    IFS=, read -ra pfiles <<< "$pchanged"; pok=1
    for f in "${pfiles[@]}"; do case " $AGG " in *" $f "*) ;; *) pok="";; esac; done
    ptook=$(sed -n '2s/^took=\([0-9]\{1,9\}\)$/\1/p' "$P" 2>/dev/null)
    # + 2: both SECONDS values are whole seconds rounded down, so each may be up to 1 s short.
    if [ -n "$pok" ] && [ "${#pfiles[@]}" -gt 0 ] && [ -n "$ptook" ] && [ $((ptook + 2)) -le $((BUDGET - SECONDS)) ]; then
      at=$(date -u -r "$P" '+%F %T UTC' 2>/dev/null)
      put "stale-only $SHA run $RID: $(echo "$r" | cut -d' ' -f2-); proof precomputed at ${at:-unknown time}: refresh renders ${#pfiles[@]} aggregate(s); index, counts, map, selftest and npm test pass after it"
      exit 0
    fi
  fi
fi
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
[ -f scripts/registers-refresh.mjs ] || no "no scripts/registers-refresh.mjs at $SHA"
[ -f scripts/selftest.mjs ] || no "no scripts/selftest.mjs at $SHA"
need 600 "npm ci"
bloom "$T" npm ci --no-audit --no-fund || tmpno "npm ci failed"
need 300 "registers-refresh --check"
bloom "$T" node scripts/registers-refresh.mjs --check; rc=$?
case "$rc" in
  0) [ "$MODE" = prove ] && { put "proof-current $SHA"; exit 0; }
     no "aggregates are current at $SHA: the red gates are something else";;
  124|137) no "registers-refresh --check timed out after ${T}s";;
esac
step 300 "registers-refresh failed" node scripts/registers-refresh.mjs
changed=$(git status --porcelain | awk '{print $2}')   # before the build, which writes its own outputs
for f in $changed; do case " $AGG " in *" $f "*) ;; *) no "the refresh changed $f";; esac; done
[ -n "$changed" ] || no "the refresh changed nothing"
step 300 "index still fails after the refresh" node scripts/index.mjs --check --mode=main
step 300 "counts still fail after the refresh" node scripts/counts.mjs --check --mode=main
step 300 "map still fails after the refresh" node scripts/map-check.mjs
step 900 "npm run build failed after the refresh" npm run build
step 600 "selftest still fails after the refresh" node scripts/selftest.mjs
step 900 "npm test (unit tests) fails after the refresh" npm test
# Line 2, took=: the seconds this proof used from its start, so the verification can require that it would have fit in the
# budget the verification itself has left (it has already spent some on regstale.py and the fetch).
if [ "$MODE" = prove ]; then
  printf 'proof-ok %s script=%s changed=%s\ntook=%s\n' "$SHA" "$SELF" "$(echo $changed | tr ' ' ',')" "$SECONDS" > "$OUT.tmp" \
    && mv "$OUT.tmp" "$OUT"; cat "$OUT"; exit 0
fi
put "stale-only $SHA run $RID: $(echo "$r" | cut -d' ' -f2-); refresh renders $(echo $changed | wc -w) aggregate(s); index, counts, map, selftest and npm test pass after it"
