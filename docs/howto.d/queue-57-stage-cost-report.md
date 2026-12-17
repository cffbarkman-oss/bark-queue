# queue-57: `bqueue stages`, the daily stage-timing and cost report

Source: T3's audit of 16 Dec 2026. T3 timed each item's stages by hand from `logs/runner.log` and `costs/all.tsv`. This
command does that audit for any day, so the 10x time-per-item target is tracked every day with real numbers.

## Use

    bqueue stages                          # today (the host's local date), the whole day
    bqueue stages --day 2026-12-16         # one day
    bqueue stages --since 08:00            # today, from 08:00 on
    bqueue stages --day 2026-12-16 --json  # the same report as JSON

The command is read-only. It opens files for reading only: no state write, no log line, no gh call, no network and no
process. `--day` must be a real date (YYYY-MM-DD) and `--since` a time from 00:00 to 23:59 (HH:MM). Anything else exits 2
with the reason.

## What it prints

- **Stage times:** n, median, p90 and max for each stage, in minutes to one decimal place.
- **Cost per stage:** for each cost stage, the runs, the unpriced runs, the summed `cost_usd` and its share of the total;
  one line for the stage (`all`) and one per effort.
- **The five slowest items:** the minutes in each counted stage, and their total.

Under the tables, the report says what it did not count: a stage that ends before its start (`skipped:`), boundary lines
with an impossible time and cost rows with no readable time (`not read:`), and unpriced runs (`unpriced:`).

`--json` prints the same report as data. Times are in seconds (`*_s`, where a median may end in .5) and in the minutes of
the table (`*_min`). Costs and shares are exact decimal strings. `items` lists each item that has a stage in the window,
slowest first, and the table prints the first 5.

## The stages and the exact log lines

`log()` writes each line as `YYYY-MM-DD HH:MM:SS <zone> <id>: <message>`. A stage starts and ends at these lines of the item:

| Stage | From | To |
|---|---|---|
| lane wait | the first `<id>: waiting - <reason>` or `<id>: queued by bqueue add` (or `release`) line before the claim | the first `<id>: claimed and started (<pool> pool)` line |
| implement | that claim line | the first `<id>: draft PR <url>` line |
| review until clean | the draft PR line | the first `<id>: merge label -> ready-to-merge on <url>` or `<id>: PR marked ready for review <url>` line after the last `<id>: fix round N of M` line (after the draft PR line when no fix round ran) |
| CI wait | that clean line | the first `merge label -> ready-to-merge` line at or after it (0 when the clean line is that line) |
| ready -> merged | that ready-to-merge line | the time in `state/<id>/pr-closed-at` |

Where the runner writes them:

- `waiting - <reason>`: `_loop_once` (bqlib/status.py). It writes one when a queued item's wait reason changes.
- `claimed and started`: `_loop_once`, when a lane takes the item.
- `draft PR <url>`: `_run_item` (bqlib/agents.py), after the push. Each run of the item writes it again.
- `fix round N of M (blocking=... high=...)`: `_run_item`, as a fix round starts.
- `PR marked ready for review <url>`: `sync_merge_label` (bqlib/models.py). In trunk mode a note follows the URL.
- `merge label -> ready-to-merge on <url>`: `sync_merge_label` too.
- `queued by bqueue add|release`: `cmd_add` and `cmd_release` (bqlib/cli.py). This item added the line. An add with
  `--hold` writes none; the row's lane wait starts at its release.
- `state/<id>/pr-closed-at`: GitHub's closedAt. `prune_worktrees` (bqlib/scheduler.py) stores it once the PR is merged or closed.

Rules:

- A resumed or retried item has several `claimed and started` lines, and several `draft PR` lines. The first of each
  counts.
- An item with a missing stage counts only in the stages it has. An item still in review has no review stage yet, and one
  that never merged has no `ready -> merged`.
- Lines that only look like boundaries are not read: `merge label -> in-progress`, `merge-label edit failed`, `gh pr ready
  failed`, `continuing at review round ...; fix round 1 was in progress`, `full CI requested ...`, and the queue-56 line
  that says `merged origin/main (<sha>) into <branch>`, a merge into the branch, not of the PR.

## Which day a stage counts on

A stage counts on the day its end falls in, from `--since` on (inclusive). So each stage counts once, on one day. The start
may be on an earlier day. The report reads `logs/runner.log` and the old copies `rotate_log` keeps (`runner.log.1` up to
`runner.log.<log_keep>`), oldest first. A wait from 23:50 to 00:20 counts 30 minutes on the second day. No other file in
`logs/` is read: not `runner-tmux.log` (a copy of the runner's output), nor the folders per item.

- `log()` writes the host's local time with its zone name. CET, CEST, UTC, GMT and numeric offsets have fixed offsets, so a
  stage across the October clock change keeps its true length. Another zone name is read in the host's own zone.
- The merge time is GitHub's UTC time, put in the host's zone to find its day: 23:00:30Z on 20 Dec is 00:00:30 CET on 21 Dec.
- p90 is the nearest rank: the value at rank ceil(0.9 n) of the sorted times, worked out in integers. Of ten values that is
  the ninth. The median of an even count is the mean of the two middle values.
- Minutes and shares are rounded half up from the exact value, so a stage of 87 s shows as 1.5 minutes (float formatting
  would print 1.4).
- A stage that ends before its start is not counted. The report lists it under `skipped:` (JSON `skipped`).
- A boundary line with an impossible time (30 Feb, 24:00:00) is not read. The report counts it under `not read:`.

## Costs

The cost rows are those of `costs/all.tsv` whose time is in the same window (the day, from `--since` on).

- The stage comes from the `phase` column, `run_agent`'s tag. `implement`; `review` is reviewer 1 (`review<N>`, and
  `review<N>b`, its verdict retry); `review-r` is reviewer 2 or later (`review<N>-r<M>`, with or without `b`); `fix` is
  `fix<N>`. Any other tag (`research`) is `other`, so the stages add up to the total.
- The effort is the `effort` column as written. A row from before queue-03 has none and shows as `(none)`.
- `runs` counts every row. `unpriced` counts the rows with no usable `cost_usd`: OpenCode reports none, and such a row is
  never counted as $0. A `cost_usd` that is not an amount (`abc`, `NaN`, `inf`, below 0, a billion or more, more than 30
  decimals) is unpriced too, and the report counts it.
- `cost_usd` is the exact decimal sum (Decimal, never float). The table rounds it to cents half up. The share is of the
  total priced cost, rounded half up to 0.1 percent.
- A row with no readable time is on no day, so it is in no window. The report counts such rows over the whole file.

## Limits (read these before comparing with the hand audit)

- **Clean line:** the clean line comes once CI is green, not when the reviews turn clean. The runner writes `PR marked
  ready for review` and `merge label -> ready-to-merge` after CI on the head reads green. In plan-A, two-tier and manual
  mode both lines come in the same second: CI wait reads 0, and the CI time (the full run for a money or gate PR) counts as
  review. In trunk mode the PR leaves draft once the light run is green, which starts the full run: CI wait is then that full
  run. No runner line marks the moment the reviews turn clean (see the follow-up below).
- **Closed PRs:** a PR closed without a merge also gets a `pr-closed-at`, as it holds GitHub's closedAt either way. A PR
  closed unmerged after ready-to-merge would count as merged. The runner logs no merge line; the report never calls gh.
- **Late merges:** a merge shows up to an hour late. `prune_worktrees` writes `pr-closed-at` at most once an hour, or when
  T3 runs `bqueue worktrees`. It does so only while the item's worktree exists.
- **Old items:** queue-add lines exist from this item on. An older item starts its lane wait at the first `waiting - ` line
  it has. An older item claimed at its first poll has no waiting line, and so no lane wait.
- **Look-back:** the kept logs bound it. Only `log_keep` (5) old files of `log_rotate_mb` (20 MB) are kept by `rotate_log`.
  A start older than the oldest kept line is not found, and that stage is missing.

## Notes for T3

- **Home of the code:** the item's areas list a new module named `bqlib/stagereport.py`. The code is in `bqlib/cli.py`
  instead, as T3 decided for queue-46 in t313 (14 Dec 2026). A new module would also need `bqlib/__init__.py` (`ORDER`),
  `tests/test_modules.py` and `docs/bqueue-modules.md`, all outside this item's areas. A later move is mechanical: move the
  `stage_*` functions and `STAGE_*` names, add the module between `status` and `cli` in both `ORDER` lists, and import
  `cmd_stages`, `stage_day_arg` and `stage_since_arg` in `cli.py`.
- The `queued by bqueue add|release` line is the only change outside the report. It changes no decision of the runner; it
  only adds one log line per queued row.
- Follow-up worth queueing: `_run_item` logs one line at the moment the combined review verdict is clean. Review and CI
  wait then split exactly in every CI mode.
- Rollback: stop using the command. To drop the new log line as well, remove the two `log` calls in `cmd_add` and
  `cmd_release`.
- Tests: `python3 -I tests/test_stage_report.py`.
