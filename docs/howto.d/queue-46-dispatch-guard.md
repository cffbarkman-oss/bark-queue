# Hand dispatch of full CI only through `bqueue dispatch-full` (queue-46)

Source: T3, DECISIONS "CI cuts round 2" (13 Dec 2026, Charlie t228u). Code: `dispatch_full_decision`, `cmd_dispatch_full` and
`dispatch_full_item` in `bqlib/cli.py`. Probes: `tests/test_dispatch_guard.py`.

Why: in the 24 h to 13 Dec 21:00, BLOOM had 7 manual `workflow_dispatch` full CI runs (t285) on heads that already had a passing
full run. Each took about 63 runner-minutes, about 440 in total, and they queued ahead of real PR runs. queue-44b made cancelling
such a run safe. This command stops them from starting.

**Policy paragraph (for `docs/ci-policy.md`, which queue-45 owns; T3 folds it in later):** T3 dispatches full CI by hand only
through `bqueue dispatch-full <repo> <pr>`, never with a bare `gh workflow run`. The command refuses a head that already has a
passing full run, or a CI run that is queued or in progress. While MAIN-RED exists it also refuses every PR that is not a main
fix. The runner's own dispatch (queue-30e, `ci_dispatch_full_once`) is unchanged.

## Use

```
bqueue dispatch-full BLOOM 180 --reason "flaky system (24) on the full run"   # dispatch, if allowed
bqueue dispatch-full BLOOM 180 --dry-run                                       # print the decision only
bqueue dispatch-full BLOOM 175 --main-fix --reason "fixes main"                 # allowed while MAIN-RED exists
```

Exit codes: `2` refused (one line `refused: <why>`), `1` the gh call failed, `0` dispatched (with `--dry-run` or `BQ_DRY=1`:
would dispatch, nothing sent).

## What it checks, in order

1. Not run as the agent user (`bark-agent`): agents never dispatch.
2. MAIN-RED (`~/code/bark-queue/MAIN-RED`) exists and `--main-fix` is not given: refused, before any gh call.
3. `gh pr view <pr> -R <slug>`: the PR must be open, its branch must be in the same repository, and `gh workflow run ci.yml -R
   <slug> --ref <branch>` must pass `gh_dispatch_ok` (no trunk, no `integration*`, no `refs/`).
4. The CI runs on the head (`gh run list --commit <head>`, the same reader as `ci_full_run_state`): any run queued or in progress
   means refused (wait for it).
5. Each run on the head (`gh run view --json jobs`): refused if any run passes the full rule (`ci_run_full_pass`). That is legacy
   8/8, or for a two-tier run (a `CI result` job, queue-45) the 7 required jobs with no failed unit job. It checks every run on
   the head, not only the newest one the gate reads. A passing full run means a new full run would repeat it, even after a later
   light run or a later failed run. To retry a failed run on the same head, use `gh run rerun <id> --failed` (the runner already
   does this once per run, `rerun_failed_once`).
6. Any gh error or timeout means refused (fail closed).

Allowed (exit 0): only a light run (two-tier light or heavy, or legacy build (22) + gates (22) with idle legs) passed, the full
run failed or was cancelled, or there is no CI run on the head yet.

## What it writes

- It sends exactly `gh workflow run ci.yml -R <slug> --ref <PR branch>` through `sh(..., ci_dispatch=True)`, so the queue-30e
  rules hold. `sh` adds its own `allowed: ...` line to `logs/runner.log`.
- It writes one `dispatch-full: <slug>#<pr> (<branch>, head <8>) [item <id>]: ci.yml dispatched by hand: <result>; reason: <reason>
  (queue-46)` line to `logs/runner.log`, also when the gh call fails.
- When the PR belongs to a queue item (`state/<id>/pr`, the row that owns the label when several share it, queue-42), it writes
  `state/<id>/dispatch-<head12>` with `<UTC time>\t<reason>\t<result>`. This happens after a successful call, or after a timeout
  (the run may still have started). A failed call writes no state file.
- It never cancels a run and never calls `gh api` or `gh auth`.

## Notes for T3

- The item prompt asked for a new module `bqlib/dispatch.py`. A new module also needs `bqlib/__init__.py` (`ORDER`) and
  `tests/test_modules.py` (its module list). Neither is in queue-46's areas, so the code sits in `bqlib/cli.py` (the top layer,
  which may import from `bqlib/github.py`). Moving it is mechanical: move the three functions, add `dispatch` between `status`
  and `cli` in both lists, and import `cmd_dispatch_full` in `cli.py`.
- **Open: `tests/test_ci_policy.py` check 5 fails with this change** (and so does its wrapper in `tests/test_bqueue.py`). The
  check pins exactly one `ci_dispatch=True` call in the runner source, inside `ci_dispatch_full_once`, and `CI_DISPATCH_WORDS`
  written 3 times. queue-46 adds a second sender on purpose (`cmd_dispatch_full`), so the check needs updating in that file:
  allow 2 calls, one inside `ci_dispatch_full_once` and one inside `cmd_dispatch_full`, and 5 `CI_DISPATCH_WORDS`. That file is
  outside queue-46's areas, so this item does not change it.
- The guard only works if hand dispatches go through it. A bare `gh workflow run` from T3's shell is not checked.
- Rollback: stop using the command. Nothing in the runner calls it.
