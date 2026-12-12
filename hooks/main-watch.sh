#!/bin/bash
# main-watch (T3 t248, 12 Dec 2026): every push to BLOOM main must be fully green.
# Looks at the latest finished push run on main of each workflow (CI, Bark workflow verification, Bloom static quality).
# Any that is not success (failure, timed out, or cancelled with no newer run) writes ~/code/bark-queue/MAIN-RED: no PR may be merged until it is gone.
# The file goes away by itself when the latest finished push run of every workflow is success. Read-only gh calls, no gh api.
set -u
REPO=cffbarkman-oss/BLOOM
Q=/home/bark/code/bark-queue
FLAG=$Q/MAIN-RED
LOG=$Q/logs/main-watch.log
out=$(gh run list -R $REPO --branch main --event push -L 40 --json databaseId,name,status,conclusion,headSha,createdAt,url 2>&1) || { echo "$(date '+%F %T %Z') gh failed: $(echo "$out" | head -c 160)" >> $LOG; exit 0; }
res=$(printf '%s' "$out" | python3 -c "
import json,sys
runs=json.load(sys.stdin); seen={}; newer={}; bad=[]; pending=[]
for r in runs:  # newest first
    n=r['name']
    if n in seen: continue
    had_newer=newer.get(n,False); newer[n]=True
    if r['status']!='completed':
        pending.append(n+' '+r['headSha'][:8]+' '+r['status']); continue
    if r['conclusion']=='cancelled' and had_newer: continue   # replaced by a newer main run (the concurrency group keeps one waiting run)
    seen[n]=1
    if r['conclusion']!='success': bad.append('%s %s %s %s'%(n,r['headSha'][:8],r['conclusion'],r['url']))
print('RED' if bad else 'GREEN'); print('\n'.join(bad)); print('pending: '+'; '.join(pending))
")
state=$(echo "$res" | head -1)
if [ "$state" = RED ]; then
  if [ ! -e "$FLAG" ]; then echo "$(date '+%F %T %Z') MAIN RED: $(echo "$res" | sed -n 2p)" >> $LOG; fi
  { echo "BLOOM main is RED since $(date '+%F %T %Z'). P0 fix-forward: no merges until green (T3 t248)."; echo "$res" | tail -n +2; } > $FLAG.tmp && mv $FLAG.tmp $FLAG
else
  if [ -e "$FLAG" ]; then echo "$(date '+%F %T %Z') main green again; removed MAIN-RED" >> $LOG; rm -f "$FLAG"; fi
fi
