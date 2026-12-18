# queue-62: settled rows leave their implicit registers out of the areas file (T3, 18 Dec 2026)

**Why.** BLOOM's commit-scope gate refuses an areas file over 1 MiB (`scripts/check-commit-scope.mjs`). queue-49 adds about 70
generated-register paths (`docs/registers.d/*.json` and the six aggregates) to every BLOOM code row. On 17 Dec 23:14 the signed file
reached 1,052,265 bytes, and every CI run, on main and on every PR, failed commit scope.

**Rule.** CI checks a PR's own commits and a push's commits. The push run of a merge checks every commit of the merged PR; it can
wait in main's concurrency group, and any run can be re-run later. So `write_areas_file` leaves a row's implicit areas out only
while the row is settled (`settled_rows` in `bqlib/tsv.py`):

- its status is terminal, and it ended more than `implicit_areas_settled_days` ago (default 3);
- it has no PR, or its PR closed more than that long ago. The close time is the later of GitHub's `closedAt`, which
  `prune_worktrees` records in `state/<id>/pr-closed-at`, and the last time a saved open-PR list showed the PR open (a PR that
  was reopened and closed again). A PR in the last saved list of any repo keeps the row, at any age of that list;
- no row that is not settled can carry its commits: none has the same PR, names its PR as superseded in its title
  (`Continuation on BLOOM #190`, `Recreate #190`), or works on its `queue/<id>-<date>` branch (the adopt column or
  `state/<id>/branch`);
- and it works on the `queue/<id>-<date>` branch of no row that is not settled, nor of an id that is no longer a row. A row
  with no PR of its own still counts: `gates-04e-ci-optional-file` failed its push, and its commit reached #234 by a push
  made by hand. This is repeated until nothing changes, so a chain of continuations keeps every row on it.

Every unknown keeps the registers: a close that `prune_worktrees` has not recorded yet (it runs hourly, and only for queue.tsv rows
whose worktree still exists), a `pr-closed-at` older than the `pr` file (it may belong to an earlier PR of the row), an
unparseable time. Declared areas, waivers and fragments never change. One limit stays: a PR reopened more than the window after
its recorded close counts as closed until its repo's list is read again (every two minutes while that repo has queued rows),
so a run in that gap can fail commit scope; a re-run after the next read and publish passes.

**The saved open-PR list.** `bqlib.github.open_prs` writes `state/open-prs-<repo>.json` after each full read: `at`, `urls` and
`seen` (each URL's last read time it was open, kept 30 days, or twice the window when that is longer). It writes through a temp
name of its own process and thread, so the runner and a `bqueue` command never mix their writes. A missing, old or unreadable copy
only loses the open evidence. Rows whose PR closed long ago still settle, so the file does not grow back over the limit: on a copy
of the live queue (18 Dec 11:50) the file is 645,268 bytes whatever the state of the list, where the first rule gave 1,057,935
bytes once the list was an hour old. The runner logs a WARNING when the file passes 900,000 bytes.

**Undo.** `"implicit_areas_settled_days": 0` in settings.json restores the old file.
