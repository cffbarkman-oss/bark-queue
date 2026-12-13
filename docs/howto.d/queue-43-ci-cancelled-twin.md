# Full-CI read: an empty cancelled twin no longer holds the PR (queue-43)

Sources: T3, 13 Dec 2026 (t285: BLOOM #162, #163, #165, #166, #167, #168 and #169 at `needs-attention` with "full CI on
<head> is not 8/8: build (22), ... failed or cancelled"). Code: `bqlib/github.py` (`ci_run_ran_nothing`,
`ci_full_run_state`). Probes: `tests/test_ci_cancelled_twin.py`. Policy text: `docs/ci-policy.md`, "Reading the full run".

## What happened

Each of those heads had two CI runs created in the same second: a full run with all 8 jobs really run and green, and a twin
cancelled before any step (0 steps in every job). `ci_full_run_state` sorts the runs newest first and reads the first one;
the t265 L1 rule skips a cancelled run only when it is not first. When the tie put the twin first, its 8 cancelled jobs
counted as failures.

## The rule now

A cancelled run in which no step of any job ran (no step list, or only skipped steps or steps with no conclusion; GitHub's
`Set up job` counts as a step that ran) is skipped when another run on the same head, with the same `createdAt`, was not
cancelled. The next run is read as usual, so the PR gets `ready-to-merge` at 8/8 of jobs that really ran.

Unchanged: a newer run is the one read (a real failure, or a cancel after its steps started, still gives
`needs-attention`); a tie of empty cancelled runs only is read as before; label-only runs are ignored; a light run's idle
legs are pending, never a pass.

## What T3 does

Nothing for new heads. `ci_full_run_state` keeps no cache: it lists and reads the runs at every label sync. A PR held
before this change moves at the next label resync of its label owner (queue-42; only an ended row is resynced), or at once
with `bqueue labels`.
