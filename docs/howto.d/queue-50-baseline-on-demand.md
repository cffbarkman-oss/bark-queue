# queue-50-baseline-on-demand: the trunk baseline runs only when a reviewer asks (T3 t321, load t320)

## Why

The BLOOM trunk baseline (queue-10, unit `bqv-baseline-BLOOM`) ran `check-protected` and `check-all --from audit-status` at
every new main SHA. On 14 Dec 2026 `logs/runner-tmux.log` showed 64 published runs, each 1500-2170 s, back to back
(10:27 to 13:41: 6 runs, about 3 h of check-all). Main moved faster than a run finished, so most reviewers still met a SHA
with no `done` and ran the trunk checks themselves. A reviewer needs the baseline only when a gate is red on its
branch: it tells "already red on the trunk" from "this branch broke it".

## What changed

- **Setting `trunk_baseline.mode`**: `on-demand` (the new default, set in `settings.json`) or `every-sha` (queue-10's old behaviour,
  the instant rollback; nothing else changes). Any other value reads as `on-demand`, and the STATUS.md line then names it.
  `trunk_baseline.enabled = false` still switches the baseline off in both modes.
- **The reviewer's helper**: `bqueue baseline-request <repo> <sha> --gate <gate> [--accept-newer] [--by ID] [--wait S]`.
  - `<sha>` is the full `git rev-parse origin/<base>`; `--gate` names the gate that failed on the branch (e.g. `11`,
    `commit-scope`; other characters become `-`). The requester id defaults to `$BQ_ITEM`, the queue item of the agent unit.
  - Prints one line. Exit 0: `done <folder>` (compare against `protected.txt`, `check-from-audit-status.txt` and
    `exit-codes.json` there). Exit 3: `pending ...` with the position and an ETA. Exit 1: `none: <why>`, run the trunk
    checks yourself (as before). Exit 2: usage.
  - It waits while pending, looking every 20 s, for `--wait` seconds (default `trunk_baseline.wait_s` 300, never more than
    `wait_max_s` 1800). It writes no request when the answer is already `done` or a final `none`.
  - **Exact SHA**: without `--accept-newer` it only ever answers with the folder of exactly `<sha>`. With `--accept-newer` a
    newer trunk SHA's baseline may stand in; the line then names both SHAs and says which one to compare against.
- **Where the request goes**: the baseline root (`/srv/bark-queue/baseline`) is the runner's own and is bound read-only into
  every agent unit, so agents cannot write there. The helper drops an empty file named
  `<repo>@<sha>@<requester>@<exact|newer>@<gate>` into `trunk_baseline.request_dir` (default
  `/home/bark/code/bark-queue/reports/baseline-requests/`; `reports/` is the one folder every agent unit may write, no
  sandbox change). The runner reads only names (never content, never through a symlink), deletes each one it read, and keeps
  the queue in `<root>/<repo>/queue.json` (0644, read-only for agents), which the helper reads.
- **The runner pass** (`tb_demand_pass`, bqlib/agents.py): the tick starts a pass only when the inbox has a request or a
  queue.json has one pending (at most every `request_poll_seconds`, default `poll_seconds` 30; `poll_seconds` 120 after an
  error). No request: no pass, no fetch, no run, no write. In a pass, per repo, while requests are pending:
  1. fetch the trunk into the baseline's own ref (as before);
  2. end a request whose SHA is already published, one not asked for in `request_ttl_s` (7200 s, `expired`), one that is not
     a commit on `origin/<trunk>` or is more than `max_behind` (200) commits behind it (`refused`);
  3. order the rest **newest SHA first** (fewest commits behind the tip);
  4. drop a request whose every requester passed `--accept-newer` when a newer trunk SHA is pending or published (its record
     points at that SHA). One exact requester keeps the SHA; an exact request for a dropped SHA queues it again;
  5. run the first one with the unchanged `tb_compute` (same sandbox, same checks, same publish/withhold rules), then read the
     inbox again. A failed run is tried again up to `max_attempts` (2) times; `withheld` never. A run left `running` by a runner
     that stopped is queued once more.
- **Records**: every run, both modes, writes one log line
  `trunk baseline <repo> at <sha12>: <outcome> in <s> s; mode <mode>; requested by <ids> (failed gate(s) on their branch: ...)`
  and one row in `<root>/runs.tsv`. STATUS.md shows `- Trunk baseline (queue-50): mode ...; today N run(s), P published,
  M min, R requester(s); now X running, Y request(s) pending`.
- **`bqueue baseline-plan`** (read-only: no fetch, no delete, no write) prints that line, the inbox and each repo's queue,
  and what the next pass would start: `nothing: no request (mode on-demand starts no baseline without one)`.

Not changed: what the baseline runs, its sandbox, its publish/withhold rules, and the review blocking rules.

## Follow-up for queue-48 (templates/review.md point 4 is queue-48's)

This item changes the runner side only, nothing else. Until review.md says so, reviewers keep using a `done` folder when one exists and
otherwise run the trunk checks themselves, exactly as now. The text to add to point 4:

> Call `bqueue baseline-request {repo} <sha> --gate <the gate that failed>` only when a gate fails on the branch. On `done`,
> compare against that folder; on `pending`, run the branch checks meanwhile and call it again; on `none`, run the trunk
> checks yourself in a throwaway clone as before.

## Rollback

`trunk_baseline.mode = "every-sha"` in settings.json: the next runner loop runs the trunk tip as queue-10 did (the runner
reloads settings each loop). Requests already in the inbox wait there untouched until the mode is back.

## Measured (21 Dec 2026, this box, `nice`)

- **Before (every-sha)**: the 20 published BLOOM folders under `/srv/bark-queue/baseline/BLOOM/` (14 Dec 15:14 to 15 Dec
  02:01) took 1383-1830 s each by `exit-codes.json` `seconds`, median about 1660 s, back to back: about 9 h of check-all in
  11 h, whether or not any reviewer read them. CPU seconds per run are not recorded there, and `/usr/bin/time` is not
  installed here; each run is one CPU-bound `npm ci && build && check-all` in the sandbox.
- **After (on-demand)**, on the live settings with `enabled` forced on (the live copy has `trunk_baseline.enabled = false`
  as a local edit) and the live baseline root: 1000 runner ticks started 0 passes, 0 fetches and 0 runs, in 24.8 ms wall and
  24.8 ms CPU in total. `bqueue baseline-plan` printed `next start: nothing: no request`. A run happens only for a SHA that a
  reviewer asked for, once, however many reviewers ask for it.

## Turning it on

The live `settings.json` has `trunk_baseline.enabled = false` (a local edit). After this merges, remove that key or set it
to true: mode `on-demand` then starts nothing until a reviewer asks.
