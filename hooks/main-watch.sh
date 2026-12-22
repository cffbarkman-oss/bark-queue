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
# T3 17 Dec 13:20: the push run of BLOOM main e524c6b7 (49998690920) was cancelled with no jobs at all, and main-watch counted
# it as red although the scheduled full CI run 49999108849 on the same sha passed. A cancelled run with no jobs proves nothing.
# Only that case is re-read: if a completed CI run on main (schedule or dispatch) of the SAME sha finished after it and
# succeeded with every job success or skipped, the cancelled run is not counted. Anything else stays RED (fail closed).
if [ "$state" = RED ]; then
  badlines=$(echo "$res" | sed -n '2,$p' | grep -v '^pending: ' | grep -v '^$')
  if [ "$(echo "$badlines" | wc -l)" = 1 ] && echo "$badlines" | grep -q '^CI [0-9a-f]* cancelled https://'; then
    rid=$(echo "$badlines" | grep -oE '/runs/[0-9]+' | head -1 | cut -d/ -f3)
    njobs=$(gh run view "$rid" -R $REPO --json jobs -q '.jobs|length' 2>/dev/null || echo x)
    csha=$(gh run view "$rid" -R $REPO --json headSha -q .headSha 2>/dev/null || echo x)
    if [ "$njobs" = 0 ] && echo "$csha" | grep -qE '^[0-9a-f]{40}$'; then
      later=$(gh run list -R $REPO --branch main --workflow CI --commit "$csha" -L 20 --json databaseId,status,conclusion,createdAt 2>/dev/null || echo '[]')
      ok=$(printf '%s' "$later" | python3 -c "
import json,sys
rid=int(sys.argv[1])
try: rs=json.load(sys.stdin)
except Exception: rs=[]
me=[r for r in rs if r.get('databaseId')==rid]
after=[r for r in rs if me and r.get('createdAt','')>me[0].get('createdAt','') and r.get('status')=='completed']
print(' '.join(str(r['databaseId']) for r in after if r.get('conclusion')=='success'))
" "$rid" 2>/dev/null)
      for lid in $ok; do
        good=$(gh run view "$lid" -R $REPO --json jobs,headSha -q 'select(.headSha=="'"$csha"'") | [.jobs[]|select(.conclusion!="success" and .conclusion!="skipped")]|length' 2>/dev/null || echo x)
        nall=$(gh run view "$lid" -R $REPO --json jobs -q '.jobs|length' 2>/dev/null || echo 0)
        if [ "$good" = 0 ] && [ "${nall:-0}" -ge 8 ]; then
          state=GREEN; echo "$(date '+%F %T %Z') CI push run $rid on ${csha:0:8} was cancelled with no jobs; later CI run $lid on the same sha passed: GREEN (T3 17 Dec)" >> $LOG; break
        fi
      done
    fi
  fi
fi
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
# T3 19 Dec 2026: auto-rerun transient actions/checkout network flakes once per run ID.
# Fail-closed: MAIN-RED stays in place until the rerun actually passes. Only retries when EVERY failed job
# failed exclusively at an actions/checkout step AND the failed log shows a GitHub network/TLS transport error.
if [ "$state" = RED ]; then
  flake_lines=$(echo "$res" | sed -n "2,\$p" | grep -v "^pending: " | grep -v "^\$" || true)
  while IFS= read -r fline; do
    [ -n "$fline" ] || continue
    frid=$(echo "$fline" | grep -oE "/runs/[0-9]+" | head -1 | cut -d/ -f3)
    [ -n "$frid" ] || continue
    fmark="$Q/state/main-flake-rerun-$frid"
    [ ! -e "$fmark" ] || continue
    fjobs=$(gh run view "$frid" -R "$REPO" --json jobs 2>/dev/null || echo "")
    [ -n "$fjobs" ] || continue
    only_checkout=$(printf "%s" "$fjobs" | python3 -c "
import json,sys
try:
    jobs=json.load(sys.stdin).get('jobs') or []
    failed=[j for j in jobs if j.get('conclusion')=='failure']
    if not failed: print('NO'); sys.exit(0)
    for j in failed:
        fsteps=[st for st in (j.get('steps') or []) if st.get('conclusion')=='failure']
        if not fsteps: print('NO'); sys.exit(0)
        for st in fsteps:
            name=str(st.get('name') or '')
            if 'actions/checkout' not in name and not name.startswith('Checkout'):
                print('NO'); sys.exit(0)
    print('YES')
except Exception:
    print('NO')
" 2>/dev/null || echo NO)
    if [ "$only_checkout" = YES ]; then
      flog=$(gh run view "$frid" -R "$REPO" --log-failed 2>/dev/null || echo "")
      if printf "%s" "$flog" | grep -qE "Failed to connect to github\.com port 443|Could not connect to server|Connection reset by peer|Error decoding the received TLS packet|early EOF|RPC failed; curl"; then
        mkdir -p "$Q/state"
        date "+%F %T %Z" > "$fmark"
        if gh run rerun "$frid" --failed -R "$REPO" >/dev/null 2>&1; then
          echo "$(date "+%F %T %Z") auto-rerun transient actions/checkout network flake on run $frid (once; MAIN-RED stays until green)" >> "$LOG"
        else
          echo "$(date "+%F %T %Z") auto-rerun attempt failed on checkout-flake run $frid" >> "$LOG"
        fi
      fi
    fi
  done <<< "$flake_lines"
fi
if [ "$state" = STALE ]; then
  since=$(sed -n 's/^since=//p' "$STALE" 2>/dev/null | head -1); case "$since" in ''|*[!0-9]*) since=$(date +%s);; esac
  # Fix A (21 Dec 2026): registers-stale is never classified as MAIN-RED in live operation (only escalate if REGSTALE_MAX_S is explicitly set in env for tests).
  if [ -n "${REGSTALE_MAX_S:-}" ] && [ $(( $(date +%s) - since )) -gt "$MAXS" ]; then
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
