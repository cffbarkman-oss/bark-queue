#!/usr/bin/env bash
# Installed as ~/.local/bin/claude (this file is the repository copy). Owner decision 8 Dec 2026 10:30 (Charlie): Claude work
# uses Fable 5.2 or Opus 5.5 at HIGH effort. Owner 9 Dec late Q5 A: xhigh for CRITICAL money, wallet and on-chain items and for
# everything in the last day while allowance is left. max is never used.
#
# queue-21: xhigh is granted per agent run by the queue runner, never by the caller. --effort xhigh|max passes as xhigh only
# when the call names a Claude session (--session-id or --resume <uuid>) and $GRANT_DIR/<that uuid> is a grant the runner wrote:
#   - a regular file (not a symlink): `xhigh <epoch> <item> <sha256>`, the epoch in the future;
#   - owned by $GRANT_OWNER, in a folder owned by $GRANT_OWNER that is no symlink, and neither is group- or world-writable;
#   - and the first line on stdin is the nonce whose sha256 the file holds. The runner writes that line once and closes stdin;
#     this script reads it (one byte at a time, nothing more) before Claude starts, so Claude and its tools never see it. A
#     session id seen in `ps` or `systemctl show` is useless without it.
# stdin is read only when such a grant file exists. The runner creates the folder 0711 (nobody else can list it) and removes the
# grant when the call ends. Everything else, including any environment variable, runs xhigh/max as high. The folder and the
# owner are fixed here on purpose: no variable, flag or file the caller controls can point the check elsewhere.
# The old global switch /srv/bark-queue/effort-boost-until (every process got xhigh during a boost) is no longer read.
GRANT_DIR=/srv/bark-queue/effort-grants
GRANT_OWNER=bark
REAL_CLAUDE=/home/bark/.npm-global/bin/claude

sid=""; prev=""
for a in "$@"; do
  case "$prev" in --session-id|--resume|-r) sid="$a";; esac
  case "$a" in --session-id=*|--resume=*) sid="${a#*=}";; esac
  prev="$a"
done

granted=0
if [[ "$sid" =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$ ]] && [ -d "$GRANT_DIR" ] && [ ! -L "$GRANT_DIR" ]; then
  g="$GRANT_DIR/$sid"
  if [ -f "$g" ] && [ ! -L "$g" ]; then
    read -r downer dmode < <(stat -c '%U %a' -- "$GRANT_DIR" 2>/dev/null)
    read -r fowner fmode < <(stat -c '%U %a' -- "$g" 2>/dev/null)
    if [ "$downer" = "$GRANT_OWNER" ] && [ "$fowner" = "$GRANT_OWNER" ] && [[ "$dmode" =~ ^[0-7]+$ ]] && [[ "$fmode" =~ ^[0-7]+$ ]] \
       && (( (8#$dmode & 8#022) == 0 )) && (( (8#$fmode & 8#022) == 0 )); then
      read -r geff guntil _gid ghash _ < <(head -c 300 -- "$g")
      if [ "$geff" = xhigh ] && [[ "$guntil" =~ ^[0-9]{1,12}$ ]] && [ "$guntil" -gt "$(date +%s)" ] && [[ "$ghash" =~ ^[0-9a-f]{64}$ ]] \
         && [ ! -t 0 ] && IFS= read -r -t 10 -n 100 nonce && [[ "$nonce" =~ ^[0-9a-f]{32}$ ]] \
         && [ "$(printf %s "$nonce" | sha256sum | cut -d' ' -f1)" = "$ghash" ]; then granted=1; fi
      unset nonce
    fi
  fi
fi

hi=high; [ "$granted" = 1 ] && hi=xhigh
args=(); prev=""
for a in "$@"; do
  if [ "$prev" = "--effort" ]; then case "$a" in xhigh|max) a=$hi;; esac; fi
  case "$a" in --effort=xhigh|--effort=max) a=--effort=$hi;; esac
  args+=("$a"); prev="$a"
done
exec "$REAL_CLAUDE" "${args[@]}"
