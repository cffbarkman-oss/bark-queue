#!/bin/bash
# t3-merge-loop.sh <pr>...: batch/train merge daemon (P1 Master Scaling, 22 Dec 2026; evolved from Charlie t253u).
# Groups up to T3_BATCH_MAX (default 8, target 5-8) file-disjoint ready-to-merge BLOOM PRs per train pass and merges
# each through the FULL unchanged t3-merge-pattern.py (green CI on exact head, 3 required checks, clean review on
# exact head, CLEAN, clean merge-tree, check-protected on main + trial merge, MAIN-RED absent, --match-head-commit).
# Never --auto, never rebase, never force-push. DeepSeek experiment PRs excluded.
cd ~/code/bark-queue
LOG=${T3_LOG:-/tmp/t3-merge-loop.log}; PROG=reports/2026-12-16/t3-overnight-progress.md
END=$(( $(date +%s) + 28800 ))
BATCH_MAX=${T3_BATCH_MAX:-8}
LIST="$*"

# --- register train (T3): after a pass that merged something, open the next registers refresh PR (capped at <=2/day, Fix A) ---
train() {
  for rp in $(gh pr list --repo cffbarkman-oss/BLOOM --state open --json number,headRefName --jq '.[]|select(.headRefName|startswith("t3/registers-refresh-"))|[.number,.headRefName]|@tsv' | tr '\t' ':'); do
    n=${rp%%:*}; base=${rp##*registers-refresh-}
    git -C ~/code/BLOOM-host-runners fetch -q origin
    if ! git -C ~/code/BLOOM-host-runners diff --quiet $base origin/main -- docs/registers.d; then
      gh pr close $n --repo cffbarkman-oss/BLOOM --comment "Superseded: fragments changed on main after this was rendered at $base; the train opens a fresh refresh. T3." >> $LOG 2>&1
      echo "$(date +%T) closed stale refresh #$n" >> $LOG; MERGED_THIS_PASS=1
    fi
  done
  # Fix A (21 Dec 2026): cap automated t3/registers-refresh PRs to at most 2/day
  if [ -z "$LIST" ] || { [ "$(date +%H%M)" -ge 125 ] && [ "$(date +%H%M)" -le 330 ]; }; then
    RDAY=$(date +%F); RSTATE="state/registers-refresh-daily-$RDAY.count"; RLAST="state/registers-refresh-last-epoch"
    RCNT=$(cat "$RSTATE" 2>/dev/null || echo 0); case "$RCNT" in ""|*[!0-9]*) RCNT=0;; esac
    LSEC=$(cat "$RLAST" 2>/dev/null || echo 0); case "$LSEC" in ""|*[!0-9]*) LSEC=0;; esac
    NOW=$(date +%s); OPEN_RP=$(gh pr list --repo cffbarkman-oss/BLOOM --state open --json headRefName --jq '[.[]|select(.headRefName|startswith("t3/registers-refresh-"))]|length' 2>/dev/null || echo 1)
    if [ "$OPEN_RP" = 0 ] && [ "$RCNT" -lt 2 ] && [ $(( NOW - LSEC )) -ge 36000 ]; then
      if ~/bin/t3-registers-refresh.sh >> $LOG 2>&1; then
        echo $(( RCNT + 1 )) > "$RSTATE"; echo "$NOW" > "$RLAST"
      fi
    fi
  fi
  RP=$(gh pr list --repo cffbarkman-oss/BLOOM --state open --json number,headRefName --jq '.[]|select(.headRefName|startswith("t3/registers-refresh-"))|.number' | head -1)
  [ -z "$RP" ] && return
  H=$(gh pr view $RP --repo cffbarkman-oss/BLOOM --json headRefOid -q .headRefOid); REP=reports/2026-12-16/t3rev-$RP-$(echo $H|cut -c1-8).md
  echo https://github.com/cffbarkman-oss/BLOOM/pull/$RP > state/docs-registers-refresh/pr
  if [ ! -f "$REP" ]; then setsid nohup ~/bin/t3-review.sh $RP $H docs-registers-refresh >> $LOG 2>&1 < /dev/null 9>&- & return; fi
  grep -qE '^REVIEW .* blocking=0 ' "$REP" || return
  # cw-merge-loop-backoff: no prep here; the next pass preps MAINFIX_PR right before its pattern run (it ran twice per pass)
  MAINFIX_PR=$RP; case " $LIST " in *" $RP "*) ;; *) LIST="$RP $LIST";; esac
}

while [ $(date +%s) -lt $END ]; do
  [ -f STOP ] && { echo "$(date +%T) STOP present; exiting merge loop" >> $LOG; exit 0; }
  # Pick up every BLOOM PR labelled ready-to-merge (DeepSeek experiments excluded)
  for n in $(gh pr list --repo cffbarkman-oss/BLOOM --state open --label ready-to-merge --json number,headRefName --jq '.[]|select(.headRefName|startswith("exp/deepseek")|not)|.number'); do
    case " $LIST " in *" $n "*) ;; *) LIST="$LIST $n";; esac
  done
  # Also pick up open PRs whose exact head has a clean T3 review report
  for pn in $(gh pr list --repo cffbarkman-oss/BLOOM --state open --json number,headRefOid,headRefName --jq '.[]|select(.headRefName|startswith("exp/deepseek")|not)|select(.headRefName|startswith("t3/registers-refresh-")|not)|"\(.number):\(.headRefOid[0:8])"'); do
    n=${pn%%:*}; h=${pn##*:}; f=$(ls reports/*/t3rev-$n-$h.md 2>/dev/null | head -1)
    [ -n "$f" ] && tail -1 "$f" | grep -qE '^REVIEW .* blocking=0 .*owner-decision=0' && case " $LIST " in *" $n "*) ;; *) LIST="$LIST $n";; esac
  done
  ~/bin/t3-auto-review.sh >> $LOG 2>&1
  NEXT=""; MERGED_THIS_PASS=0
  RPO=$(gh pr list --repo cffbarkman-oss/BLOOM --state open --json number,headRefName,createdAt --jq '.[]|select(.headRefName|startswith("t3/registers-refresh-"))|select((now - (.createdAt|fromdateiso8601)) < 2700)|.number' | head -1)

  # P1 Batch/Train selection: select up to BATCH_MAX (5-8) file-disjoint PRs for this train pass
  BATCH=""; DEFERRED=""; SEEN_FILES_FILE=$(mktemp /tmp/t3-batch-files.XXXXXX)
  BATCH_COUNT=0
  for pr in $LIST; do
    if [ -n "$RPO" ] && [ "$pr" != "$RPO" ]; then
      fl=$(gh pr view $pr --repo cffbarkman-oss/BLOOM --json files -q '.files[].path' 2>/dev/null); frc=$?
      if [ $frc -ne 0 ] || [ -z "$fl" ] || [ "$(echo "$fl" | wc -l)" -ge 100 ] || echo "$fl" | grep -q '^docs/registers.d/'; then
        DEFERRED="$DEFERRED $pr"; continue
      fi
    fi
    if [ "$BATCH_COUNT" -ge "$BATCH_MAX" ] && [ "$pr" != "$MAINFIX_PR" ]; then
      DEFERRED="$DEFERRED $pr"; continue
    fi
    pr_files=$(gh pr view $pr --repo cffbarkman-oss/BLOOM --json files -q '.files[].path' 2>/dev/null); pfrc=$?
    if [ $pfrc -ne 0 ] || [ -z "$pr_files" ]; then
      if [ "$BATCH_COUNT" -eq 0 ]; then
        BATCH="$BATCH $pr"; BATCH_COUNT=$((BATCH_COUNT + 1))
      else
        DEFERRED="$DEFERRED $pr"
      fi
      continue
    fi
    if [ -s "$SEEN_FILES_FILE" ] && printf '%s\n' "$pr_files" | grep -Fxf "$SEEN_FILES_FILE" >/dev/null 2>&1; then
      DEFERRED="$DEFERRED $pr"; continue
    fi
    printf '%s\n' "$pr_files" >> "$SEEN_FILES_FILE"
    BATCH="$BATCH $pr"; BATCH_COUNT=$((BATCH_COUNT + 1))
  done
  rm -f "$SEEN_FILES_FILE"

  [ -n "$BATCH" ] && echo "$(date +%T) batch-train: selected $BATCH_COUNT disjoint PR(s) (max $BATCH_MAX):$BATCH" >> $LOG

  for pr in $BATCH; do
    st=$(gh pr view $pr --repo cffbarkman-oss/BLOOM --json state -q .state 2>/dev/null)
    [ "$st" = "MERGED" ] && { echo "$(date +%T) #$pr already merged" >> $LOG; continue; }
    [ "$st" = "CLOSED" ] && { echo "$(date +%T) #$pr closed, dropped" >> $LOG; continue; }
    [ "$st" = "OPEN" ] || { NEXT="$NEXT $pr"; continue; }
    extra=""; [ "$pr" = "$MAINFIX_PR" ] && { extra="--main-fix"; ~/bin/t3-prep.sh $pr >> $LOG 2>&1; sleep 5; }
    out=$(~/bin/t3-merge-pattern.py $pr --merge $extra 2>&1); rc=$?
    # cw-merge-loop-backoff: nothing the last answer rests on changed, so its follow-up (prep, merge-main) has been done already
    if [ $rc -eq 2 ] && echo "$out" | grep -q "^#$pr head [0-9a-f]* backoff:"; then
      echo "$(date +%T) #$pr unchanged, backing off: $(echo "$out" | grep -m1 'NOT MERGING' | cut -c1-120)" >> $LOG; NEXT="$NEXT $pr"; continue
    fi
    if [ $rc -ne 0 ] && echo "$out" | grep -q "mergeStateStatus UNKNOWN"; then
      sleep 15; out=$(~/bin/t3-merge-pattern.py $pr --merge $extra 2>&1); rc=$?
    fi
    if [ $rc -eq 0 ] && gh pr view $pr --repo cffbarkman-oss/BLOOM --json state -q .state | grep -q MERGED; then
      m=$(gh pr view $pr --repo cffbarkman-oss/BLOOM --json mergeCommit,mergedAt -q '.mergeCommit.oid[0:8]+" "+.mergedAt')
      echo "$(date +%T) #$pr MERGED $m" >> $LOG; echo "- MERGED #$pr at $(date '+%H:%M:%S %Z') sha $m (merge-loop batch-train)" >> $PROG
      MERGED_THIS_PASS=$((MERGED_THIS_PASS + 1))
      sleep 5
    else
      why=$(echo "$out" | grep -m1 'NOT MERGING' | cut -c1-240); [ -z "$why" ] && why="rc=$rc $(echo "$out" | grep -v '^$' | tail -n 1 | cut -c1-220)"
      echo "$(date +%T) #$pr not yet: $why" >> $LOG; NEXT="$NEXT $pr"
      if echo "$why" | grep -q "merge-tree conflict"; then
        H8=$(gh pr view $pr --repo cffbarkman-oss/BLOOM --json headRefOid -q '.headRefOid[0:8]'); IT=$(grep -lE "(^|/)$pr\s*$" state/*/pr 2>/dev/null | head -1 | cut -d/ -f2)
        if [ -n "$IT" ] && [ ! -f /tmp/t3mm-tried-$pr-$H8 ]; then touch /tmp/t3mm-tried-$pr-$H8; ~/bin/t3-mm-batch.sh $pr:$IT >> $LOG 2>&1; fi
      fi
      if { [ ! -f MAIN-RED ] || [ "$pr" = "$MAINFIX_PR" ]; } && ! echo "$why" | grep -qE "failed (full|heavy/light)" && echo "$why" | grep -qE "draft|no ready-to-merge|no full-ci label"; then
        pout=$(~/bin/t3-prep.sh $pr 2>&1); echo "$pout" >> $LOG
        echo "$pout" | grep -qE "label edit failed|bind failed|head unknown" && rm -f ~/.cache/bark/t3-merge/pr-$pr.json   # a GitHub hiccup: try again next pass
      fi
    fi
  done

  LIST=$(echo $NEXT $DEFERRED); train
  echo "$(date +%T) batch-train pass done: merged $MERGED_THIS_PASS/$BATCH_COUNT; remaining: $LIST" >> $LOG

  # bark-queue PRs labelled ready-to-merge (serial, full bark-queue pattern)
  for bn in $(gh pr list --repo cffbarkman-oss/bark-queue --state open --label ready-to-merge --json number --jq '.[].number'); do
    bout=$(~/bin/bq-merge-pattern.py $bn --merge 2>&1); brc=$?
    if [ $brc -eq 0 ] && gh pr view $bn --repo cffbarkman-oss/bark-queue --json state -q .state | grep -q MERGED; then
      echo "$(date +%T) bark-queue #$bn MERGED $(gh pr view $bn --repo cffbarkman-oss/bark-queue --json mergeCommit,mergedAt -q '.mergeCommit.oid[0:8]+" "+.mergedAt')" >> $LOG; sleep 20
    else
      echo "$(date +%T) bark-queue #$bn not yet: $(echo "$bout" | grep -m1 'NOT MERGING' | cut -c1-240)" >> $LOG
    fi
  done
  ~/bin/bq-held-release.sh >> $LOG 2>&1
  if [ "$MERGED_THIS_PASS" -gt 0 ] && [ -n "$LIST" ]; then sleep 30; else sleep 90; fi
done
echo "$(date +%T) loop exit (time limit); remaining: $LIST" >> $LOG
