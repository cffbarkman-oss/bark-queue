#!/usr/bin/env bash
# Owner decision 8 Dec 2026 10:30 (Charlie), supersedes 00:13: Claude work uses Fable 5.2 OR Opus 5.5 (chosen per item), both at HIGH effort.
# Owner 9 Dec 2026 ~15:40 ("no Claude allowance may go unused before the reset"): while the queue runner's allowance boost is
# active it writes an end time (epoch) to /srv/bark-queue/effort-boost-until, and xhigh passes through until then.
# max is never used: max -> xhigh during a boost, else high. Outside a boost any xhigh/max -> high.
boost=0; f=/srv/bark-queue/effort-boost-until
if [ -r "$f" ]; then u=$(head -c 20 "$f" | tr -dc 0-9); [ -n "$u" ] && [ "$u" -gt "$(date +%s)" ] && boost=1; fi
hi=high; [ "$boost" = 1 ] && hi=xhigh
args=(); prev=""
for a in "$@"; do
  if [ "$prev" = "--effort" ]; then case "$a" in xhigh|max) a=$hi;; esac; fi
  case "$a" in --effort=xhigh|--effort=max) a=--effort=$hi;; esac
  args+=("$a"); prev="$a"
done
exec /home/bark/.npm-global/bin/claude "${args[@]}"
