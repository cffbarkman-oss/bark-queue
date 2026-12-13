# Shared PR: the label comes from the row that last worked on it (queue-42)

Sources: T3, 12-13 Dec 2026 (BLOOM #104, #112, #113: `needs-owner-decision` came back on every label resync, seen
20:04-20:49 and 22:20-23:22 CET on 12 Dec; T3 moved the continuation rows to the end of queue.tsv by hand three times, t277
and later). Code: `bqlib/models.py` (`label_key`, `label_owners`, the owner check in `sync_merge_label`), `bqlib/status.py`
(`resync_labels`), `bqlib/cli.py` (`cmd_labels`). Probes: `tests/test_shared_pr_label.py`.

## Why

Several queue rows can name one PR: a continuation (`test-curve-01b-protected-row` on BLOOM #104) adopts its original's PR,
and a `rev-fable-<id>` row adopts the PR of `<id>`. The rule "only the latest item labels a shared PR" (audit 2026-12-09)
took the latest row **in file order**. A continuation filed above its original lost to the original, which was done-blocked
with an old owner note, so every resync (about every 600 s) put `needs-owner-decision` back while the continuation was
running or done with clean reviews. And every status change of any row synced the label, owner or not.

## The rule now

The **label owner** of a PR, among the queue.tsv rows that name it (`state/<id>/pr`), is the row that most recently worked
on it:

1. The time of a row is the newest mtime of `state/<id>/start` and `state/<id>/end` (written by the runner at the start and
   the end of each run). The files hold minutes only; the mtime orders two rows of the same minute.
2. A row with neither file never started (queued, or only claimed) and is older than any row that has.
3. A tie goes to the later row in file order: the rule from before, so a PR named by one row, or by rows that never ran,
   behaves as before.

A status change alone (T3's `bqueue setstatus`, `bqueue secret-clear`, the merged-PR step) writes neither file, so it never
makes a row the newest: it is not work on the PR.

Where it is used:

- **Label resync** (`resync_labels`, every `label_resync_seconds`): only the owner is synced, and only once it has ended
  (`done` / `done-blocked`), as before. While the owner runs, nothing is resynced; its own status changes keep the label
  (`in-progress`).
- **`bqueue labels`**: syncs the owner of each PR only.
- **`sync_merge_label`** (called by every status change and at the end of a phase): returns `None` without touching the PR
  when another queue row worked on that PR more recently. The log says so once per pair of rows
  (`<id>: merge-label: <owner> worked on <url> more recently and owns its label; label left alone (queue-42)`). On a tie
  (both never started, or the same mtime) the row syncs as before; only the resync and `bqueue labels` need one owner.
  A PR no queue.tsv row names (a held row) is synced as before.

## What T3 no longer does

Moving a continuation row to the end of queue.tsv to win the label is not needed: once the continuation has started, it
owns the PR wherever it sits. To give the label back to the original, run the original again (a retry writes a new
`start`); deleting the continuation's `state/<id>/start` and `end` also makes it count as never started.
