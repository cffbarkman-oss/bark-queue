#!/usr/bin/env bash
# One-shot: once the 3 original rf items finish, set STOP (no new starts), wait until the old runner has no live child sessions, then restart it with the new code and clear STOP. Never kills a running session.
D=/home/bark/code/bark-queue; cd $D
log(){ echo "$(date "+%F %T %Z") $*" >> logs/restart-watcher.log; }
RP=2314384
log "re-armed (v2: drain before restart)"
while :; do
  busy=0
  for id in rf-ledger-curve rf-programs-wallet rf-venue-quotes; do
    s=$(cat state/$id/status 2>/dev/null || echo queued)
    case "$s" in done|done-blocked|failed|no-changes) ;; *) busy=$((busy+1));; esac
  done
  [ $busy -eq 0 ] && break
  sleep 60
done
touch STOP; log "3 rf items finished; STOP set, draining running sessions"
while pgrep -P $RP >/dev/null; do sleep 60; done
log "drained; restarting runner"
tmux kill-session -t bqueue 2>/dev/null
sleep 3
rm -f STOP
./bqueue start >> logs/restart-watcher.log 2>&1
sleep 90
tail -8 logs/runner.log >> logs/restart-watcher.log
log "restart done"
