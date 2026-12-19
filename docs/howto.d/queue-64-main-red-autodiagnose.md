# A diagnosis row when BLOOM main stays red (queue-64)

Source: Charlie, 18 Dec 2026 ("I approve all picks", Q2 A).
Code: `bqlib/mainred.py`; the call in `bqlib/status.py` `_loop_once`, right after `main_red_tick`; the order in
`bqlib/scheduler.py` `start_first_rank`; the STATUS.md P0 line (`main_red_status_line`).
Probes: `tests/test_main_red_autodiagnose.py`.

## What happened

On 18 Dec BLOOM main was red for 8 h (11:42 to 20:12), and nothing acted.
The cause: a classifier refused a new log line (fixed in bark-queue #52).
The runner wrote its P0 report, `reports/<date>/main-red-<sha>.md`, and then it waited for T3.

## The rule

Each runner pass, while `MAIN-RED` exists:

- **The age of the red** is the time since the `MAIN RED:` line in `logs/main-watch.log` that began this red.
  It is never the `MAIN-RED` file's time: `hooks/main-watch.sh` rewrites that file on every tick.
  The runner reads the log backwards from its end, at most 8 MB.
  The first `MAIN RED:` line it meets is the start of the current red.
  Later lines (a registers-stale verification start, an `UNKNOWN` state) do not move that start.
- **At `after_minutes` (default 30) or more**, the runner adds one row for the first failing sha listed in `MAIN-RED`.
  That is the sha of the P0 report.
  The row is `diag-main-red-<sha8>`: repo BLOOM, base `@trunk`, model opus, kind research, no areas.
  Its prompt goes to `prompts/diag-main-red-<sha8>.md`.
- **Never while `REGISTERS-STALE` exists.** Then the red may be stale registers only, and T3's refresh PR is the fix.
  This includes the 6 h case, where main-watch keeps `REGISTERS-STALE` beside a new `MAIN-RED`.
- **Once per red sha.** `state/main-red-autodiagnose.json` records each sha8 and what came of it (`added`, `refused`,
  `present`, `error`). The same sha never gets a second row, also when T3 has removed the first one.
  A new red sha within the same red spell gets its own row.
- **The add path of `bqueue add`.** The row passes `add_check` (`validate_rows`), then the planning gate with no override,
  then `append_rows`, exactly as the auto-refill does (queue-61).
  The log line is `diag-main-red-<sha8>: queued by bqueue main-red-autodiagnose`.
  A gate that cannot finish (an unknown open-PR list) refuses nothing: the next pass tries again.
  A refusal by the checks or the gate is recorded with its reason and logged, and that sha is not tried again.
- **It goes first.** In the loop's sort, the runner's diagnosis rows rank before every other row, so a free Claude lane takes it.
  The row starts in the pass that adds it if a lane is free.
  Research rows are not held by the brake, and every other start rule still applies (pauses, load guard, STOP).

## The prompt

The prompt names each failing run URL from `MAIN-RED`.
It quotes only a plain workflow name and an Actions run URL of the BLOOM repo; any other line is counted and withheld.
It also names the runner's P0 report when there is one.
It asks for:

1. the root cause: the failing job, step and first error line of each run, and the commit behind it;
2. the kind of red (stale registers, a classifier gap, a flaky job or a real regression), with its evidence;
3. the exact fix. For code, it is drafted as branch `fix/main-red-<sha8>`.

A research row is read-only by the runner's own rules (`templates/research.md`, `run_research` in `bqlib/agents.py`).
Agents also hold a read-only token (queue-28).
So the agent cannot push the branch, nor open the draft PR itself.
It writes the patch next to its report (`reports/<date>/diag-main-red-<sha8>.patch`, `git apply`-ready).
The report gives the draft PR's title, body, commit subject and areas, and a queue row for the fix.
For a flaky job or stale registers the report is the whole answer, with the one step T3 takes next.

## What T3 does

1. Read `reports/<date>/diag-main-red-<sha8>.md` once the row is done.
2. For a code fix, add the fix row the report drafts (`bqueue add`).
   Its PR is a draft PR with the usual reviews.
   Its full CI goes through `bqueue dispatch-full --main-fix` while `MAIN-RED` exists.
3. Otherwise, take the step the report names (a rerun, or `~/bin/t3-registers-refresh.sh`).

Merges stay with T3 and the merge loop.
Nothing merges under `MAIN-RED` except the existing `--main-fix` path.

## Settings

```json
"main_red_autodiagnose": {"enabled": true, "after_minutes": 30}
```

- `enabled`: true or false. No key means the default, which is on.
- `after_minutes`: a whole number from 1 to 1440.
- A key starting with `_` is a note; any other unknown key, or a bad value, turns the feature off.
  The log then says why, once, and STATUS.md says so in the P0 line.

**Undo:** set `enabled` to false.
No new row is added, and a queued diagnosis row loses its first place.
T3 removes a queued row from `queue.tsv` as any other row.

## settings start_first

`start_first` is a list of item ids that sort first, in list order (T3 17 Dec: workflow fixes first).
It ranks after the diagnosis rows and before the Fable priority and blocker-first order.
It is order only: dependencies and every start rule still apply.
Until now it lived only as an uncommitted edit of the live `bqlib/status.py`.
This item puts it on main, in `start_first_rank`, with the same meaning as before.
When this item lands, T3 drops that live edit in favour of main.
The live file also carries an `open_pr_map` edit of `ready_items`; this item does not include it.

## Strictness: it fails closed

Each of these adds no row and logs one line while it lasts:

- no `logs/main-watch.log`, or no `MAIN RED:` line within the last 8 MB of it;
- an end line (`removed MAIN-RED`) after the last `MAIN RED:` line, so the start of this red is not in the log;
- a time stamp whose zone is not UTC, GMT, CET, CEST, a `+hhmm` offset or the runner's own zone at that time
  (in the runner's own zone, the DST hour that repeats is told apart by its name);
- `MAIN-RED` naming no failing run with a sha of at least 8 hex characters;
- no BLOOM slug in `repos.json`;
- an unreadable or malformed `state/main-red-autodiagnose.json`, since once per sha could not be checked then;
- the log file as a symlink;
- an error inside the tick: the pass then goes on without a row.

## Left out

`bqueue stages` (`bqlib/cli.py` `STAGE_LINES`) counts a row's lane wait from `queued by bqueue add|release|auto-refill`.
It does not know `main-red-autodiagnose`, so for this row the wait counts from its first `waiting - ` line.
`bqlib/cli.py` is outside this item's areas.
