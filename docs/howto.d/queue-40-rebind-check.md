# queue-40: `bqueue rebind <id>` keeps the review binding when only main was merged in

Sources: rev-fable-mig-14 L4 (`reports/2026-12-10/rev-fable-mig-14-1473daf8.md`, line 84) and rev-bq-08 L4
(`reports/2026-12-10/rev-bq-08-pr1-after-pr3.md`, line 84), both found on 10 Dec. The hand rebinds it replaces: DECISIONS t230b and t230c (bark-queue
#5) and t213-2 (#14). Code: `bqlib/models.py` (`rebind`, `rebind_checks`, and the note in `sync_merge_label`), `bqlib/cli.py`
(`cmd_rebind`) and `bqlib/state.py` (`history_stamp`). Probes: `tests/test_rebind.py`.

## Why

The green label is bound to the commit the last clean review saw. The files are `state/<id>/reviewed-sha` and
`state/<id>/ready-sha` (bq1-002). A money PR also needs `fable-reviewed-sha` at the head (M10, bq7-005). When T3 merges main
into a PR branch after its review, the head moves. So the PR goes to `needs-attention`. Until now T3 moved those files by hand, on a
note that said "PR diff checked unchanged". The runner did not check that itself.

## The command

```
bqueue rebind <id>              # dry run: prints each check; changes nothing in state/
bqueue rebind <id> --apply      # the same checks; if all pass, moves the binding
bqueue rebind <id> --apply --by "T3 executor"   # who is logged (default: the login)
```

R is `state/<id>/reviewed-sha`. H is the PR head as GitHub reports it (`gh pr view`, read-only). Main is `origin/<base>`, fetched
into the agent clone the way the queue-39 trial merge fetches it. The four checks run in order. The first failure stops
them:

| Check | Passes when |
|---|---|
| `ancestry` | R is in H, and H has a commit that neither R nor main has |
| `merges-only` | each such commit is a two-parent merge: first parent R (or an earlier such merge), second parent on main |
| `no-hand-edits` | each merge's tree is exactly git's own clean merge of its parents (`git merge-tree --write-tree`) |
| `pr-diff-unchanged` | `git diff <merge-base main R> R` and `git diff <merge-base main H> H` match byte for byte (full blob ids, binary patches, no renames) |

A refusal also comes before any git check when the item is still running or has no PR at all. The same holds when `reviewed-sha` is
missing or `dirty:`, or when `ready-sha` is bound to another commit. A PR that is not open, targets another base or cannot be
read is refused too. Only a `done` or `done-blocked` item is rebound. An item whose note waits on Charlie's decision is refused,
so that a rebind never drops the owner hold (bq1-001). On a PR that several rows share, run it on the row that owns the label (queue-42):
the row that worked on the PR last. Otherwise the command refuses and names that row.

With `--apply`, when all checks pass:

- `reviewed-sha` moves to H, and so does `ready-sha` when it was set. `fable-reviewed-sha` moves only when it was at R. On
  any other queue row of the same PR (a `rev-fable-<id>` row), `fable-reviewed-sha` moves only when it was at R.
- The old values go to `state/<id>/history/<stamp>.rebind` as JSON. The record holds who ran it, when, R, H, main and each check's
  result. A line is added to `state/<id>/history/rebinds.log`, and `logs/runner.log` gets one `rebind by` line.
- The item's note says the binding moved. It replaces the label step's "new commits" note for H. Any other note, such as a
  done-blocked reason, stays put, with the rebind sentence after it. `bqueue labels` then syncs the label at once. CI on H still decides it.
- `pushed-sha` is not touched. It records the runner's own last push, not a review.

## What T3 does

- When the note reads "new commits since the last review" and the only new commit is T3's merge of main, T3 runs
  `bqueue rebind <id>`. If it passes, T3 runs it again with `--apply`. Then T3 runs `bqueue labels`.
- **Recovery for the M10 hold (rev-bq-08 L4):** after a pure main merge, deleting `reviewed-sha` and `ready-sha` does not clear
  the P4/M10 hold, because `fable-reviewed-sha` still names the old head. Run `bqueue rebind --apply` instead, on the row the
  needs-attention note names (after a rev-fable run that is `rev-fable-<id>`, which owns the label). It moves that row's binding and also
  `fable-reviewed-sha` on every row of the PR whose Fable-seat review saw R. If the Fable-seat review saw an
  older commit, the rebind leaves that file alone and says so. Then queue `rev-fable-<id>` for the head.
- When a check fails, the command prints which one and changes nothing. Then T3 queues a fresh review of the head. The hand recipe
  in HOWTO.md "Review binding" still covers a hand fix that T3 has re-checked.

## Deliberately strict

- A PR file that main also changed fails `pr-diff-unchanged`, even when the two edits merge cleanly. The diff context and
  the blob ids differ, so the text that merges is not the text the review read. Such a PR gets a fresh review.
- A merge the other way round fails `merges-only`: main checked out, with the PR branch merged into it. So does an octopus
  merge, and so do more than 50 commits after R.
- The command reads git in the agent clone. Rows that are running at the same time are not locked out: the runner process
  is separate. So the command refuses an item that has not ended. It reads the binding again just before it writes. It
  refuses if the binding changed.
