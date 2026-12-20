# Codex runner for Astra 6.3 (queue-65)

Source: owner decisions, 19 Dec 2026 17:26 to 17:28 CET.
Astra 6.3 (`gpt-6.3-astra`) on `high` gets its own runner and pool.
It runs on Charlie's ChatGPT 100 Pro login.

Code: `bqlib/models.py`, `agents.py`, `github.py`, `settings.py`, `scheduler.py`, `status.py`, `models.json`.
Probes: `tests/test_codex_runner.py`.

## What it adds

- A third runner, `codex`, beside `claude` and `opencode`.
- Two model keys in `models.json`:
  - `astra`: Astra 6.3 on `high`, reviewed by Opus.
  - `money-astra`: the same model, reviewed by Fable 5.2 on `high`.
- A queue row may also name `codex:<model>` directly.
- Codex items have their own pool, named `codex`.
- Its pause file is `state/pause-codex`.
- Its lane cap is `codex_slots` in `settings.json` (default 2).
- A Claude pause never holds the codex lane, and the reverse.
- STATUS.md shows `Codex <n>` on the slots line.

## The command

Each codex call runs this in the `bqa-<id>` unit, as `bark-agent`:

```
codex exec -m gpt-6.3-astra -c model_reasoning_effort=high --skip-git-repo-check --json \
  -s workspace-write -C <worktree> --ephemeral --ignore-user-config [--add-dir <dir>] -- "<prompt>"
```

- Stdin is always `/dev/null`.
- A small `/bin/sh` wrapper closes it inside the unit.
- Codex would otherwise wait on stdin, or add piped text to the prompt.
- `--add-dir` lets an implement or fix call commit.
- It names the clone's `.git` folder, where worktree commits land.
- A reviewer gets no `--add-dir`.
- A research call gets its report folder.
- `--ignore-user-config` skips `config.toml`; the login still comes from `CODEX_HOME`.
- `--ephemeral` keeps no session files.
- The runner reads the `--json` events.
- The last agent message is the answer.
- `turn.completed` gives the token counts.
- A run without `turn.completed` counts as failed.

## Plan and speed policy

- Charlie's ChatGPT 100 Pro login, at Standard 1x speed.
- No Fast or Ultrafast flag, and no service tier setting.
- No `OPENAI_API_KEY`, so there is no API spend.
- The unit sets `CODEX_HOME=/home/bark-agent/.codex`.
- It unsets `OPENAI_API_KEY` and `CODEX_API_KEY`.
- It also unsets the Claude token names.
- It loads no Claude token file.
- The GitHub token file is loaded as for any agent.
- Codex runs only in the sandbox unit.
- A worktree outside the agent root starts no codex session.
- Cost rows are unpriced: the `cost_usd` column stays empty.
- Token counts are still booked, in pool `codex`.

## Effort cap (owner 19 Dec 17:27 and 17:28)

- Fable and Astra never run above `high`.
- That holds under `pace.critical_xhigh`, a T3 boost and the last-day boost.
- Only Opus rows rise to `xhigh` there.
- A codex row asked for `xhigh`, `max`, `heavy` or `ultra` runs at `high`.
- `models.json` has no `fable-xhigh`, `fable-max` or `astra-heavy`.

## One-time login (Charlie, on the server)

Never copy `/home/bark/.codex/auth.json`, and never paste it anywhere.
Log in fresh into the agent's own folder.

1. As root, create the folder:
   `install -d -m 700 -o bark-agent /home/bark-agent/.codex`
2. As `bark-agent`, log in with the ChatGPT 100 Pro account:
   `CODEX_HOME=/home/bark-agent/.codex codex login`
3. On a server with no browser, add `--device-auth`.
4. Check it as `bark-agent`:
   `CODEX_HOME=/home/bark-agent/.codex codex login status`

The binary is `/home/bark/.npm-global/bin/codex`.
Set no API key in that shell.

## When the login breaks

- A 401, `token_expired`, "Not logged in" or a lost refresh token pauses codex.
- The pause lasts `codex_login_wait_min` minutes (default 60).
- `state/codex-login-needed` holds the time and codex's words.
- The Pool pauses line in STATUS.md says "codex login needed".
- `logs/runner.log` names the item and points here.
- The item shows as rate-limited and keeps its place.
- Fix: run the login steps again.
- The next clean codex run removes the marker.
- To try sooner, T3 deletes `state/pause-codex`.

## Usage limits

- A codex usage limit pauses only the codex pool.
- The pause runs to the reset time that codex reports, plus 2 minutes.
- With no reset time, the pool tries again in 30 minutes.
- A limit or a login error books no cost row.
- A dropped stream counts as busy: the call is tried again.

## The login stays out of other agents' reach

- Claude agents get Read rules for `~/.codex/**` and `/home/bark-agent/.codex/**`.
- They also get Bash rules for commands with `.codex` or `CODEX_HOME`.
- OpenCode agents get the same rules: read, outside folders and shell.
- The runner's own code never opens `auth.json`.
- Rules match words, so a script could get past them alone.
- So every other `bqa` unit also hides the folder itself.
  - Non-codex `bqa` units set `InaccessiblePaths=-/home/bark-agent/.codex`.
  - That is unit-level isolation, in addition to the deny rules.
  - It covers Claude units on any pool and OpenCode units.
  - Wide `bqs` and `bqv` units (`box_least_privilege` off) get it too.
  - Box units never bind `/home/bark-agent`, so they need no such line.
  - The `-` lets a unit start before the folder exists.
- Make the folder (login step 1) before any codex row runs.
  - Until then, a non-codex agent could create it and plant its own `config.toml`.
  - Before step 2, `ls -A /home/bark-agent/.codex` must print nothing.
- The codex agent itself can read its own login folder.
- Codex sandboxing limits writes, not reads.

## Rollout flags (both off)

Both live in `settings.json`.
Each takes `true`, or a list of item id patterns.
Any other value counts as off.

- `astra_money_path`: a Class 5 Money Path row runs as `money-astra`.
  - Class 5 is an `opus` code row in a P4 money area.
  - Only a new row the sandbox takes is routed.
  - Adopted rows, `agent_user.exclude` rows and programs rows (unless `programs_enabled`) stay on Opus as before.
  - A `rev-fable-*` row is never routed.
  - Fable on `high` always reviews it.
  - The Opus stand-in never counts as that Fable review.
  - Its `rev-fable-*` row waits for Fable itself, even with `opus_for_fable_while_out` on.
  - Only a done `rev-fable-*` row on Fable clears `needs-fable-review` (`fable_rereview_done`).
  - A `rev-fable-*` row on any other model never clears the Gate B hold.
  - That holds with `review_same_model` on, also for a row T3 moved to `opus`.
  - Items Claude built keep R7: their `opus` row still clears the hold.
  - This is Gate B: 3 to 5 bounded Class 5 PRs.
  - Class 6 (a `fable` money row) stays on Fable until Gate B passes.
  - The route is written to `state/<id>/model-route`.
  - It stays for the item's life, unless T3 changes the row's model.
- `astra_cross_review`: Astra becomes the first reviewer of Opus rows.
  - Fable rows keep their Fable reviewer.
  - While codex is paused, the Opus default reviews.
  - The same holds for a worktree outside the sandbox.

Gate A (Astra reviews 5 to 10 merged money PRs) is a T3 exercise.
Its catch rate against Fable goes in the decision register.
Turn on `astra_money_path` only after Gate A.
Start with a list of chosen item ids.
