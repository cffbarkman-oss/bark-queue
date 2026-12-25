#!/bin/bash
# t3-prep.sh <pr>...: bind a clean review of the exact head, mark ready, label ready-to-merge (+ full-ci ONLY for money/protected/gate PRs).
# Review accepted (either): T3's fresh-session report reports/2026-12-16/t3rev-<pr>-<head8>.md with blocking=0, or (T3 16 Dec 11:30,
# Charlie 11:21 autonomy) the runner's own queue review: item status done, state reviewed-sha == head, and the last REVIEW line of the
# newest reviews/<item>.round* file says blocking=0 and owner-decision=0 (the same test t3-merge-pattern.py applies). Never under
# MAIN-RED unless --main-fix is the caller's business. Labels only; t3-merge-pattern.py still checks CI, CLEAN, merge-tree,
# check-protected and MAIN-RED before any merge.
# cw-merge-loop-backoff (25 Dec 2026): a PR whose newest completed CI run on this head failed is left alone; the "already prepped" test works
# again (its jq query had lost the \( of string interpolation on 21 Dec, so every pass edited the labels); a review that is already bound to
# this head is not bound again on every pass (each binding leaves two backup files in state/<item>/).
cd ~/code/bark-queue
ci_failed() {   # <head>: prints the id of the newest completed CI run when its "CI result" failed. Anything unclear prints nothing.
  local r; r=$(gh run list --repo cffbarkman-oss/BLOOM --commit "$1" --workflow CI --limit 200 --json databaseId,status,conclusion \
    -q '[.[]|select(.status=="completed" and .conclusion!="skipped" and .conclusion!="cancelled")][0]|select(.conclusion=="failure" or .conclusion=="timed_out")|.databaseId' 2>/dev/null | tail -1)
  case "$r" in ""|*[!0-9]*) return;; esac
  [ "$(gh run view "$r" --repo cffbarkman-oss/BLOOM --json jobs -q '[.jobs[]|select(.name=="CI result")][0].conclusion' 2>/dev/null | tail -1)" = failure ] && echo "$r"
}
bind_review() {   # <pr> <head> <report> [again]: bind the T3 review for every item of the PR; without "again" only where it is not bound yet
  local i; for i in $(grep -lE "/pull/$1[[:space:]]*$" state/*/pr 2>/dev/null | cut -d/ -f2); do
    [ -z "${4:-}" ] && [ "$(cat state/$i/reviewed-sha 2>/dev/null)" = "$2" ] && [ "$(cat state/$i/ready-sha 2>/dev/null)" = "$2" ] && continue
    ~/bin/t3-bind-review.sh "$i" "$2" "$3" >/dev/null || echo "#$1 bind failed for $i"
  done
}
for pr in "$@"; do
  H=$(gh pr view $pr --repo cffbarkman-oss/BLOOM --json headRefOid -q .headRefOid)
  [ -n "$H" ] || { echo "#$pr skip: head unknown"; continue; }
  IT=$(grep -lE "/pull/$pr[[:space:]]*$" state/*/pr 2>/dev/null | head -1 | cut -d/ -f2)
  REP=reports/2026-12-16/t3rev-$pr-$(echo $H | cut -c1-8).md
  [ -n "$IT" ] || { echo "#$pr skip: no queue item"; continue; }
  if [ -f "$REP" ] && ! grep -qE '^REVIEW .* blocking=0 .*owner-decision=0' "$REP"; then echo "#$pr skip: T3 review report for $(echo $H|cut -c1-8) exists but is not a clean REVIEW line (blocking=0 owner-decision=0); not prepping (T3 15:07)"; continue; fi
  if [ -f "$REP" ]; then
    bind_review $pr "$H" "$REP"
    SRC="t3rev"
  else
    ok=1
    for IT2 in $(grep -lE "/pull/$pr[[:space:]]*$" state/*/pr 2>/dev/null | cut -d/ -f2); do
      [ "$(cat state/$IT2/status 2>/dev/null)" = "done" ] || { ok=0; break; }
      [ "$(cat state/$IT2/reviewed-sha 2>/dev/null)" = "$H" ] || { ok=0; break; }
      F=$(ls -t reviews/$IT2.round*.md reviews/$IT2.r*.md 2>/dev/null | head -1)
      L=$( [ -n "$F" ] && grep '^REVIEW ' "$F" | tail -1 )
      echo "$L" | grep -qE 'blocking=0\b' && echo "$L" | grep -qE 'owner-decision=0\b' || { ok=0; break; }
    done
    [ $ok = 1 ] || { echo "#$pr skip item=$IT: no clean review of $(echo $H|cut -c1-8) (no t3rev report, runner review not clean/bound)"; continue; }
    SRC="runner-review"
  fi
  CIF=$(ci_failed "$H")
  [ -n "$CIF" ] && { echo "#$pr skip: CI run $CIF on $(echo $H|cut -c1-8) failed; not prepping until a newer run on this head or a new head"; continue; }
  # Two-tier CI (21 Dec 2026): only add full-ci when bark-queue's full_ci_item() says this PR is money/protected/gate (fails closed).
  NEED_FULL=$(python3 - "$IT" "$H" <<'PY' 2>/dev/null || echo 1
import sys
from bqlib.models import full_ci_item
it_id, head = sys.argv[1], sys.argv[2]
row = {"id": it_id, "repo": "BLOOM", "areas": ""}
with open("queue.tsv") as f:
    for line in f.read().splitlines():
        if not line.strip() or line.startswith("#"): continue
        parts = line.split(chr(9))
        if parts and parts[0] == it_id and len(parts) >= 6:
            row["repo"] = parts[1]; row["areas"] = parts[5]; break
print(1 if full_ci_item(it_id, row, head) else 0)
PY
)
  # T3 12:24: no label flapping. If a CI run on this head is still queued or running and full-ci matches NEED_FULL, wait.
  has_fci=$(gh pr view $pr --repo cffbarkman-oss/BLOOM --json labels -q '[.labels[].name]|index("full-ci")!=null' 2>/dev/null | tail -1)
  if [ "$NEED_FULL" = "1" ] && [ "$has_fci" = "true" ] &&      gh run list --repo cffbarkman-oss/BLOOM --commit $H --workflow CI --json status -q '.[].status' | grep -qE "queued|in_progress|waiting|pending"; then
    echo "#$pr skip: full CI on $(echo $H|cut -c1-8) still running; the runner promotes at 8/8"; continue
  fi
  # T3 18 Dec: already prepped: do nothing. Each label edit starts a skipped label-only CI run.
  st=$(gh pr view $pr --repo cffbarkman-oss/BLOOM --json isDraft,labels -q '"\(.isDraft) \([.labels[].name]|index("ready-to-merge")!=null) \([.labels[].name]|index("full-ci")!=null)"' 2>/dev/null | tail -1)
  if [ "$NEED_FULL" = "1" ]; then
    [ "$st" = "false true true" ] && { echo "#$pr already prepped $(echo $H|cut -c1-8) (full-ci)"; continue; }
    [ "$SRC" = t3rev ] && bind_review $pr "$H" "$REP" again
    gh pr ready $pr --repo cffbarkman-oss/BLOOM >/dev/null 2>&1
    gh pr edit $pr --repo cffbarkman-oss/BLOOM --remove-label in-progress --remove-label needs-attention --add-label ready-to-merge --add-label full-ci >/dev/null 2>&1 && echo "#$pr prepped $IT $(echo $H|cut -c1-8) ($SRC, full-ci)" || echo "#$pr label edit failed"
  else
    [ "$st" = "false true false" ] && { echo "#$pr already prepped $(echo $H|cut -c1-8) (two-tier)"; continue; }
    [ "$SRC" = t3rev ] && bind_review $pr "$H" "$REP" again
    gh pr ready $pr --repo cffbarkman-oss/BLOOM >/dev/null 2>&1
    gh pr edit $pr --repo cffbarkman-oss/BLOOM --remove-label in-progress --remove-label needs-attention --remove-label full-ci --add-label ready-to-merge >/dev/null 2>&1 && echo "#$pr prepped $IT $(echo $H|cut -c1-8) ($SRC, two-tier)" || echo "#$pr label edit failed"
  fi
done
