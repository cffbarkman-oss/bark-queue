#!/bin/bash
# t3-prep.sh <pr>...: bind a clean review of the exact head, mark ready, label ready-to-merge (+ full-ci ONLY for money/protected/gate PRs).
# Review accepted (either): T3's fresh-session report reports/2026-12-16/t3rev-<pr>-<head8>.md with blocking=0, or (T3 16 Dec 11:30,
# Charlie 11:21 autonomy) the runner's own queue review: item status done, state reviewed-sha == head, and the last REVIEW line of the
# newest reviews/<item>.round* file says blocking=0 and owner-decision=0 (the same test t3-merge-pattern.py applies). Never under
# MAIN-RED unless --main-fix is the caller's business. Labels only; t3-merge-pattern.py still checks CI, CLEAN, merge-tree,
# check-protected and MAIN-RED before any merge.
cd ~/code/bark-queue
for pr in "$@"; do
  H=$(gh pr view $pr --repo cffbarkman-oss/BLOOM --json headRefOid -q .headRefOid)
  [ -n "$H" ] || { echo "#$pr skip: head unknown"; continue; }
  IT=$(grep -lE "/pull/$pr[[:space:]]*$" state/*/pr 2>/dev/null | head -1 | cut -d/ -f2)
  REP=reports/2026-12-16/t3rev-$pr-$(echo $H | cut -c1-8).md
  [ -n "$IT" ] || { echo "#$pr skip: no queue item"; continue; }
  if [ -f "$REP" ] && ! grep -qE '^REVIEW .* blocking=0 .*owner-decision=0' "$REP"; then echo "#$pr skip: T3 review report for $(echo $H|cut -c1-8) exists but is not a clean REVIEW line (blocking=0 owner-decision=0); not prepping (T3 15:07)"; continue; fi
  if [ -f "$REP" ]; then
    for IT2 in $(grep -lE "/pull/$pr[[:space:]]*$" state/*/pr 2>/dev/null | cut -d/ -f2); do ~/bin/t3-bind-review.sh "$IT2" "$H" "$REP" >/dev/null || echo "#$pr bind failed for $IT2"; done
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
  st=$(gh pr view $pr --repo cffbarkman-oss/BLOOM --json isDraft,labels -q '"(.isDraft) ([.labels[].name]|index("ready-to-merge")!=null) ([.labels[].name]|index("full-ci")!=null)"' 2>/dev/null | tail -1)
  if [ "$NEED_FULL" = "1" ]; then
    [ "$st" = "false true true" ] && { echo "#$pr already prepped $(echo $H|cut -c1-8) (full-ci)"; continue; }
    gh pr ready $pr --repo cffbarkman-oss/BLOOM >/dev/null 2>&1
    gh pr edit $pr --repo cffbarkman-oss/BLOOM --remove-label in-progress --remove-label needs-attention --add-label ready-to-merge --add-label full-ci >/dev/null 2>&1 && echo "#$pr prepped $IT $(echo $H|cut -c1-8) ($SRC, full-ci)" || echo "#$pr label edit failed"
  else
    [ "$st" = "false true false" ] && { echo "#$pr already prepped $(echo $H|cut -c1-8) (two-tier)"; continue; }
    gh pr ready $pr --repo cffbarkman-oss/BLOOM >/dev/null 2>&1
    gh pr edit $pr --repo cffbarkman-oss/BLOOM --remove-label in-progress --remove-label needs-attention --remove-label full-ci --add-label ready-to-merge >/dev/null 2>&1 && echo "#$pr prepped $IT $(echo $H|cut -c1-8) ($SRC, two-tier)" || echo "#$pr label edit failed"
  fi
done
