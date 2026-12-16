#!/bin/bash
# registers-stale.sh <run-id> <sha> (queue-51, Charlie t253u, 16 Dec 2026): is the red CI run <run-id> on BLOOM main at <sha>
# only stale aggregate registers (BLOOM #283: PRs commit fragments, a ci(docs-registers-refresh) PR renders the aggregates)?
# Prints one line: "stale-only ...", "not ..." (both cached per sha in registers-stale/<sha>.verdict), "pending ..." (another
# verification is running) or "unknown ..." (a transient gh/git/npm failure, not cached). main-watch starts it in the background
# and reads only the cached verdict of the sha it is judging.
# 1. hooks/regstale.py: only gates (22)/(24) failed, and check-all named only the index and counts gates.
# 2. A detached checkout of <sha>: scripts/registers-refresh.mjs --check reports stale; after rendering, index and counts pass
#    in main mode, and the rendering changed nothing but the five aggregate registers.
# Read-only on GitHub (gh run view only); never pushes. Fails closed: anything unexpected is "not".
set -u
RID=$1; SHA=$2
Q=${MAIN_WATCH_Q:-/home/bark/code/bark-queue}
REPO=${MAIN_WATCH_REPO:-cffbarkman-oss/BLOOM}
SRC=${REGSTALE_CHECKOUT:-/home/bark/code/BLOOM-host-runners}
D=$Q/registers-stale; mkdir -p "$D"
case "$SHA" in *[!0-9a-f]*|"") echo "not bad sha"; exit 0;; esac
case "$RID" in *[!0-9]*|"") echo "not bad run id"; exit 0;; esac
V=$D/$SHA.verdict
[ -s "$V" ] && { cat "$V"; exit 0; }
exec 8>"$D/.lock"
flock -n 8 || { echo "pending verification running"; exit 0; }
[ -s "$V" ] && { cat "$V"; exit 0; }
put() { echo "$*" > "$V.tmp" && mv "$V.tmp" "$V"; cat "$V"; }
tmpno() { echo "unknown $*"; exit 0; }   # a transient failure (gh, git, npm): not cached, the next main-watch tick tries again
r=$(cd "$Q" && timeout 600 python3 -I "$Q/hooks/regstale.py" "$REPO" "$RID" 2>/dev/null | head -1)
case "$r" in stale-only*) ;; unknown*|"") tmpno "regstale: ${r:-no answer}";; *) put "not ${r#not }"; exit 0;; esac
AGG="README.md docs/package-index.md docs/architecture.md docs/state-of-the-project.md docs/research/bark-map.md"
git -C "$SRC" fetch -q origin main 2>/dev/null
git -C "$SRC" cat-file -e "$SHA^{commit}" 2>/dev/null || tmpno "commit $SHA not readable"
W=$(mktemp -d "$D/wt.XXXXXX")   # private, unpredictable checkout under the queue home (never a guessable /tmp path)
git -C "$SRC" worktree add -q --detach "$W" "$SHA" 2>/dev/null || { rmdir "$W" 2>/dev/null; tmpno "worktree failed"; }
cleanup() { git -C "$SRC" worktree remove --force "$W" 2>/dev/null; }
trap cleanup EXIT
cd "$W"
[ -f scripts/registers-refresh.mjs ] || { put "not no scripts/registers-refresh.mjs at $SHA"; exit 0; }
timeout 900 npm ci --no-audit --no-fund >/dev/null 2>&1 || tmpno "npm ci failed"
node scripts/registers-refresh.mjs --check >/dev/null 2>&1 && { put "not aggregates are current at $SHA: the red gates are something else"; exit 0; }
node scripts/registers-refresh.mjs >/dev/null 2>&1 || { put "not registers-refresh failed"; exit 0; }
node scripts/index.mjs --check --mode=main >/dev/null 2>&1 || { put "not index still fails after the refresh"; exit 0; }
node scripts/counts.mjs --check --mode=main >/dev/null 2>&1 || { put "not counts still fail after the refresh"; exit 0; }
changed=$(git status --porcelain | awk '{print $2}')
for f in $changed; do case " $AGG " in *" $f "*) ;; *) put "not the refresh changed $f"; exit 0;; esac; done
[ -n "$changed" ] || { put "not the refresh changed nothing"; exit 0; }
put "stale-only $SHA run $RID: $(echo "$r" | cut -d' ' -f2-); refresh renders $(echo $changed | wc -w) aggregate(s)"
