# Full-CI read: a redundant run can be cancelled once the head passed 8/8 (queue-44b)

Sources: T3, 13 Dec 2026 (t285: seven `workflow_dispatch` full runs, one each on BLOOM #162, #163, #165, #166, #167, #168
and #169, started by hand on heads that already had a passing 8/8 run, holding about 30 queued jobs). Replaces
queue-44-ci-read-cancelled-newer. Code: `bqlib/github.py` (`ci_run_cancel_only`, `ci_run_full_pass`, `ci_full_run_state`).
Probes: `tests/test_ci_cancelled_newer.py`, `tests/test_ci_cancelled_twin.py` (two probes flipped to `pass`),
`tests/test_ci_policy.py`. Policy text: `docs/ci-policy.md`, "Reading the full run".

## What was wrong

`ci_full_run_state` reads the newest CI run on the head. A newest run that was cancelled counted as failed, so cancelling a
redundant run put its PR back to `needs-attention`, even though an earlier run on the same head had passed 8/8.

## The rule now

The run about to be read is skipped when both hold:

- it is cancelled and none of its jobs failed or timed out (every job is success, cancelled, skipped or has no conclusion;
  any other conclusion counts as failed);
- a run on the same head sha with a strictly earlier `createdAt`, inside the usual filter (created at or after
  `ci-full-at`, or any run when it is `any`; not skipped; among the six runs the read reaches), has all 8 jobs completed,
  successful and really run (not a light run's idle legs);
- no cancelled run with a failed or timed-out job sits between the two: such a run would be skipped later (a cancelled
  run below the newest is never read), so it ends the search and the newer cancelled run is read as before.

The runs after it are then read as usual. Unchanged: a cancelled run with a failed job, or with no earlier pass, is read as
before (`needs-attention`); a newer run that really failed, or is queued or in progress, is the one read; a pass on another
head sha, or created before `ci-full-at`, is never used; the queue-43 same-second rule is unchanged, and a same-second tie
is not "earlier" (a cancelled run that ran steps, tied with the pass and listed first, still counts as cancelled).

## What T3 does

Cancelling a redundant run on a head that already has a passing 8/8 run is safe for the runner: the PR keeps
`ready-to-merge`. Check the passing run first (`gh run list --commit <head>`: completed, success, 8/8 jobs that ran).
Never cancel the only full run of a head that will be merged (`merge-pattern.md`). PRs already at `needs-attention`
because of such a cancel move at the next label resync of their label owner, or at once with `bqueue labels`.
