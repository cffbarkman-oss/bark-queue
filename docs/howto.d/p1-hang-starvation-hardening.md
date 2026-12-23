# P1 hang and starvation hardening (23 Dec 2026)

This note is newer than the HOWTO.md lines it names.

- `reload_settings()` re-reads `settings.json`, `models.json` and `repos.json` every loop (default 30 s). A bad or missing models/repos file keeps the last known-good copy and logs the error. Route edits apply with no restart.
- Agent calls poll every `agent_poll_seconds` (default 15). Claude runs use `--output-format stream-json --verbose` so stdout grows while the agent works. A run is stopped with rc 124 only when there is no stdout, stderr, worktree write, Claude transcript write under the config dir's `projects/`, or CPU progress (`CPUUsageNSec` / process CPU time) for `agent_inactivity_min` (default 20). Transcript checks stay on the first pool's config dir; a second pool's `config_dir` is never opened by the runner, and those runs still count stream-json and `CPUUsageNSec`. `agent_timeout_min` remains the wall-clock ceiling. `later_gates` uses `later_gates_inactivity_min` (default 20, else `agent_inactivity_min`).
- `wait_pause()` yields immediately while `state/drain-restart` exists, so a worker waiting on a paused reviewer cannot block a drain. The item is requeued, not failed.
- Auto-refill caps are 120 rows a local day and 12 a pass (`auto_refill.max_per_day`, `auto_refill.per_pass`). SUPPLY-LOW default hysteresis is 5 minutes. Refill also starts when Claude `runnable < 1.5 * cap`. T3 sha256 approval and the money/legal/workflow refusals are unchanged.
- `brake_open_prs` counts only `ready-to-merge`. `needs-owner-decision` is shown on STATUS.md and raises a P2 `owner-decision-digest` alert at `owner_decision_digest_threshold` (default 10). `brake_total_prs` is unchanged.
