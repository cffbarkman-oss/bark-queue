#!/usr/bin/env bash
# Prepare a bark-recon worktree: real node_modules and dist dirs (hard-linked copies), never symlinks.
wt=$1; SRC=/home/bark/code/wt/round3
if [ ! -d "$wt/node_modules" ] || [ -L "$wt/node_modules" ]; then
  rm -f "$wt/node_modules"
  if [ -d "$SRC/node_modules" ]; then cp -al "$SRC/node_modules" "$wt/node_modules" || ( cd "$wt" && npm ci --no-audit --no-fund )
  else ( cd "$wt" && npm ci --no-audit --no-fund ); fi
fi
if [ -d "$SRC" ]; then
  while IFS= read -r src; do
    rel=${src#$SRC/}; dest=$wt/$rel
    if [ ! -e "$dest" ]; then mkdir -p "$(dirname "$dest")"; cp -al "$src" "$dest" 2>/dev/null || true
    elif [ -L "$dest" ]; then t=$(readlink -f "$dest"); rm -f "$dest"; cp -al "$t" "$dest" 2>/dev/null || true; fi
  done < <(find "$SRC" -type d -name dist -not -path '*/node_modules/*')
fi
mkdir -p "$wt/dist"; [ -L "$wt/dist" ] && { rm -f "$wt/dist"; mkdir -p "$wt/dist"; }
exit 0
