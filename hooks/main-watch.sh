#!/bin/bash
# main-watch (T3 t248, 12 Dec 2026): every push to BLOOM main must be fully green.
# Looks at the latest finished push run on main of each workflow (CI, Bark workflow verification, Bloom static quality).
# Any that is not success (failure, timed out, or cancelled with no newer run) writes ~/code/bark-queue/MAIN-RED: no PR may be merged until it is gone.
# The file goes away by itself when the latest finished push run of every workflow is success. Read-only gh calls, no gh api.
# rev-bq-pr17 M1 (T3 t265): fails closed. If gh's answer cannot be read, is empty, or lacks one of the three workflows, the state is
# UNKNOWN: MAIN-RED is neither written nor removed, and one log line says so.
set -u
REPO=${MAIN_WATCH_REPO:-cffbarkman-oss/BLOOM}
Q=${MAIN_WATCH_Q:-/home/bark/code/bark-queue}
FLAG=$Q/MAIN-RED
LOG=$Q/logs/main-watch.log
mkdir -p "$(dirname "$LOG")"
out=$(gh run list -R $REPO --branch main --event push -L 40 --json databaseId,name,status,conclusion,headSha,createdAt,url 2>/dev/null) || { echo "$(date '+%F %T %Z') gh failed (MAIN-RED unchanged)" >> $LOG; exit 0; }
res=$(printf '%s' "$out" | python3 -c "
import json,sys
try:
    runs=json.load(sys.stdin)
    assert isinstance(runs,list) and runs
    names=('CI','Bark workflow verification','Bloom static quality')
    assert all(any(r.get('name')==n for r in runs) for n in names)
except Exception as e:
    print('UNKNOWN'); print('unreadable or incomplete run list: '+type(e).__name__); sys.exit(0)
seen={}; newer={}; bad=[]; pending=[]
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
" 2>/dev/null)
state=$(echo "$res" | head -1)
# queue-51 (Charlie t253u, 16 Dec 2026; T3 owner decision under delegation): after BLOOM #283 a merge that adds tests leaves the
# five aggregate registers stale until a ci(docs-registers-refresh) PR lands. Main's CI then fails up to five check-all gates, each
# only in its aggregate staleness form: index, counts, map, selftest (the real tree fails only index/map/counts) and unit tests
# (npm's pretest index check stopped them) (queue-51b); "Run npm run check" is the only failed step of each gates job (queue-51c).
# When CI is the only red workflow with exactly one failed run, main-watch reads the cached verdict of hooks/registers-stale.sh for
# that exact sha (started in the background when there is none yet). That script is the authority: it renders the five aggregates
# in a private checkout, then requires index, counts and map-check in main mode, npm run build, selftest.mjs and npm test to pass
# (BLOOM code under env -i with a throwaway HOME), all within REGSTALE_BUDGET_S. Only "stale-only" writes REGISTERS-STALE instead of MAIN-RED;
# no verdict yet, "not", "unknown" or anything else is RED as before (fail closed). Stale for longer than REGSTALE_MAX_S (default
# 6 h) is RED again, so a refresh cannot be forgotten.
STALE=$Q/REGISTERS-STALE
MAXS=${REGSTALE_MAX_S:-21600}
RSD=$Q/registers-stale
SRC=${REGSTALE_CHECKOUT:-/home/bark/code/BLOOM-host-runners}
# queue-52: is a registers-stale.sh run (a verification or a --prove) holding its lock? flock exits 75 only for a held lock, so
# a lock file that cannot be opened is not "busy" (registers-stale.sh then takes or reports the lock itself).
lock_busy() { mkdir -p "$RSD"; flock -n -E 75 "$RSD/.lock" true 2>/dev/null; [ $? = 75 ]; }
v=""
if [ "$state" = RED ]; then
  badlines=$(echo "$res" | sed -n '2,$p' | grep -v '^pending: ' | grep -v '^$')
  if [ -n "$badlines" ] && [ "$(echo "$badlines" | wc -l)" = 1 ] && echo "$badlines" | grep -q '^CI [0-9a-f]* failure https://'; then
    rid=$(echo "$badlines" | grep -oE '/runs/[0-9]+' | head -1 | cut -d/ -f3)
    full=$(gh run view "$rid" -R $REPO --json headSha -q .headSha 2>/dev/null)
    case "$full" in "$(echo "$badlines" | awk '{print $2}')"*)
      if echo "$full" | grep -qE '^[0-9a-f]{40}$'; then
        candidate=1
        v=$(head -1 "$Q/registers-stale/$full.verdict" 2>/dev/null)
        # queue-52: while a verification or a proof holds the lock, start nothing and log nothing (no "started" every tick).
        if [ -z "$v" ] && ! lock_busy; then
          setsid nohup timeout -k 60 1800 "$Q/hooks/registers-stale.sh" "$rid" "$full" >/dev/null 2>&1 < /dev/null &
          started=1
          echo "$(date '+%F %T %Z') registers-stale verification started for $full (run $rid); RED until it says stale-only" >> $LOG
        fi
        case "$v" in stale-only*) state=STALE;; esac
      fi;;
    esac
  fi
fi
if [ "$state" = STALE ]; then
  since=$(sed -n 's/^since=//p' "$STALE" 2>/dev/null | head -1); case "$since" in ''|*[!0-9]*) since=$(date +%s);; esac
  if [ $(( $(date +%s) - since )) -gt "$MAXS" ]; then
    state=RED; timed_out=1; echo "$(date '+%F %T %Z') registers stale for more than $MAXS s without a refresh: RED (queue-51)" >> $LOG
  fi
fi
if [ "$state" = STALE ]; then
  [ -e "$STALE" ] || echo "$(date '+%F %T %Z') main has stale registers only (queue-51): $v" >> $LOG
  { echo "BLOOM main has only stale aggregate registers (queue-51): T3 opens the ci(docs-registers-refresh) PR (~/bin/t3-registers-refresh.sh)."; echo "since=$since"; echo "$v"; echo "$badlines"; } > $STALE.tmp && mv $STALE.tmp $STALE
  if [ -e "$FLAG" ]; then echo "$(date '+%F %T %Z') removed MAIN-RED: the red is stale registers only (queue-51)" >> $LOG; rm -f "$FLAG"; fi
elif [ "$state" = RED ]; then
  # REGISTERS-STALE (and its since=) is kept while the red is still one CI failure whose verdict is not "not": a timed-out
  # staleness, or a new main sha whose verification has not finished. So the 6 h bound never restarts on a new merge.
  case "$v" in not*) rm -f "$STALE";; *) [ -n "${candidate:-}" ] || rm -f "$STALE";; esac
  if [ ! -e "$FLAG" ]; then echo "$(date '+%F %T %Z') MAIN RED: $(echo "$res" | sed -n 2p)" >> $LOG; fi
  { echo "BLOOM main is RED since $(date '+%F %T %Z'). P0 fix-forward: no merges until green (T3 t248)."; echo "$res" | tail -n +2; } > $FLAG.tmp && mv $FLAG.tmp $FLAG
elif [ "$state" = GREEN ]; then
  rm -f "$STALE"
  if [ -e "$FLAG" ]; then echo "$(date '+%F %T %Z') main green again; removed MAIN-RED" >> $LOG; rm -f "$FLAG"; fi
else
  echo "$(date '+%F %T %Z') main state UNKNOWN ($(echo "$res" | sed -n 2p | head -c 120)); MAIN-RED unchanged" >> $LOG
fi
# queue-52 (T3 owner decision under Charlie's delegation, 16 Dec 2026): start the local proof when main moves, not after main's CI
# has failed. When the newest CI push run on main is not finished yet, its sha T is origin/main's tip, T has neither a .proof
# nor a .verdict, no registers-stale.sh run holds the lock (and none was started above in this tick), and T's first-parent diff
# touches docs/registers.d/ (the only way the aggregates go stale), start registers-stale.sh --prove T in the background. It
# only writes registers-stale/T.proof, which the verification reads after hooks/regstale.py has classified the failed run; it
# changes no state here. One log line when it starts.
if [ "$state" != UNKNOWN ] && [ -z "${started:-}" ]; then
  tip=$(printf '%s' "$out" | python3 -c "
import json,re,sys
try:
    ci=[r for r in json.load(sys.stdin) if r.get('name')=='CI']   # newest first
    r=ci[0]
    if r.get('status')!='completed' and re.fullmatch('[0-9a-f]{40}', str(r.get('headSha',''))) and str(r.get('databaseId','')).isdigit():
        print(r['headSha'], r['databaseId'], re.sub('[^a-z_]','',str(r.get('status'))))
except Exception: pass
" 2>/dev/null)
  read -r T TR TS <<< "$tip"
  if [ -n "${T:-}" ] && [ ! -e "$RSD/$T.proof" ] && [ ! -e "$RSD/$T.verdict" ] && ! lock_busy; then
    [ "$(git -C "$SRC" rev-parse -q --verify refs/remotes/origin/main 2>/dev/null)" = "$T" ] || timeout -k 10 120 git -C "$SRC" fetch -q origin main 2>/dev/null
    if [ "$(git -C "$SRC" rev-parse -q --verify refs/remotes/origin/main 2>/dev/null)" = "$T" ] \
       && [ -n "$(git -C "$SRC" diff --name-only "$T^1" "$T" -- docs/registers.d/ 2>/dev/null | head -1)" ]; then
      setsid nohup timeout -k 60 1800 "$Q/hooks/registers-stale.sh" --prove "$T" >/dev/null 2>&1 < /dev/null &
      echo "$(date '+%F %T %Z') registers-stale proof started for $T (CI run $TR $TS; its merge touched docs/registers.d/) (queue-52)" >> $LOG
    fi
  fi
fi
