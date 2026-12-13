# The runner's /usage reader (queue-21b)

Source: T3, 12 Dec 2026 17:40 CET (follow-up to queue-21; T3 t271 kept `bark-pace.timer` running until this lands). Code:
`read_usage`, `usage_cmd`, `usage_env` and `pace_apply` in `bqlib/scheduler.py`. Probes: `tests/test_usage_pacing.py`.

Read this note together with `queue-21-usage-pacing.md`. It adds to that note's "What the runner does" and replaces its
step 3 ("Retire the interim pacer") under "Install and switch over".

## The /usage source

- The pacing step's call runs on the runner user's own Claude account login (`~/.claude`), the same call that
  `hooks/pace.py` makes: `claude --setting-sources user -p /usage` in `state/pace-cwd`, with its own `TMPDIR`. It does not
  load the agents' `claude.env` token. Before the call, the runner removes the variable names `CLAUDE_CODE_OAUTH_TOKEN`,
  `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` from the call's environment. Their values are never read or logged.
- Why: with a token in the environment, this CLI's `/usage` prints only the session cost summary (`Estimated cost`,
  `Total duration`, `Usage: 0 input ...`). That summary has no weekly percent and no reset time. Every queue-21 step
  therefore logged `pace: /usage unreadable; no change`.
- No other local source has the weekly percent: Claude Code keeps no copy of it on disk.

## A bad reading

A bad reading (no weekly line, no reset time, empty output, a timeout or a failed call) never moves the lanes. It writes no
state. The step logs one line that says what was read and why it gave no reading, for example:

`pace: /usage unreadable: only the session cost summary (exit 0), no 'Current week (all models)' line: 'Estimated cost: $0.0000 ...'; ...; read: claude --setting-sources user -p /usage (account login, no token); Claude lanes 5 kept (no change)`

The quoted output is cut to 160 characters, and any long token-like word in it is shown as `[...]`. `bqueue pace --dry`
still prints only `would do: unreadable`; the reason is in `logs/pace.log`.

## Retire the interim pacer (replaces queue-21 step 3)

Retire `bark-pace.timer` only once the runner reads `/usage`. After the queue-21b deploy, wait for one step in
`logs/pace.log` that starts `pace: week N%` and is not followed by a `/usage unreadable` line. Then run
`sudo systemctl disable --now bark-pace.timer`. `hooks/pace.py` stays in the repository only as a record; it must not run
next to the runner, or both would pace. Its old state `state/pace.json` and the `fable_pace` entry it left in
`settings.json` (`_by: pace`) are ignored. Remove that entry when convenient.
