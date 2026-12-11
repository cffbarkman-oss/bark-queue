#!/usr/bin/env bash
# Live must equal main (T3 t234, 11 Dec 2026). Compares the code and config files of a main checkout with the live queue home and prints
# every difference; exit 1 if any. Three checks:
#   1. every tracked file of main is in live with the same bytes (symlinks: the same target);
#   2. live has no code or config file that main does not track (e.g. a hand-made guard folder on the agents' PATH);
#   3. the root-owned installed gh guard (/usr/local/libexec/bark-guard/gh) equals guard/gh.v2 (only T3 can reinstall it).
# Data files that only the live queue writes are not compared: queue.tsv, queue-held.tsv, settings.json, STATUS.md, prompts/, state/,
# reports/, reviews/, logs/, costs/, proposals/, planner/, queue-archive-*/, prompts-bak-*/, state-bak-*/, __pycache__/, *.bak*, *.tmp
# (check 2 skips them; check 1 compares what main tracks).
# Usage: hooks/live-drift.sh [live-home]   (run it from a checkout of main; live-home defaults to /home/bark/code/bark-queue)
set -u
LIVE=${1:-/home/bark/code/bark-queue}; REPO=$(cd "$(dirname "$0")/.." && pwd); bad=0
GH_INSTALLED=/usr/local/libexec/bark-guard/gh
cd "$REPO" || exit 2
while IFS= read -r f; do
  case "$f" in queue.tsv|queue-held.tsv|settings.json|STATUS.md|prompts/*|state/*|reports/*|reviews/*|logs/*|.gitignore) continue;; esac
  if [ -L "$f" ]; then
    [ -L "$LIVE/$f" ] && [ "$(readlink "$f")" = "$(readlink "$LIVE/$f")" ] || { echo "DIFF (symlink) $f"; bad=1; }
  elif [ ! -e "$LIVE/$f" ]; then echo "MISSING in live: $f"; bad=1
  elif ! cmp -s "$f" "$LIVE/$f"; then echo "DIFF $f"; bad=1; fi
done < <(git ls-files)
tracked=$(mktemp); trap 'rm -f "$tracked"' EXIT
git ls-files | sort > "$tracked"
while IFS= read -r f; do
  case "$f" in queue.tsv|queue-held.tsv|settings.json|STATUS.md|*.bak*|*.tmp) continue;; esac
  echo "NOT IN MAIN (live only): $f"; bad=1
done < <(cd "$LIVE" && find . \( -name .git -o -name __pycache__ -o -path ./prompts -o -path ./state -o -path ./reports -o -path ./reviews \
           -o -path ./logs -o -path ./costs -o -path ./proposals -o -path ./planner -o -path './queue-archive-*' -o -path './prompts-bak-*' \
           -o -path './state-bak-*' \) -prune -o \( -type f -o -type l \) -print | sed 's#^\./##' | sort | comm -23 - "$tracked")
if [ ! -f "$GH_INSTALLED" ]; then echo "MISSING installed gh guard: $GH_INSTALLED (T3 installs it from guard/gh.v2)"; bad=1
elif ! cmp -s "$GH_INSTALLED" guard/gh.v2; then echo "DIFF installed gh guard: $GH_INSTALLED differs from guard/gh.v2 (T3 reinstalls it)"; bad=1; fi
[ "$bad" = 0 ] && echo "live equals main (code and config files)"
exit $bad
