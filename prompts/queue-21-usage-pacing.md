# queue-21-usage-pacing: pace Claude lanes and effort to the weekly reset inside the runner

Repo: bark-queue · kind: code · model: Opus 5.5 (second reviewer: Fable via settings.second_review queue-*)
Commit subject: `queue(queue-21-usage-pacing): <summary>`. Draft PR only; Charlie merges. Runner changes go through a draft PR and a fresh review (pick Q1, 8 Dec).

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md`: **9 Dec late Q5 A** and the lanes direction, 9 Dec evening "Allowance", 8 Dec 10:30 (effort high by default), 8 Dec 11:51 / 9 Dec 12:30 (Fable fallback to Opus). Never read `~/.config/bark/*.env` or token files.

## Why

Q5 A: from each weekly reset, lanes (3 to 10) and effort move so weekly Claude usage follows a line to about 100% at the next reset. Effort is high by default; xhigh for CRITICAL money, wallet and on-chain items always, and for everything in the last day if allowance is left. Fable stays on money and on-chain work. T3 runs an interim pacer: `hooks/pace.py` (systemd `bark-pace.timer`, every 30 min, log `logs/pace.log`, state `state/pace.json`). It edits `settings.json` from outside the runner.

## Task

1. Move the pacing into `bqueue.py` (a function called from the main loop every 30 min, same proportional rule as `hooks/pace.py`: lanes x needed rate / burn rate since the last change, at most 3 lanes per step, no increase when the 5-hour window is at 90% or more). Store lanes in `state/`, not in `settings.json`, so the tracked file stays clean. `settings.json` keeps the bounds (`pace: {min_slots, max_slots}`) and an off switch.
2. Per-item effort: CRITICAL items get xhigh always. Define CRITICAL as items whose areas match the P4 money paths (`p4_money_areas`) or whose model is `fable`; gates, docs and runner items stay high. The wrapper `~/.local/bin/claude` (copy in `hooks/claude-wrapper.sh`) clamps xhigh to high unless `/srv/bark-queue/effort-boost-until` holds a future time: change the mechanism so the runner can grant xhigh per agent run (for example an env var the wrapper honours only when the runner sets it), without letting an agent raise its own effort. Explain the trust boundary in HOWTO.md.
3. Last day: the same "boost" rule as `hooks/pace.py` (xhigh for all when lanes are at the top and the burn is still below the needed rate).
4. Retire `hooks/pace.py` and `bark-pace.timer` in HOWTO.md (T3 disables the timer after merge).

## Done when

- Probe tests in `tests/test_bqueue.py` cover: cut when burning fast, raise when behind, no change inside the band, the 5-hour guard, the 3-lane step limit, a new week clearing samples, CRITICAL effort routing, and that an agent cannot request xhigh. `python3 -I tests/test_bqueue.py` prints "all probes pass".
- HOWTO.md describes the pacing and how T3 overrides it.
