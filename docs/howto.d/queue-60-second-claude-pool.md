# Second Claude pool (queue-60)

Source: owner decision B1 A, 17 Dec 2026.
Charlie adds a second Claude Ultra account on Sat 19 Dec.
That account becomes a second Claude pool.

Code: `bqlib/settings.py` (pool list and checks).
Also `state.py`, `github.py`, `models.py`, `agents.py`, `scheduler.py`, `status.py` and `cli.py`.
Probes: `tests/test_claude_pools.py`.

## What changes

- Each Claude account is one pool.
- The first pool is today's account, with today's token.
- Nothing changes until a second pool is in the settings.
- Each pool has its own pause, pacing and lanes.
- The lanes of all pools together stay within `pace.max_slots`.
- T3 sets `pace.max_slots` to 8 after the deploy.

## Settings

Add `claude_pools` to `settings.json`:

```json
"claude_pools": [
  {"name": "pool1"},
  {"name": "pool2", "config_dir": "/home/bark-agent/.claude-pool2"}
]
```

- The first entry is today's pool and takes no `config_dir`.
- Every other entry needs a `config_dir`.
- That folder sits directly in `/home/bark-agent`.
- Its name is `.claude-` plus letters, digits or `-`.
- Pool names match `[a-z0-9][a-z0-9-]{0,23}`.
- Keys other than `name` and `config_dir` are refused.
- Note keys that start with `_` are allowed.
- A refused list runs the first pool alone.
- STATUS.md and `logs/runner.log` then say why.
- The runner reads the settings every loop.
- So no restart is needed.

## Login step for Charlie (once)

- T3 sends the exact command on a private card.
- It never goes through chat.
- Charlie runs it once on the server, as `bark-agent`.
- First create the folder: `mkdir -m 700 /home/bark-agent/.claude-pool2`.
- Then start Claude on that folder with no token set.
- The shape is `CLAUDE_CONFIG_DIR=/home/bark-agent/.claude-pool2 claude`.
- Unset `CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` for that call.
- A token in the environment wins over the folder's login.
- In that session, run `/login` with the second account.
- Then quit the session.
- T3 then adds the second entry to `claude_pools`.

## Which pool an item runs on

- A new Claude item goes to a usable pool with a free lane.
- It takes the pool with the most allowance left.
- Allowance left is 100 minus the higher use.
- The higher use is the week or the 5-hour figure.
- Both come from that pool's last `/usage` reading.
- On a tie, fewer lanes in use wins.
- Then the settings order decides.
- A Fable row prefers a pool where Fable is in.
- A second pool only takes items in the bark-agent sandbox.
- Items that run as `bark` stay on the first pool.
- The pool is recorded in `state/<id>/pool`.
- That file is only written while several pools run.
- A resumed item keeps its pool: sessions are per account.
- It waits for that pool's lane or reset.
- A session with no pool file started in one-pool mode.
- So it stays on the first pool.
- Haiku and OpenCode items hold no Claude lane.
- They still record a pool for their Claude calls.

## Limits and pauses

- A usage limit pauses only the pool that hit it.
- The first pool keeps `state/pause-until` and `state/pause-fable`.
- Another pool uses `state/pause-until-<name>` and `state/pause-fable-<name>`.
- New items keep starting on pools that are not paused.
- With several pools, no row sleeps on a paused pool.
- Its worker ends; the row goes back to the queue.
- So does a Fable-only row whose pool lost Fable.
- Its lane is free at once for other rows.
- Its session and `state/<id>/pool` stay: it waits for that pool.
- With no session there, it may start on another pool.
- While it waits, no new row on its areas starts.
- `state/<id>/parked` marks such a row until it runs again.
- A limit with no reset time waits in the worker.
- So `max_unknown_limit_retries` still ends such a row.
- `rate_limit_max_retries` now counts within each run of a row.
- Each return to the queue waits for a reset first.
- OpenCode rows and a single pool wait as before.
- A pause file is now written whole: a temp file, then a rename.
- Before, rows hitting one limit at once could misread it.
- An OpenCode pause (`state/pause-opencode`) works as before.
- The Opus stand-in for Fable (`opus_for_fable_while_out`) is per pool.
- It counts only on a pool whose Fable is out.

## Pacing

- The first pool's `/usage` is read as before.
- A second pool's `/usage` runs as `bark-agent` in the sandbox.
- That unit gets only `CLAUDE_CONFIG_DIR`; the token names are unset.
- `state/usage-pace.json` keeps the first pool at its top level.
- Each other pool has its own entry under `pools`.
- Each pool is paced within `pace.min_slots` and `pace.max_slots`.
- The sum of all pools is capped at `pace.max_slots`.
- A second pool takes no item before a good reading.
- That reading also proves its login works.
- So pacing must be on (`pace.enabled`).
- While its reads fail, it takes no new items.
- Its running items finish there.
- A T3 boost seeds and targets the first pool only.

## Credentials

- The runner never reads, copies, prints or logs a credential.
- It never opens anything in a pool's folder.
- It only passes the folder path to the agent unit.
- The same goes for the pool's `/usage` unit.
- That unit loads no token file.
- It also unsets the token names.
- Every sandboxed agent can reach a second pool's folder.
- So agents are denied its login file, `.credentials.json`.
- Each such pool gets a `Read` rule for it.
- A `Bash` rule denies commands that name the file.
- These are text rules, as in queue-08, not a sandbox.
- The rest of the folder stays open to agents.
- With one pool the deny list is unchanged.

## What STATUS.md and the commands show

- `- Claude pools:` names each pool's lanes in use.
- It also shows the pause, week and 5-hour use.
- And it says why a pool gets no items.
- `- Pool pauses:` names the paused Claude pools.
- `bqueue status` adds each pool's pause to its first line.
- `bqueue pace` adds one line for each other pool.
- `bqueue pace --dry` and `--step` cover every pool.
- `bqueue pause HH:MM` pauses every Claude pool.
- `bqueue pause HH:MM --pool pool2` pauses that pool only.
- With one pool, every line reads as before.

## Undo

- Remove the second entry from `claude_pools`, or the whole key.
- No restart is needed.
- Items running on pool 2 finish there.
- After a runner restart, such an item restarts its phase.
- It then runs on the first pool.
- Its worktree keeps the work.
- `state/pause-until-<name>` and its `pools` entry are then ignored.
- T3 can lower `pace.max_slots` again.
