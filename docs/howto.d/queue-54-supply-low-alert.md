# Supply-low alert: the runner says when the queue is about to run dry and lanes would idle (queue-54)

Sources: T3, 16 Dec 2026 13:40 CET, under Charlie's delegation (Charlie 13:25: make the workflow self-driving, never sacrifice
quality or progress, never weaken a gate); T3 addendum 14:31 (status and CLI areas). Code: `bqlib/scheduler.py`
(`supply_low_tick`, `supply_line`, `supply_last_stage`, `supply_reason_key`, `supply_cfg`), the call at the end of each pass in
`bqlib/status.py` `_loop_once`, the STATUS.md line (`render_status`, `supply_low_line`) and `bqueue status` (`bqlib/cli.py`
`cmd_status`). Probes: `tests/test_supply_low.py`.

## What happened

Twice on 16 Dec 2026 the lanes idled because every remaining row was blocked (on held PRs, owner decisions or closed
dependencies), and nobody noticed for hours.

## The rule

After every scheduling pass the runner counts, for each pool (claude, opencode, haiku):

- **runnable**: the queued rows that would start if a lane were free. Their wait reason is `ready: waiting for a free <pool> lane`,
  or they passed every check and only the host guard throttles them. A row the pass has just started holds a lane now; it is
  no longer supply.
- **free-or-soon lanes**: cap - (lanes in use - lanes whose item is in its last stage), never below 0. An item is in its last
  stage when it has ended (the loop drops its worker at the next pass), when a research item is researching, or when a code item
  is in review round `max_fix_rounds`: no fix round can follow that review, so the item ends whatever the verdict. Every other
  status (implementing, a fix round, an earlier review round, rate-limited, unknown) counts as busy.
- A pool is **low** while runnable < free-or-soon lanes.

When a pool has been low for 20 minutes on end, it is alerted: the runner writes `SUPPLY-LOW` in the queue home and logs one P1
line. It removes the file once each alerted pool has as many runnable rows as free-or-soon lanes again (runnable >= lanes), and
logs one `supply-low: cleared: ...` line. A pool that recovers while another stays alerted gets its own log line, and the file
then lists only the pools still alerted. A pool that has been low for less than 20 minutes is not in the file. The next low spell
needs 20 minutes again and gets its own P1 line.

`SUPPLY-LOW` is one line: the time; per alerted pool its runnable rows, queued rows, free-or-soon lanes (cap, in use, in their
last stage) and since when it is low; then the 5 blocking reasons that hold the most queued rows of those pools, with row counts.
For example:

    SUPPLY-LOW 2026-12-16 13:25 CET: claude 0 runnable of 9 queued < 3 free-or-soon lanes (cap 5, 3 in use, 1 of them in their last stage), low since 2026-12-16 13:05 CET. Top blocking reasons: brake: 10 queue PRs wait on Charlie (5 rows) | areas overlap open PR #33 (2 rows) | depends on queue-51: PR not merged yet (2 rows)

A reason is the row's wait reason on one line, without a trailing `(...)` detail, so the rows that one PR, one dependency or one
rule holds count together (`areas overlap open PR #33 (a.ts)` and `... #33 (b.ts)` are one reason). Most rows rank first, and
ties go by text. A reason longer than 160 characters is cut. Only the rows of the pools the line lists count.

**What T3 does with it:** queue rows that can run now (areas no open PR or running item holds, no unmet dependency), or clear
the top reasons (merge or decide the PRs behind the brake, unblock the dependency). The line clears by itself.

## What it never does

It never starts, skips or reorders a row, and it makes no gh or git call. It reads what the pass decided (each queued row's wait
reason in `state/<id>/waiting`, the host guard's list, the lanes in use), plus the pause files and settings. It writes only
`SUPPLY-LOW` and `state/supply-low.json`, and no scheduling decision reads either of them. Probe (5) runs the real loop twice,
with the feature on and off. It compares the starts and their order, every row's status and wait reason after every pass, the scheduling log
lines and the gh and git calls; all are identical. If the check itself fails, the loop logs `supply-low check failed ...` and
the pass goes on.

## Strictness: it fails closed

- **A pass that cannot count a pool changes nothing for it**: a STOP file or wait-for-process gate (the loop then decides
  nothing), the pool's usage-limit pause (haiku shares the Claude account's), the legacy load guard. The clock, the alert and
  the last count stay. An alerted pool's line then says `[not counted now: ...]`. So an unknown state never starts or ends a
  low spell and never clears the alert; a spell that began before a hold can alert as soon as that hold is over.
- **A gh error never clears the alert.** Rows in a repo whose open-PR list is unknown wait on that reason (or on the brake while
  a list was never read), so they count as blocked. A gh outage that idles the lanes for 20 minutes raises the alert; the line
  names that reason with its row count.
- **A lost record does not clear the alert by itself.** If `state/supply-low.json` is missing or unreadable while `SUPPLY-LOW`
  exists, every pool counts as alerted. A pool still low keeps the alert without a second P1 line, a pool that is not low
  clears it, and a pool that cannot be counted leaves the line exactly as it was. A field of the wrong type reads as absent; a
  clock in the future is pulled back to now.
- **Bad settings fail towards alerting.** Only a JSON `false` in `supply_low.enabled` turns the alert off. A `minutes` value
  that is not a finite number >= 0 reads as 20.
- **A failed write loses nothing.** The file is written first, then the record, and the log line last. A write that fails
  leaves the record unchanged, so the next pass writes it again and logs the P1 line exactly once.
- **Deleting `SUPPLY-LOW` by hand does not silence it.** The next pass writes it again as long as the pool is still low.
- **An unused pool never alerts; a pool that runs dry does.** A pool with no queued row, nothing running and no low spell is
  left out (a pool T3 does not feed has nothing to run dry). The pass right after its last item ends still counts it, so a pool
  that empties alerts 20 minutes later and stays alerted until it is fed again. A pool with 0 slots is never low.

## What changed for whom

- **STATUS.md**: a `**P1:** SUPPLY-LOW ...` line at the top (after a P0 main-red line and the registers-stale line) while the file
  exists.
- **`bqueue status`**: prints `!! SUPPLY-LOW ...` straight from the file, so it is current between runner passes and with no
  runner.
- **runner.log**: one `P1: SUPPLY-LOW ...` line per alert, one `supply-low: cleared: ...` line when it ends.
- No gate, review, CI rule or scheduling decision changes. This PR does not change the live `settings.json`: the defaults apply
  once T3 deploys the merged code.

| key (settings.supply_low) | default | meaning                                                                              |
|---------------------------|---------|--------------------------------------------------------------------------------------|
| `enabled`                 | true    | JSON `false` turns it off: the next pass removes `SUPPLY-LOW` and its record         |
| `minutes`                 | 20      | how long a pool must stay low before the alert (0: at the first low pass)            |

## Check it

`bqueue status` prints the line while it exists. `state/supply-low.json` holds per pool the clock (`since`), `alerted`,
`active` and the last count (queued, runnable, cap, used, soon, lanes, reasons).

## Undo

- Turn it off, no restart needed (the loop re-reads `settings.json` every pass): set `"supply_low": {"enabled": false}` in
  `settings.json`. The next pass removes `SUPPLY-LOW` and `state/supply-low.json` (one log line when the file was there) and
  counts nothing more. `"supply_low": false` does not turn it off: only `enabled` does.
- Remove it: turn it off as described above for one pass, then revert this PR. If you skip that pass, delete a leftover
  `SUPPLY-LOW` and `state/supply-low.json` by hand; nothing else reads them.
- `SUPPLY-LOW` is not in `.gitignore` (outside this item's areas), so while it exists it shows as an untracked file in the queue
  home's checkout, as `MAIN-RED` does.
