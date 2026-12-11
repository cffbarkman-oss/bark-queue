#!/usr/bin/env bash
# Live must equal main (T3 t234, 11 Dec 2026). Compares the code and config files of a main checkout with the live queue home and prints
# every difference; exit 1 if any. Data files that only the live queue writes are not compared: queue.tsv, queue-held.tsv, settings.json,
# prompts/, state/, reports/, reviews/, logs/, STATUS.md, *.bak*.
# Usage: hooks/live-drift.sh [live-home]   (run it from a checkout of main; live-home defaults to /home/bark/code/bark-queue)
set -u
LIVE=${1:-/home/bark/code/bark-queue}; REPO=$(cd "$(dirname "$0")/.." && pwd); bad=0
cd "$REPO" || exit 2
while IFS= read -r f; do
  case "$f" in queue.tsv|queue-held.tsv|settings.json|STATUS.md|prompts/*|state/*|reports/*|reviews/*|logs/*|.gitignore) continue;; esac
  if [ -L "$f" ]; then
    [ -L "$LIVE/$f" ] && [ "$(readlink "$f")" = "$(readlink "$LIVE/$f")" ] || { echo "DIFF (symlink) $f"; bad=1; }
  elif [ ! -e "$LIVE/$f" ]; then echo "MISSING in live: $f"; bad=1
  elif ! cmp -s "$f" "$LIVE/$f"; then echo "DIFF $f"; bad=1; fi
done < <(git ls-files)
[ "$bad" = 0 ] && echo "live equals main (code and config files)"
exit $bad
