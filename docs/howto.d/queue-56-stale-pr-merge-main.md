# queue-56: a PR whose full CI failed only on stale registers gets one main merge (T3, 16 Dec 2026)

Owner decision: T3, 16 Dec 2026 14:25, under Charlie's t261u: fix workflow glitches without weakening a gate.

## Before

BLOOM main can carry stale aggregate registers until a refresh PR lands (BLOOM #283 fragments). While it does, every PR
branched from that main fails its full CI on gates (22)/(24) with only the aggregate staleness forms. The runner marked such a
PR needs-attention ("full CI ... is not full"), and T3 merged main into the branch by hand after the refresh PR landed. BLOOM
#308 was the clearest case in point: full run 49797953425 failed index, selftest and unit tests only; a plain merge of main fixed it.

## After

`stale_merge_gate` in `bqlib/models.py` sits on the full-CI answer of `ci_policy_gate` (each `ci_full_gate` call). It changes
nothing unless all of these hold:

- the answer is needs-attention, the PR is a BLOOM PR on the trunk, and `ci_request_ok` holds (clean reviews on this exact
  head, status done, no fix round pending);
- the run that `ci_full_run_state` read at the head is finished and has failed;
- `hooks/regstale.py` calls that run `stale-only`. The runner loads the hook from its own checkout and makes the same two
  read-only `gh run view` calls as `python3 -I hooks/regstale.py <slug> <run>`. It then calls the same `verdict()` function.
  For a run in BLOOM's PR mode, `verdict()` also reads the PR's own diff with read-only gh calls (see "PR mode" below). A gh
  error, an unreadable job list or a classifier error counts as `unknown`.

Anything else (`not`, `unknown`, an unreviewed head, another repo) returns ci_full_gate's answer and its note unchanged.

For a stale-only run the label stays needs-attention whatever happens. The note keeps the full-CI failure and adds one of
these:

1. **Wait.** While either `MAIN-RED` or `REGISTERS-STALE` exists, the refresh PR has not landed yet. The runner does nothing in git
   and logs one line per reason, not one per loop. It also waits while another unfinished item works in the same worktree,
   while another full CI run is still going on the head (`full_ci_in_progress`), or when `git fetch` fails.
2. **Merge once.** In the item's worktree (`state/<id>/wt-started`, `state/<id>/branch`) the runner checks the checkout. The
   branch must be checked out, the tree clean (no untracked files either), and both HEAD and `origin/<branch>` must be the
   reviewed head. origin/main must not already be in the branch. Then it runs
   `git merge --no-ff --no-commit origin/main`. It aborts the merge (`git merge --abort`) when the merge conflicts, changes no
   file, or changes anything under `.github/`. Otherwise it commits with git's own merge message. It checks that the commit's
   parents are exactly the reviewed head and origin/main. Then it withdraws the full-CI request as `push()` does
   (`ci_withdraw_before_push`), pushes without force, and logs one line. If the push fails, the worktree is moved back to
   the reviewed head (`git reset --keep`).
3. **Refused.** Any of those checks failing is a refusal: nothing is pushed, the reason goes into the note and the log, and
   T3 merges main by hand as before.

The runner lists the changed files with `git diff --cached --name-only --no-renames -z HEAD`. A file moved out of `.github/`
is listed by its old path as well, and a non-ASCII path comes raw instead of C-quoted. If that list cannot be read (a file
name that is not UTF-8), the merge is refused as well.

Only the runner process merges. A label sync from another process, such as `bqueue labels` or `bqueue secret-clear` through
setstatus, keeps needs-attention and says the merge waits for the runner. This matches the CI dispatch and the later-gates
run, which also check `_IS_RUNNER`.

After a failed push the full-ci label is already gone, since the runner withdraws the request before it pushes.
`ci_policy_gate` then reads the recorded answer at that head instead of its rule for a missing label (in-progress, "the label
is gone"). So the label stays needs-attention with the same note, and no second PR comment is posted. Any other full-CI answer
at that head keeps the old in-progress hold and never turns ready-to-merge.

`state/<id>/stale-merge-main` holds `<reviewed head> <note>`. It is written before the merge starts and again with the outcome,
so a head gets at most one automatic main merge, even after a crash part-way. `state/<id>/stale-merge-main-verdict` caches a
finished run's verdict, keyed by run id and a fingerprint of its jobs, so a re-run of the failed jobs is classified again.

## PR mode (queue-56b, T3 17 Dec 2026)

A PR's full run checks the registers in BLOOM's PR mode. Its index gate prints `package index failed (pr mode):`, and each
stale aggregate gets one "this pull request changes a generated part ... stay as on <base>" line. Until queue-56b the hook
read only main-mode lines, so it never called a real PR run stale-only, and this merge never ran. Now a PR-mode run is
stale-only only when all three of these hold:

- each PR-mode line has BLOOM's exact form and all name one base, and the run never mixes the modes;
- it is a pull_request run, with exactly one open PR on main at the run's head;
- that PR's own diff (`gh pr diff`) leaves all five aggregates alone, by old path and by new path. A PR that changed them
  itself would keep failing after a main merge.

Anything unclear is `not`. A gh error during this lookup is `unknown`: nothing is cached, and the next loop asks again.
`queue-56b-regstale-pr-mode.md` has the details, the real runs that it was probed on, and what stays unverified.

## Why no gate is weaker

The merge only refreshes the branch. It is a new head that nobody reviewed, so on the next loop `sync_merge_label`'s
reviewed-sha rule holds the label at needs-attention ("new commits since the last review"). That is the existing head-moved
path. The full-CI request needs `ci_request_ok` on the new head, which in turn needs a clean review of that exact commit. Its full
run is a fresh one: the old head's request was withdrawn before the push, and `ci-full-sha` stays at that old head.
Nothing is promoted on the old run. `reviewed-sha`, `ci-full-sha` and `pushed-sha` are not touched. The required checks,
review rules, full-CI rules and the merge pattern are unchanged.

## Tests

`python3 -I tests/test_stale_pr_merge_main.py` runs with real git (a bare origin, a seed clone, the item's worktree) and a fake
gh. The probes cover:

- a merge pushed with the right two parents, then the new head held for review;
- a second call on the same head that does nothing;
- a non-stale failure that keeps the exact note, with the verdict cached and read again after a job re-run;
- a conflict, REGISTERS-STALE and MAIN-RED waits, and a `.github/` change;
- a rename out of `.github/`, a non-ASCII name under it, and a name that is not UTF-8;
- a dirty worktree, an unknown verdict, an unreviewed head, another repo, and main already in the branch;
- a full run still going, a failed push and the loop after it, and the wrong branch checked out;
- a label sync from a process that is not the runner.

Probe (9) covers BLOOM's PR-mode form and the PR lookup (queue-56b). In every probe, the failed full run is run
49797953425's real check-all output in PR mode.

`tests/test_bqueue.py` runs the file too.

## Not covered

- The merge commit uses git's default message. If BLOOM's commit-scope gate ever rejects merge commits, the new full run
  shows it as it shows any other failure.
- A PR on a base other than the trunk, or in another repo, is left to T3 as before.
