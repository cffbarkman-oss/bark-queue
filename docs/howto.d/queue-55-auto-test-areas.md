# Owner-decision shortcut for test files (queue-55)

Source: T3, 16 Dec 2026 13:40, under Charlie's delegation (item `queue-55-auto-test-areas`; addendum 16 Dec 20:00: change
the areas with the `bqlib/tsv.py` helpers `queue_row` and `write_rows`, and back up queue.tsv first).
Code: `bqlib/agents.py` (`auto_test_on`, `auto_test_package`, `auto_test_refusal`, `review_decisions` with `decision_paths`
and `decision_more`, `auto_test_decision`, `auto_test_overlap`, `widen_test_areas`, `auto_test_areas`, `auto_test_pending`,
`auto_test_note`, and the review loop of `_run_item`).
Switch: `auto_test_areas` in `settings.json`. Probes: `tests/test_auto_test_areas.py`.

## Why

BLOOM #308 (web-watchlist-screen) stopped at `blocking=0 owner-decision=1` because its own test file,
`apps/web/test/watchlist.test.ts`, was outside its areas. T3 then widened the row and queued a continuation by hand.
That answer never changes: Charlie never trades quality for speed, so the missing test gets added. The runner now gives
that answer itself, for test files only, and runs the fix round that adds the tests.

## The rule

The shortcut runs when a review round has owner items (`owner-decision` above 0) and all of the following hold:

1. **Every owner item has its line.** For each reviewer, the `owner-decision` count equals the number of its `DECISION`
   lines. A line counts when it starts with `DECISION` after list, quote, bold or code marks; templates/review.md writes
   them as `` `DECISION widen-areas <paths>` ``. A table row or prose does not count. So an owner item written as prose
   keeps the stop.
2. **Every line is `widen-areas`, with readable paths.** The paths end where the code span or bold mark closes, or else
   where the reason starts (`: `, ` - `, ` (`, `;`). Commas and spaces separate paths. After the paths, neither the rest
   of the line nor the entry's next lines may name another path or a second `DECISION`: such a line may ask for more
   than the runner can read. A word with a `/` or a file extension (`apps/web/src/x.ts`, `HOWTO.md`) counts as a path,
   unless it is a listed path or its file name. The entry's next lines run up to a blank line, a heading, the `REVIEW`
   line or the next `DECISION` line. After a blank line, an indented paragraph (a list item's own) still belongs to the
   entry.
3. **Every path is a test file of a fixed shape:** `tests/test_<name>.py` directly in the repo's `tests/` folder, or
   `<a>/<b>/test/<name>.test.ts` or `<a>/<b>/test/<name>.test.mjs` with exactly four segments. The `.test.ts` shape
   includes `*.synthetic.test.ts`. Four segments is the layout of every BLOOM test file. Only a plain repo-relative path
   counts: no glob, comma, space, absolute path, `..` or dot folder, and at most 200 characters.
4. **No `docs`, `scripts` or `.github` folder** appears anywhere in a path, whatever the file looks like.
5. **Same package.** A path's package is its first two folders (`apps/web`, `packages/chart`; `tests` for
   `tests/test_x.py`). It must be the package of at least one of the item's declared areas. A glob area counts by its literal folder.
6. **No money.** Neither the path nor the item's own areas match the P4 money paths (`P4_RE` in `bqlib/models.py`).
   Owner M10: the tests of money code count as money.
7. **A fix round is left** under `max_fix_rounds` (2), and git named the reviewed commit.
8. **The switch is on:** `auto_test_areas` is `true` in settings.json, or the key is missing.
9. **No overlap.** Each path the runner would add passes the scheduler's own overlap rule (`overlap_blocks`, as in
   `item_reason` for a continuation row): no open PR changes it, no running item declares it, and no manual claim in
   QUEUE.md holds it. Running items are the queue.tsv rows with a live status. The PR list is the one the scheduler reads
   (`open_prs`); while it is unknown, the stop stays. The check runs under the runner's lock right before the write, so two
   items cannot both add one file. Adding a path that the item's areas already hold changes nothing, so the runner does not
   check it again.

Anything else keeps the stop of before, word for word: `needs Charlie's decision on N item(s) (...); no fix round run`,
labelled `needs-owner-decision`. That covers another DECISION kind (gate, waiver, scope, money, protected, mainnet,
secrets), a review that mixes kinds, a widen line that names more than its paths, a test path in another package and any
non-test file. The reason goes to
`logs/runner.log` as `<id>: queue-55: review round N: the owner item(s) stay with Charlie, as before (<reason>)`.

## What the runner does

1. **queue.tsv.** Under the runner's lock it reads the row with `queue_row` and checks three things. The id is in queue.tsv
   exactly once (a held row is never rewritten). The line at the row's `_line` is that row. Its areas are still the ones the item
   started with. It then appends each path that no area holds yet to the areas column. No other byte of the file changes.
   First it copies queue.tsv to `queue.tsv.bak-<YYYYmmdd-HHMMSS>-auto-test-areas` (with `~1`, `~2` when that name exists),
   compares the copy and reads queue.tsv again. Then `write_rows` writes the file (a temp file and a rename), and the runner
   reads it back. Any difference stops the shortcut. A difference after the write also goes to the log as a WARNING for T3,
   and the backup stays.
2. **Commit-scope areas.** `sync_md()` republishes `state/commit-scope-areas.tsv` and CI's published copy, exactly as after
   any queue.tsv area change; the path of the published TSV does not change. If that step fails, the runner loop writes
   both files within one poll. Until then CI's commit-scope gate rejects the new test file: stricter, never weaker.
3. **Record.** One line goes to `logs/runner.log` and, with a time stamp, to `state/<id>/auto-decision`:
   `queue-55 auto-decision, review round N at <head>, fix round N+1 of 2 adds the tests: ...; added <paths> to its areas in
   queue.tsv (backup queue.tsv.bak-...), commit-scope areas republished`.
4. **Fix round.** The prompts are rebuilt with the new areas, and the fix round of that review runs on the same PR. Its
   status is `fix-N` with the note `queue-55: the runner decided the owner item(s) of the review: ...`, so the label stays
   `in-progress`. A runner note after the batch note tells the fix agent four things:
   - the paths are in scope now;
   - this round adds those tests, with the cases the review lists;
   - point 3 of the fix rules (leave owner items alone) does not apply to these lines;
   - in those files it adds or extends tests and never deletes, skips or loosens a check.

   When the review also has blocking or high findings, this is the same single fix round that fixes them. No extra round
   runs.
5. **Then as always.** A fresh review of the new head follows, with the new areas in its scope line. The PR gets
   `ready-to-merge` only when that review is clean at the PR head, CI is green and every other label rule passes. A later
   review can use the shortcut again while a fix round is left, but never past the cap.

**Restarts.** `fix-pending.json` keeps the decided paths (`auto_test_areas`), so a restart finishes that same fix round, note
included. A restart between the queue.tsv write and that record finds the paths in the row already. It writes nothing
again, and its auto-decision line says `queue.tsv unchanged`. The item stops for Charlie instead of running that round when
T3 took a path out of the row in between, or when the record cannot be read.

## Why nothing gets weaker

- No gate, review or CI rule changed. templates/review.md and templates/fix.md are unchanged, and reviewers still count
  these lines as owner items.
- The shortcut gives one answer, the one that is always yes, and only for test files in the item's own package folder. A test
  can only make a PR stricter, and the runner note forbids deleting, skipping or loosening a check.
- The fix-round cap holds. The shortcut never adds a fix round beyond `max_fix_rounds`.
- The overlap rule holds. A path joins the areas only when nothing has it that would hold a continuation row with it: no
  open PR, running item or manual claim.
- Unknown state fails closed. A refused path, an unreadable line or one that names more than its paths, a count that does
  not match, a file that changed or a git error each keep the stop of before.
- Money stays with Charlie: a P4 test path or a P4 item never qualifies.

## Undo

- **Switch it off:** set `"auto_test_areas": false` in settings.json. Settings are reloaded every loop, so no restart is
  needed. Every value other than `true` counts as off; only `true` or a missing key keeps it on. Switching off stops new
  decisions; a fix round already started for one still finishes.
- **One item:** the `state/<id>/auto-decision` line names the paths and the backup. Remove the paths from the item's areas
  column by hand. The backup shows the row as it was. Restoring the whole backup would also undo later queue.tsv edits.
  If the item's fix round is still running, its next review flags the test file as outside the areas.
- **The whole change:** revert the queue-55 commits.

## For T3

- templates/review.md ("Needs Charlie's decision") and rule 3 of templates/fix.md still say that only Charlie clears owner
  items. For test-file `widen-areas` lines the runner note now overrides rule 3. A later templates item can say so in the
  templates.
- `queue-49-implicit-areas.md` says the runner never widens an item's areas by itself. That stays true for AREAS-NEEDED
  lines; this note describes the only exception to it.
- `DEFAULT_SETTINGS` in `bqlib/settings.py` has no `auto_test_areas` key: that file is outside this item's areas. The
  code reads a missing key as on, and the tracked settings.json sets it to `true`.
