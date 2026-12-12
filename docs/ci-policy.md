# CI load policy (queue-30)

Sources: T3 decisions t239, t240, t247 and t248 of 12 Dec 2026 (DECISIONS.md). Code: the "CI load policy" section of
`bqueue.py`. Probes: `tests/test_ci_policy.py`.

BLOOM has 2 self-hosted runners. In the 6 hours before 03:10 on 12 Dec it had 55 workflow runs (21 CI), 9 CI runs queued
(the oldest 7 h), 3 heads with a dispatched full run next to the PR run, 5 superseded PR heads and 6 cancelled runs. Each
extra full run is 8 jobs of about 40-70 minutes. The runner therefore asks for at most one full run per reviewed head and
never adds load on its own.

The rules apply to PRs of the repos in `settings.ci_policy_repos` (default `["BLOOM"]`). Other repos keep the old label rule.

## Main must be green (t248)

**Every push to main must be fully green; a red main is a P0 fix-forward.**

- `hooks/main-watch.sh` (cron every 3 minutes, installed by T3) writes `MAIN-RED` in the queue home while the latest
  finished push run on BLOOM main of CI, Bark workflow verification or Bloom static quality is not green. A cancelled
  run that has a newer run is ignored.
- While `MAIN-RED` exists the runner gives no BLOOM PR `ready-to-merge`. The label is `in-progress` and the item note is
  "main is red". The runner also asks for no full CI (no `full-ci` label, no trunk-mode request, no `ci-full-needed`),
  and `runner.log` gets one line per hour.
- When the file first appears, the runner writes `reports/<date>/main-red-<sha>.md`, once per failing main commit. It
  holds the failing run URLs from `MAIN-RED` and the files changed by the merge that broke main (`git diff <sha>^1 <sha>`,
  read-only in the runner's checkout). `STATUS.md` shows a `P0: main red` line at the top.
- The runner does not queue the fix. T3 decides the areas and the model.
- When the file is gone, the next label sync (`label_resync_seconds`, 600 s) brings the label back and restores the
  earlier note. Nothing has to be done by hand.

## When full CI is requested (task 1, t247)

Full CI is requested only from the label step (`sync_merge_label`), and only when all of these hold:

- the item status is `done` (every reviewer clean);
- `state/<id>/reviewed-sha` equals the PR head (the reviews saw exactly this commit);
- no fix round is pending (`state/<id>/fix-pending.json` does not exist);
- `MAIN-RED` does not exist.

The head is recorded in `state/<id>/ci-full-sha`. A head that already has a request never gets another one.

An owner approval (`owner-approved`) without a clean review on the exact head does not request full CI. Such a PR waits
(`in-progress`, with a note) until T3 looks. Under plan A an ordinary PR needs no request, so it is not held.

## How it is requested: three modes

The mode comes from origin/main's `.github/workflows/ci.yml` in the runner's BLOOM checkout. The runner reads it with
`git show` after a fetch, at most every `ci_yml_refresh_s` (600 s).

| `ci.yml` on main contains | Mode | Request |
|---|---|---|
| `full-ci` (t247 plan A delta patch) | plan-a | the `full-ci` label, only for money, protected or gate PRs |
| `ready-to-merge` (t240 trunk-mode patch) | trunk | the runner's `ready-to-merge` step itself |
| neither, or unreadable | manual | `state/<id>/ci-full-needed` with the head and one log line: T3 dispatches once by hand |

The runner never calls `gh workflow run` in any mode.

### Plan A (t247)

- **Ordinary PR.** It needs `build (22)` and `gates (22)` green on the reviewed head (the light layout), plus the usual
  CI read: no failing check, owner waivers and the known trunk red lines as before. No full run is requested. The push
  to main after the merge is the full run on Node 22 and 24 with perf.
- **Money, protected-region or gate PR.** This means `money_item()` is true (it fails closed on unknown files), or the
  areas or changed files match `settings.fable_paths` or the gate and protected paths (`.github/`, `scripts/check-*`,
  `docs/audit/protected-changes*`; override with `settings.full_ci_paths`).
  - The runner adds `full-ci` once the reviews are clean on the exact head, once per head.
  - It waits until the light run on that head has finished. Adding the label starts a run in the same concurrency group,
    which would replace a light run that is still going (t239).
  - A red light run gets no full run; the usual CI read marks it `needs-attention`.
  - It needs 8/8 green (`build`, `unit`, `system`, `gates` on 22 and 24) before `ready-to-merge`. 7/8 means
    `in-progress`; a failed or cancelled job of the 8 means `needs-attention`.
  - If `full-ci` was already added at this head and someone removed it, the runner does not add it again: `in-progress`,
    T3 looks.
  - A label kept from an earlier head (someone else pushed) needs no new request: the push itself ran the full layout.
- `full-ci` (colour `5319E7`, "full CI before merge: money, protected or gate change") is in the runner's label table
  (`CI_LABELS`). It is created with the status labels (`bqueue labels`) but is not a status label: the label step never
  removes it as one.

### Trunk mode (until plan A is on main)

In Charlie's trunk-mode patch, two events start a full run on a PR: leaving draft (`ready_for_review`), and adding
`ready-to-merge` to a draft. A label added to a PR that is out of draft is a label-only run and takes no runner. So the
`ready-to-merge` step:

1. takes the PR out of draft first (this starts the one full run), then adds the label (a label-only run). In the other
   order the second full run would replace the first;
2. records `ci-full-sha`;
3. never sends the PR back to draft while the head is still `ci-full-sha`. While that run is pending the label is
   `in-progress`; a red run means `needs-attention`. Going back to draft and out again would be a second request.

### Before the runner pushes a new head

When the PR carries a full-CI request, the runner withdraws it before a new push, so the new head runs the light layout
and gets its own request once its reviews are clean. Under plan A it removes `full-ci`. In trunk mode it removes
`ready-to-merge` and puts the PR back to draft. Neither change starts a CI run (`unlabeled` and `converted_to_draft` are
not triggers). A push by someone else to a PR that still carries the label runs full CI, as the workflow decides.

## Reruns (task 3)

The runner's only rerun is the existing `gh run rerun <id> --failed`, for a check that failed in one run while its twin
passed in another. Before rerunning, the runner reads the run's head with `gh run view <id> --json headSha` (never
`gh api`):

- **Run on the current PR head:** rerun once per run id (`state/<id>/ci-rerun-<run id>`).
- **Run on another head (superseded):** never rerun. The reason goes into `ci-rerun-<run id>` and one log line.
- **Head unreadable:** no rerun now, and the CI result counts as not finished. The next label sync tries again.

## Fix rounds and merge-main pushes (task 4)

- **One fix round per review round.** The runner already joins the findings of every reviewer of a round into one fix
  prompt. The prompt now says so (`FIX_BATCH_NOTE`): address every blocking and high finding of every reviewer in that
  one round and one push. It also says not to merge the trunk unless the PR is conflicting.
- **Merge-main pushes.** A push whose new commits only merge `origin/<base>` (no commit of its own) is not pushed while
  a full CI run is in progress on the PR's current head, unless the PR is conflicting (`mergeStateStatus` `DIRTY`).
  - A full run here means a CI run on that head that is still going and was asked for by the runner (`ci-full-sha`),
    dispatched, or started by a push.
  - The merge stays in the worktree. The item ends `done-blocked` with the reason in `state/<id>/merge-main-held`, and
    T3 pushes after the run ends.
  - A push that also carries real fix commits always goes out.

## Never cancel (task 5, t239)

The runner never cancels a workflow run and never dispatches one. `sh()` refuses these without running gh:

- `gh run cancel` and `gh workflow run`, also behind `-R` or `--repo`;
- `gh api` calls on `/actions/runs/<id>/cancel`, `/force-cancel` and `/actions/workflows/<wf>/dispatches`.

The refusal is logged. "Bark workflow verification" is never cancelled by the runner, like every other workflow.

## `bqueue ci-load` (task 6)

```
bqueue ci-load [--hours 6] [--repo BLOOM] [--write] [--limit 400] [--max-views 150]
```

It reads only `gh run list`, `gh run view <id> --json jobs` (job start times) and `gh pr list` (current and final PR
heads, merged PRs, labels); never `gh api`. It prints:

- runs per hour in the window (all workflows, and CI);
- runs queued and in progress now, and the age of the oldest queued run;
- duplicate runs: same head and workflow, more than one run that took a runner. Label-only runs, where every job
  skipped, are counted apart;
- superseded-head runs: runs on a PR branch whose SHA is not the PR's current (or, once merged, final) head, and how
  many of them still hold a place in the queue;
- the average queue wait: the first job's start minus the run's creation, over the runs that started a job;
- full-ci runs per merged PR: for each PR merged in the window, its full CI runs (8 jobs, or a Node 24 job, ran), its
  CI runs in total, and the full runs on the merged head.

With `--write` it also writes `reports/<date>/ci-load.md`. Queued runs are not viewed (they have no job times yet).

## What stays unverified

- The fake-gh probes check what the runner sends. They do not check how GitHub reacts: the trunk-mode event order
  (`ready_for_review` then a label-only run), the concurrency groups, and `gh pr checks` showing the `workflow` field
  come from the BLOOM patches and gh's documentation, not from a live run.
- Mode detection is by string (`full-ci` or `ready-to-merge` in main's `ci.yml`). A ci.yml that names either string for
  another reason would switch the mode.
- `bqueue ci-load` decides "full run" from job names and counts, and only within the runs that `--limit` reads.
