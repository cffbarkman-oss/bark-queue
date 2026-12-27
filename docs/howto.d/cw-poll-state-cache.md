# cw-poll-state-cache: read each state file once per listing pass

Every poll (about every 30 seconds) opened some 40,000 state files.
Most were the same few files of the 1,171 rows, read again and again to write STATUS.md, QUEUE.md and the areas file.

`state_reads_cached()` (bqlib/state.py) is a scope in which the calling thread reads each `state/<id>/<key>` once.
It is used in four places only: `write_areas_file`, `sync_md`, `render_status` and the fan-in ordering block of `_loop_once`.

## What stays as it was

- Reads that decide something are always fresh: starting a row (`item_reason`), the brakes, the label resync, rebind and auto-merge.
- Every scope starts empty and ends with its function. So a file T3 or `bqueue` writes by hand (`cleared`, `owner-approved`,
  `status`, `reviewed-sha`) shows up in the next pass, as before. STOP and the pause files never went through this cache.
- Other threads never see the cache. The thread's own writes drop the entry.
- A file that cannot be read is not cached, so the next read tries again. Only a missing file is cached as missing.
- `render_status` records no PR as closed for later passes, and the label resync checks again any PR that a fresh open list names.

Do not open a scope around code that starts, labels, rebinds or merges. `tests/test_poll_state_cache.py` group 5 checks the loop.

Rollback: revert the PR. There is no setting and no new file.
