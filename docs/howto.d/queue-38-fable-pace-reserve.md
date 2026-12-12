# Fable pacing fixes after queue-21 (queue-38)

Sources: owner 9 Dec night M11 (Fable paced to its reset with a ~15% reserve; order: P4 re-reviews, then CRITICAL money items,
then second reviews), 9 Dec late Q5 A (lane pacing), T3 t220 (floor `pace_min_slots`), Charlie 12 Dec 03:09, t242. Findings:
`reports/2026-12-09/rev-fable-bq-07-runner-m10-m11-ci.md` rf7-005, rf7-006, rf7-007 and rf7-010. Probes:
`tests/test_fable_pace.py`.

## Where the code is

When this item started, queue-21 and queue-33 had both merged. The pacer is in the runner, and `bqueue.py` is only the entry
point. `hooks/pace.py` is still in the repository, but only as a record: the queue-21 note retires it (`bark-pace.timer`
disabled). This item does not change it. The files that replace this row's areas `bqueue.py` / `hooks/pace.py`:

| Change | File |
| --- | --- |
| Hysteresis, `fable_reserve_item`, `fable_rank`, the reset read by `fable_pace_mode` | `bqlib/models.py` |
| The pacing step: Fable bookkeeping, burn per Claude lane held, cut wait, `median_item_minutes`, `claude_lanes_held` | `bqlib/scheduler.py` |
| run_agent keeps Fable for `fable_paths` rows too | `bqlib/agents.py` |
| Fable-first order in the loop; the STATUS.md warning line; the loop passes the lanes-held count to `pace_tick` | `bqlib/status.py` |
| Constants (`FABLE_LEAVE`, `FABLE_WARN_EVERY`, `PACE_CUT_WAIT_*`) | `bqlib/settings.py` |

## What changes

**Fable mode (rf7-006)**

- The mode now has a 2-point hysteresis. From `all`, it goes to `priority` only when Fable is above line + 5. From
  `priority`, it goes back to `all` only when Fable is below line + 3. The ~15% reserve rule and the boost rule are unchanged.
- **The `/usage` reading has no Fable line:**
  - the last mode stays;
  - `state/usage-pace.json` gets `fable_unread_since`;
  - STATUS.md shows a `WARNING: Fable pacing blind` line under the Runner line;
  - `logs/pace.log` and `runner.log` get one `pace: WARNING: the /usage Fable line ...` line per hour.

  The next reading that has the line clears all of this.
- **The whole `/usage` call is unreadable:** no state is written, as before. The runner remembers the time in memory, so
  STATUS.md warns as well. A runner restart forgets it until the next step.
- **Fable weekly reset:** when the stored Fable reset time passes, the mode reads `all` at once (`fable_pace_mode`), even
  before the next step and even if `/usage` cannot be read. The next readable step writes `all` and starts the hysteresis
  again. T3's hand override `settings.fable_pace` (without `_by: pace`) still wins over everything.

**Who keeps Fable in `priority` (rf7-005)**

- The loop sorts the waiting items before the usual keys: first `fable_only` rows (P4 re-reviews), then Fable rows that
  `fable_reserve_item` keeps on Fable, then everything else in the usual order (merge-first, blocker-first, file order).
- `fable_reserve_item` is true for:
  - `money_item` (declared areas or the PR's real files; it fails closed);
  - a Fable row whose areas or PR files fall under `settings.fable_paths` (queue-32), when that list is set.
- `run_agent` uses the same test, so a `fable_paths` row also keeps Fable. Every other Fable row runs on Opus high, as today.
- The sort makes no GitHub call (review round 1). It ranks from the declared areas and from PR files the runner has already
  cached for the last push (`pr_files_cached`). A row whose PR files are not cached ranks with the reserve group (fail closed).
  `run_agent` still reads the PR's files when the row starts, so the model choice is unchanged.
- In mode `all` the order is unchanged.

**Lane step (rf7-007)**

- Every loop counts the Claude-pool items holding a lane (`claude_lanes_held`: the same count the loop checks against
  `claude_slots`, Opus and Fable items only) and adds it to a time-weighted average. The count goes above the cap right
  after a cut, while items started before it still run.
- It counts items, not agent calls. An item holds its lane for its whole run, also between calls (a non-Claude second
  review, a usage-limit pause, push and gates). A Claude reviewer on an OpenCode or Haiku item holds no Claude lane and is
  not counted. (Review round 2: the first version counted agent calls in progress, which stopped raises behind the line.)
- Each step stores the average in its sample (a 4th field). The burn is judged per lane held:
  `lanes = needed rate x average lanes held / burn`. Items that still run after a cut therefore no longer make the next
  step cut again.
- Samples without the count (older state, `bqueue pace --step` from the CLI) are judged per lane, as before.
- When the burn is behind the line, the step never cuts, even if idle lanes put the per-lane-held target lower. When it is ahead,
  the step never raises.
- **Cut wait:** after a cut, no further cut until one median item duration has passed. The median comes from
  `costs/all.tsv`: per item, the time from its first to its last cost row in the last 14 days.
  - Items with one row are skipped.
  - With fewer than 3 items, the wait is 60 minutes.
  - The median is kept between 30 and 360 minutes.

  A raise is never held by the wait. The step logs `cut wait: X of Y min`.
- The floor (`pace.min_slots` and `pace_min_slots`), the 3-lane step, the 5-hour guard and the error band are unchanged.

## Not verified (T3)

- **The exact `/usage` Fable label.** `parse_usage` still matches `Current week (Fable): N% used ... resets ...`, as
  hooks/pace.py did. This item did not see a live `/usage` output. If the real label differs, the new warning fires every
  hour. Then fix the pattern in `bqlib/scheduler.py` `parse_usage`.
- **The median is a proxy.** A cost row is written when a session ends, so the first session's length is missing, and waits
  between rounds (CI, pauses) are included. Watch the `cut wait` lines in `logs/pace.log` for the first days.
- **Fable rows run before merge-first work** in `priority` mode. This is the owner's M11 order. If it starves merge-first work,
  T3 can set `settings.fable_pace = {"mode": "all"}`.
- A Fable row with a PR whose files are not in the runner's cache yet (for example right after a restart) sorts with the
  reserve group in `priority` mode, even if its PR turns out not to touch money. It still runs on Opus high when it starts.
- The live `settings.json` still holds the `fable_pace` entry left by hooks/pace.py (`_by: pace`). The runner ignores it while
  pacing is on (queue-21). Remove it when convenient.

## After the merge

No settings change is needed. Restart the runner. Samples written before the upgrade have no lanes-held count, so the steps judge
per lane until at least half of the burn window has samples with a count. After that they judge per lane held.
