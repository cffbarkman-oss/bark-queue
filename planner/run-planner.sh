#!/usr/bin/env bash
# One Opus xhigh planning session (Claude Ultra plan). Starts after the 5-hour limit reset; retries if still limited.
cd /home/bark/code/bark-queue/proposals/2026-12-07 || exit 1
target=$(date -d "today 21:13" +%s); now=$(date +%s); [ $now -lt $target ] && sleep $((target-now))
set -a; . "$HOME/.config/bark/claude.env"; set +a
for try in 1 2 3 4; do
  echo "$(date) planner try $try" >> ../../logs/planner.log
  ~/.local/bin/claude -p "$(cat ../../planner/PLAN-PROMPT.md)" --model opus --effort xhigh --permission-mode acceptEdits \
    --allowedTools Read Grep Glob Bash Write --disallowedTools "Bash(gh pr merge:*)" "Bash(gh pr create:*)" "Bash(gh pr comment:*)" "Bash(git push:*)" "Bash(git reset --hard:*)" WebFetch WebSearch \
    --add-dir /home/bark/code/bark-queue --add-dir /home/bark/bark-context --add-dir /home/bark/code/bark-recon --add-dir /home/bark/code/BLOOM --add-dir /home/bark/code/claude-review --add-dir /home/bark/code/review-fixes \
    --output-format json > planner.json 2> planner.err
  if grep -q "usage_limit_reached" planner.json; then echo "$(date) limited; retry in 20 min" >> ../../logs/planner.log; sleep 1200; else break; fi
done
echo "$(date) planner finished: $(grep -o "PLANNER DONE[^\"\\\\]*" planner.json | tail -1)" >> ../../logs/planner.log
