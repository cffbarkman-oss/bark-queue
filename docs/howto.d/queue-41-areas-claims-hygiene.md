# queue-41: glob areas refused, every claim status honoured, dead restart code is removed

Findings: rev-fable-mig-14 round 1 decision 1 (t183u 06:31), research-12 F15, F16 and F17. Code: `bqlib/tsv.py`
(`GATE11_GLOB_CHARS`, `glob_areas`, `glob_area_message`, `write_areas_file`), `bqlib/models.py` (`validate_rows`),
`bqlib/overlap.py` (`CLAIM_STATUSES`, `claim_holds`, `overlap_blocks`), `bqlib/cli.py` (`cmd_start`).
Probes: `python3 -I tests/test_areas_claims.py`. Since queue-33 these bqlib/ files replace `bqueue.py` in this row's areas.

## Glob areas (`*`, `?`, `[`, `]`)

BLOOM's gate 11 (`scripts/check-commit-scope.mjs` line 140) calls an areas row malformed when one area
holds any of these characters. The PR head then fails, as #14 did until T3 rewrote its row as an explicit list.

- `bqueue add` refuses such a row for a repo in `gate11_repos()` (bark-recon, and BLOOM while `bloom_imported` is true). The
  error names the area and the rule: list every path explicitly, as a file, or as a folder that ends in `/`. One such row refuses
  the whole file, as every other `add` error does. Nothing is written.
- For other repos (bark-queue) the row is added. `bqueue add` prints a `warn:` line that says the repo has no gate 11.
- The check sits in `validate_rows`, so the auto-refill (`add_check`) meets it too. The refill already refused globs itself.
- `write_areas_file` logs a `WARNING: commit-scope-areas.tsv row <id> has area ...` line for each row that still has such a
  glob area. This covers queue rows, held rows and `extra_area_rows`. The runner logs each row once per process, and logs it
  again only when its areas change. It never rewrites a row: T3 edits `queue.tsv` or the settings by hand.
- Live count on 21 Dec 2026, read only: 0 rows in `queue.tsv`, 0 in `queue-held.tsv`,
  and 0 in `area_waivers` or `extra_area_rows`. The new rule refuses no live row.

## Manual claims in QUEUE.md

QUEUE.md documents the statuses `queued | running | draft-pr | blocked | done | held`, and older rows say `claimed`. The runner
used to honour only `claimed` and `running`. Now every status except `done` keeps the claim's areas from the queue, and case
does not matter. An unknown or empty status keeps them too (fail closed). The runner logs it once per process as
`QUEUE.md claim <item> has unknown status ...`, so that T3 can fix the row. To free the areas, write `done` in the Status cell.

On 21 Dec 2026 the live Claims table held three `done` rows and one `claimed` row, so nothing that runs today changes.

## Restart

- `cmd_start` lost its `if os.path.exists(state/runner.lock): pass` branch, which did nothing. The real guard is the flock in
  `acquire_runner_lock` (`bqlib/state.py`), where a second `bqueue run` exits with `bqueue runner already running`.
- `restart-watcher.sh` and `restart-watcher.sh.bak` are deleted. They pinned an old runner PID and three old item ids.
  HOWTO.md's "Drain, then restart" text still says not to use the deleted script. That line can go when T3 next folds the howto.d
  notes into HOWTO.md. Use the drain-then-restart steps there.
