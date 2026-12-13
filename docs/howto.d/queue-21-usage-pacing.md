# Claude usage pacing and per-run effort (queue-21)

Sources: owner decisions 9 Dec 2026 late Q5 A and the lanes direction, 9 Dec evening "Allowance", 8 Dec 10:30 (effort high by
default), 8 Dec 11:51 and 9 Dec 12:30 (Fable falls back to Opus high), 9 Dec night M11 (Fable pacing), and T3 t220/t222 (lane
floor). Code: the "usage pacing" and "per-run effort" sections of `bqueue.py`, and `hooks/claude-wrapper.sh`. Probes:
`tests/test_usage_pacing.py`.

This note replaces the HOWTO.md sections "Claude usage pacing (owner Q5 A, 9 Dec 2026 late)" and the
`/srv/bark-queue/effort-boost-until` sentences under "Allowance boost". T3 can fold it into HOWTO.md later.

## What the runner does

From each weekly reset, the runner moves the number of Claude lanes so that weekly usage follows a straight line to about
100% at the next reset.

- **Every 30 minutes** (`pace.minutes`), the main loop starts one pacing step in the background. A step reads
  `claude --setting-sources user -p /usage` in the runner's own 0700 folder `state/pace-cwd`, which has its own `TMPDIR`.
  If that folder holds project settings (`.claude/`, `CLAUDE.md`, `.mcp.json`), the step refuses to run (bq6-001, as
  before). A dry run (`BQ_DRY=1`) and the `bqueue` subcommands never pace.
- **The /usage source (queue-21b).** The call runs on the runner user's own Claude account login (`~/.claude`), the same
  call that `hooks/pace.py` makes. It does not load the agents' `claude.env` token. Before the call, the runner removes the
  variable names `CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` from the call's environment.
  Their values are never read or logged.
  - Why: with a token in the environment, this CLI's `/usage` prints only the session cost summary (`Estimated cost`,
    `Total duration`, `Usage: 0 input ...`). That summary has no weekly percent and no reset time. Every queue-21 step
    therefore logged `pace: /usage unreadable; no change`.
  - No other local source has the weekly percent: Claude Code keeps no copy of it on disk.
- **A bad reading** (no weekly line, no reset time, empty output, a timeout or a failed call) never moves the lanes. It
  writes no state. The step logs one line that says what was read and why it gave no reading, for example:
  `pace: /usage unreadable: only the session cost summary (exit 0), no 'Current week (all models)' line: 'Estimated cost: $0.0000 ...'; ...; read: claude --setting-sources user -p /usage (account login, no token); Claude lanes 5 kept (no change)`.
  The quoted output is cut to 160 characters, and any long token-like word in it is shown as `[...]`. `bqueue pace --dry`
  still prints only `would do: unreadable`; the reason is in `logs/pace.log`.
- **Needed rate:** the weekly percent still left, divided by the hours to the reset. While T3's `settings.boost` is active,
  the boost end is the target instead of the reset (owner 10 Dec t179u).
- **Burn rate:** measured only since the last lane change, and over at least 60 minutes. `/usage` shows whole percents, so
  the burn is only known to within ±1/hours. A step acts only when the burn is outside the band 0.85x to 1.15x the needed
  rate, even after that error.
- **New lane count:** lanes × needed rate ÷ burn rate, with these limits:
  - at most 3 lanes up or down per step;
  - always between `pace.min_slots` and `pace.max_slots`;
  - no increase while the 5-hour window is at 90% or more. A cut still happens.
- **A T3 boost with `claude_slots`** sets the lane count when the boost starts, or when its `claude_slots` or `until`
  changes, as with hooks/pace.py. The count stays inside `pace.min_slots`/`pace.max_slots`, so for a boost above
  `max_slots`, raise `max_slots` too. The pacer then paces from that count: the burn is measured from that moment, so the
  first change can come 60 minutes later. When the boost ends, the lanes stay where they are and the next steps pace them
  towards the weekly line again (hooks/pace.py went back to the pre-boost `claude_slots` instead).
- **A new week** (a new reset time, or a weekly figure more than 5 points below the last sample) clears the samples. It
  also ends the old week's last-day boost.
- **State:** the lane count, samples, last change, last-day boost and Fable mode are kept in `state/usage-pace.json`. The
  runner never writes `settings.json`, so the tracked file stays clean. Each step writes one line to `runner.log` and to
  `logs/pace.log`, in the same form as before.
- `STATUS.md` shows, for example, `slots: Claude 6 (paced 3-10)`, and adds `last-day xhigh boost` while that boost is on.
- `bqueue pace` prints the bounds, the current lanes, the boost and the Fable mode. `bqueue pace --dry` reads `/usage` and
  prints the step it would take, without writing anything. `bqueue pace --step` takes that step now.

## Effort per agent run

Effort is **high** by default. The runner decides the effort for each Claude agent call (implement, review, fix or
research):

| Run | Effort |
| --- | --- |
| CRITICAL: the item's declared areas match the P4 money paths (`p4_money_areas`: money, wallet, on-chain program, authority). Docs and `.md` paths do not count. | xhigh on Fable and on the Opus stand-in |
| CRITICAL: the queue row's model is `fable` | xhigh while it really runs on Fable |
| A Fable row running on Opus because Fable is at its limit (8 Dec 11:51, 9 Dec 12:30), or because M11 paced it (non-money work only) | high, as those decisions say |
| Gates, docs and runner items (bqueue.py, settings, hooks) and everything else | high |
| Any Claude run (except Haiku) during the pacer's last-day boost, or while T3's `settings.boost.effort` is `xhigh` or `max` | xhigh |
| Haiku and OpenCode | unchanged |

`max` is never used. The cost ledger and the review headers record the effort that really ran.

**Last-day boost** (the hooks/pace.py rule): it turns on when all of these hold:
- the reset is 24 hours away or less;
- lanes are at `max_slots`;
- the burn is still below the needed rate;
- less than 95% of the week is used.

While it is on, every Claude run gets xhigh until 5 minutes before the reset. It turns off again if the burn rises above
1.3 times the needed rate. Unlike the old pace-owned boost, it does not change the CPU load gate or `agent_cpus`.

## Trust boundary: how xhigh is granted

`~/.local/bin/claude` (repository copy: `hooks/claude-wrapper.sh`) runs `--effort xhigh` and `--effort max` as `high`,
unless the runner granted xhigh to that exact agent call. A grant has two halves:

1. **A grant file.** It lives in `/srv/bark-queue/effort-grants/<session id>` and holds `xhigh <expiry> <item> <sha256 of
   a nonce>`.
   - The runner (user `bark`) writes it just before the call and deletes it when the call ends. If the runner dies, the
     grant expires by itself after the agent timeout plus 10 minutes, and the next pacing step sweeps it.
   - The folder is 0711, so other users can open a file by its exact name but cannot list the folder.
   - The wrapper accepts the file only if all of these hold:
     - it is a regular file, not a symlink;
     - both the file and the folder are owned by `bark`;
     - neither is group- or world-writable;
     - the call names that session with `--session-id` or `--resume`.
2. **The nonce.** This is a fresh random value for each call. The runner writes it once as the first line of the agent's
   stdin and then closes stdin. The wrapper reads exactly that line before it execs Claude, so Claude, its tools and any
   process the agent starts never see it. The nonce appears in no argv, no environment variable and no file.

Why an agent cannot raise its own effort:

- A sandboxed agent runs as `bark-agent` and sees `/srv/bark-queue` read-only, so it cannot write a grant.
- The wrapper reads no environment variable, flag or file path from the caller for this check. The folder, the owner and
  the real `claude` path are fixed lines in the script.
- A session id seen in `ps` or `systemctl show` (other agents run as the same `bark-agent` user) is useless without the
  nonce. One agent therefore cannot borrow another run's grant either.
- The old global switch `/srv/bark-queue/effort-boost-until` gave xhigh to any process while a boost ran. The new wrapper
  no longer reads it, and the runner deletes a leftover copy.

Limits, stated plainly:

- **Agents that run as `bark` itself** (adopted worktrees, and programs areas while the sandbox has no Rust toolchain) can
  write to `/srv/bark-queue`. They could forge a grant just as they could already edit `settings.json`. For those runs the
  boundary is only the Claude deny rules, as before.
- **The wrapper guards only the runner's own call path.** The sandbox mounts `/home/bark/.npm-global` read-only and loads
  the agent's Claude token, so any agent can start the real binary `/home/bark/.npm-global/bin/claude --effort max -p ...`
  from its Bash tool. That skips the wrapper and runs a new Claude session at any effort, as it could before queue-21. What
  the grant does guarantee is narrower: the runner's own agent call runs at the effort the runner chose, and nothing an
  agent does raises that call's effort. Closing the direct path is outside this item.
- **The nonce window.** Inside a granted call, a process started by that agent could in theory read the nonce from the
  stdin pipe before the wrapper does, during the first milliseconds. That still gives it only the xhigh this call was
  already granted.

## Install and switch over (T3, after the merge)

1. Install the new wrapper together with the runner restart:
   `install -m 755 hooks/claude-wrapper.sh ~/.local/bin/claude`.
   - Without the new wrapper, CRITICAL runs are clamped to high but recorded as xhigh.
   - With the new wrapper and the old runner, everything runs at high.
2. Make sure `settings.json` has `pace` (the tracked file has
   `{"enabled": true, "min_slots": 3, "max_slots": 10, "minutes": 30, "critical_xhigh": true}`). The live file also keeps
   `pace_min_slots` (5 since t231). The runner honours it as a floor, so the floor stays where T3 set it until the key is
   removed.
3. **Retire the interim pacer** only once the runner reads `/usage` (queue-21b; T3 t271 kept the timer running until then).
   After the queue-21b deploy, wait for one step in `logs/pace.log` that starts `pace: week N%` and is not followed by a
   `/usage unreadable` line. Then run `sudo systemctl disable --now bark-pace.timer`. `hooks/pace.py` stays in the repository
   only as a record; it must not run next to the runner, or both would pace. Its old state `state/pace.json` and the
   `fable_pace` entry it left in `settings.json` (`_by: pace`) are ignored. Remove that entry when convenient.
4. The first step starts within one loop of the restart. It has no samples yet, so it keeps the current lanes. The first
   change can come about 60 minutes later.

## How T3 overrides it

| Want | Do |
| --- | --- |
| Hold the lanes at N | `pace.min_slots = pace.max_slots = N` (the next loop applies it) |
| Raise or lower the floor or ceiling | `pace.min_slots` / `pace.max_slots`; `pace_min_slots` still raises the floor (owner t222: never below 4 without T3) |
| Stop pacing | `pace.enabled = false`. The lanes are `claude_slots` again (and `boost.claude_slots` straight from settings while a boost runs). |
| Fable mode by hand | `settings.fable_pace = {"mode": "priority"}` or `{"mode": "all"}`, without `_by: pace`. This wins over the pacer; delete it to hand the mode back. |
| xhigh for everything for a while | `settings.boost = {"until": ..., "effort": "xhigh"}` as before. The runner grants every non-Haiku run; the end time still ends it by itself. |
| More lanes for a while (allowance boost) | `settings.boost = {"until": ..., "claude_slots": N}`. While pacing is on, N sets the paced count when the boost starts (inside `min_slots`/`max_slots`), and the pacer paces from there; it can cut again if the burn is too fast for the boost end. To hold N for the whole boost, also set `pace.min_slots = N`. The other boost keys (`haiku_slots`, load gate, `agent_cpus`) apply as before. |
| No xhigh for CRITICAL items | `pace.critical_xhigh = false` (boosts still grant xhigh) |
| End the last-day boost early | delete `boost_until` from `state/usage-pace.json`, or set `pace.enabled = false` |
| See or try a step | `bqueue pace`, `bqueue pace --dry`, `bqueue pace --step` |
