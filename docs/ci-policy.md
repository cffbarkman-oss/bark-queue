# CI load policy (queue-30)

Sources: T3 decisions t239, t240, t247 and t248 of 12 Dec 2026 (DECISIONS.md). Code: the "CI load policy" section of
`bqlib/github.py` (with `ci_policy_gate` in `bqlib/models.py`). Probes: `tests/test_ci_policy.py`.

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
- queue-51 (Charlie t253u, 16 Dec 2026, T3 decision under delegation): after BLOOM #283 a merge that adds tests leaves the
  five aggregate registers stale until a `ci(docs-registers-refresh)` PR lands. main-watch writes `REGISTERS-STALE`
  (STATUS.md shows it) instead of `MAIN-RED` only when CI is main's only red workflow and `hooks/registers-stale.sh` verified
  both of these for that exact sha:
  - **CI run** (`hooks/regstale.py`, queue-51b/51c): only `gates (22)`/`(24)` (and `CI result`) failed. In each gates job,
    `Run npm run check` is the only failed step and every other non-`Post` step passed. check-all's final `failed:` line
    names only `index` (required), `counts`, `map`, `selftest` and `unit tests`, and each of these fails only in its
    aggregate staleness form. For `index`, `counts` and `map` that means only aggregate-register problems. For `selftest`
    it means the real tree fails only index/map/counts, every mutation is caught and the summary is `1 check(s)`. For
    `unit tests` it means npm's pretest `index.mjs --check` stopped the tests with only aggregate problems. The log may
    hold no other lines except the runner's step echo, npm's `> … check` lines and the runner's final
    `##[error]Process completed with exit code N.`
  - **Local proof** (the authority): the commit is on origin/main. In a private checkout the refresh changes only the five
    aggregates. Then these pass: `index.mjs --check --mode=main`, `counts.mjs --check --mode=main`, `map-check.mjs`,
    `npm run build`, `node scripts/selftest.mjs` and `npm test`. Every step must fit in `REGSTALE_BUDGET_S` (1740 s); a
    time-out is a cached `not`. All BLOOM code (`npm ci`, the node scripts, build, tests) runs under `env -i` with only
    PATH, LANG, TZ, `CI=1` and a throwaway HOME, so the queue's gh config and tokens are not in its environment. This is
    not a sandbox: BLOOM code still runs as the queue user. `npm test` runs on the host's single Node version (CI's gates
    use 22 and 24).
  - **Precomputed proof** (queue-52, T3 16 Dec 2026 under Charlie's delegation): main-watch starts the local proof early,
    as `registers-stale.sh --prove T`. It does so only when CI on origin/main's tip T is still queued or running, T has no
    `.proof` or `.verdict`, no registers-stale run holds the lock, and T's first-parent diff touches `docs/registers.d/`.
    The proof runs the same steps under the same environment, budget, time-outs and lock, and writes
    `registers-stale/T.proof`. After CI fails, the verification still runs `hooks/regstale.py` first and still checks that
    T is on origin/main. It takes stale-only from the proof only if line 1 is `proof-ok T script=<sha256 of the running
    registers-stale.sh> changed=<a non-empty subset of the five aggregates>` and line 2's `took` (+2 s) fits in its
    remaining budget. Any other proof runs the full local proof (`proof-not`, `proof-current`, another sha or hash, or
    unreadable). main-watch starts nothing and logs nothing while the lock is held.

  No verdict yet, any other failure, or staleness older than 6 hours is `MAIN-RED` as before. See
  docs/howto.d/queue-51-registers-stale.md, docs/howto.d/queue-51b-registers-stale-selftest.md and
  docs/howto.d/queue-52-regstale-precompute.md.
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

An owner approval (`owner-approved`) or T3's `cleared` note without a clean review on the exact head does not request
full CI. Under plan A an ordinary PR needs no request, so it is not held. A PR that needs a request waits at `in-progress`.
Its note gives the real reason: the approval or `cleared` note (kept), and why there is no request (the last clean review
saw another commit, a fix round is pending, or the item is not `done`). The note also gives the T3 step for the mode:

- **plan-a:** add the `full-ci` label by hand once the light run on the head has finished. The runner records the label
  as the request at that head (`ci-full-at` is `any`) and gives `ready-to-merge` only at 8/8.
- **trunk:** write the full head SHA into `state/<id>/ci-full-sha` and the UTC time into `state/<id>/ci-full-at` (or
  `any` if the PR is already out of draft). Then take the PR out of draft, which starts the one full run. `ready-to-merge`
  follows at 8/8 of that run.
- **manual:** nothing to do for the request. T3 dispatches ci.yml once by hand, as for every PR in manual mode.

## How it is requested: three modes (plus two-tier, t296)

The mode comes from origin/main's `.github/workflows/ci.yml` in the runner's BLOOM checkout. The runner reads it with
`git show` of the local `origin/main` ref, at most every `ci_yml_refresh_s` (600 s). It fetches first, but that is best
effort: if the fetch fails or times out, `git show` still runs on the last fetched main.

| `ci.yml` on main contains | Mode | Request |
|---|---|---|
| the marker line `bark-ci-tiers: v1` (BLOOM ci-07, t296; checked first) | two-tier | as plan-a; only the CI read differs ("Two-tier CI (t296)" below) |
| `full-ci` (t247 plan A delta patch) | plan-a | the `full-ci` label, only for money, protected or gate PRs |
| `ready-to-merge` (t240 trunk-mode patch) | trunk | the runner's `ready-to-merge` step itself |
| neither | manual | `state/<id>/ci-full-needed` with the head and one log line: T3 dispatches once by hand |

**An unreadable `ci.yml` never downgrades the mode.** A failed read is not cached, so the next call tries again. Until a
read works, the runner keeps the last mode it read, in memory and in `state/ci-mode-<repo>` (so a runner restart keeps it
too). A failed read therefore never turns plan-a or trunk into manual, where a light run's idle legs could give a
requested PR `ready-to-merge` (t252 M1). Only when no read has ever worked is the mode `unknown`:

- a PR the runner already requested is held at `in-progress`, with a note asking T3 to check the runner's checkout;
- a PR with no runner request gets none, and the usual CI read decides, as in manual mode;
- before a push, a request on record is withdrawn both ways: `full-ci` and `ready-to-merge` are removed and the PR goes back
  to draft. None of these is a CI trigger.

The runner never calls `gh workflow run` in any mode, with one exception: under plan A, one dispatch of `ci.yml` per head on a
full-ci PR whose own ci.yml has no `labeled` trigger (queue-30e, below).

A request record is tied to its mode. In plan-a and trunk mode, only a request the runner made itself counts
(`ci-full-sha` together with `ci-full-at`). A manual-mode record (`ci-full-sha` and `ci-full-needed`, no `ci-full-at`:
the runner started nothing) does not. So when the plan-A or trunk-mode patch lands, a PR whose reviews were already clean
gets its `full-ci` label or its trunk-mode request at the same head. It is not held as "requested once". The runner's
own request clears `ci-full-needed`.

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
  - It needs 8/8 green (`build`, `unit`, `system`, `gates` on 22 and 24) before `ready-to-merge`, read from the run the
    label started (see "Reading the full run" below). 7/8 means `in-progress`; a failed or cancelled job of the 8 means
    `needs-attention`.
  - If `full-ci` was already added at this head and someone removed it, the runner does not add it again: `in-progress`,
    T3 looks.
  - A label kept from an earlier head (someone else pushed) needs no new request: the push itself ran the full layout.
    Any CI run on the head may then count (`ci-full-at` is `any`), but only jobs that really ran.
- `full-ci` (colour `5319E7`, "full CI before merge: money, protected or gate change") is in the runner's label table
  (`CI_LABELS`). It is created with the status labels (`bqueue labels`) but is not a status label: the label step never
  removes it as one.

### Trunk mode (until plan A is on main)

In Charlie's trunk-mode patch, two events start a full run on a PR: leaving draft (`ready_for_review`), and adding
`ready-to-merge` to a draft. A label added to a PR that is out of draft is a label-only run and takes no runner. So the
`ready-to-merge` step, once the reviews are clean on the head and the light run is green:

1. takes the PR out of draft (this starts the one full run). It never adds `ready-to-merge` while the PR is a draft
   (t252 H1): that would start a second full run in the same group, which cancels the first (t239);
2. records `ci-full-sha` and `ci-full-at` (the request time), and sets the label to `in-progress`, not `ready-to-merge`:
   the CI read so far was the light run (t252 M1);
3. on later label syncs, gives `ready-to-merge` only when that full run is 8/8 (see "Reading the full run"). While it is
   pending the label is `in-progress`; a red run means `needs-attention`. The label is then added to a PR out of draft,
   which is a label-only run;
4. never sends the PR back to draft while the head is still `ci-full-sha`. Going back to draft and out again would be a
   second request.

A PR that was already requested at this head and is back in draft (by hand, or after a withdraw whose push failed) is
not taken out of draft again, even at 8/8. Leaving draft would start a second full run on the same head, and so would
`ready-to-merge` added to a draft. The label stays `in-progress`, with a note for T3. If T3 accepts a second run, T3 takes
the PR out of draft by hand, and `ready-to-merge` follows 8/8 of the newest run. Under plan A and in manual mode neither
event starts a run, so there `gh pr ready` still runs before the label edit.

A PR that is already out of draft (by hand) is not touched: a head out of draft always ran full, so any CI run on the head
may count (`ci-full-at` is `any`).

### Reading the full run (t252 M1)

`ci_full_run_state` reads the 8 jobs from the run itself, never from `gh pr checks` and never from the CI answer cached
before the request:

- `gh run list --commit <head>` gives the CI runs on the head. Only runs created at or after `ci-full-at` count. The time
  is taken 60 s before the request, against clock skew. The head's light run was created long before, since it had
  finished. A label-only run (conclusion `skipped`, bare job names) never counts.
- `gh run view <id> --json jobs` gives the jobs of the newest such run that carries the real job names.
- A job counts as passed only if it succeeded and one of its own steps succeeded (not `Set up job`, `Complete job` or a
  `Post ...` step). A light run's six idle legs skip every step and still report success under the real names; they count
  as pending, never as passes.
- No such run yet (the minutes after the request), a run or job still going: `in-progress`. A failed, cancelled or
  skipped job, or one missing from a finished run: `needs-attention`.
- A cancelled twin that ran nothing is not the run to read (queue-43, T3 t285). GitHub can create two runs on a head in
  the same second and cancel one before any step starts (BLOOM #162-#169). The runs are sorted by `createdAt`, so the tie
  kept gh's list order, and the empty twin was read when it came first. Now a cancelled run in which no step of any job
  ran (no steps, or only skipped steps) is skipped when another run on the head with the same `createdAt` was not
  cancelled, and that run is read as usual. A newer run is still the one read: its real failure, or a cancel after its
  steps had started, still means `needs-attention`. A tie of empty cancelled runs only is read as before, and a light
  run's idle legs never count as passes.
- A newer run cancelled without a failure does not undo an earlier pass (queue-44b, T3 t285). When the run about to be
  read is cancelled and none of its jobs failed or timed out (every job is success, cancelled, skipped or has no
  conclusion), and a run on the same head with a strictly earlier `createdAt` (same filter: created at or after
  `ci-full-at`, not skipped, one of the six runs the read reaches) has all 8 jobs completed, successful and really run,
  the cancelled run is skipped and the runs after it are read as usual. So cancelling a redundant run (for example a
  hand-started `workflow_dispatch` full run) on a head that already has a passing 8/8 run is safe for the runner: the PR
  keeps `ready-to-merge`. A cancelled run with a failed or timed-out job, or with no earlier pass, still means
  `needs-attention`, also when it sits under a clean cancel (a cancelled run with a failed job between the newer cancel
  and the pass ends the search); a newer run that really failed, is queued or is still going is still the one read; a pass on another
  head sha is never used; a same-second tie is not "earlier" (the queue-43 rule above decides it). Never cancel the only
  full run of a head that will be merged (`merge-pattern.md`).
- The CI cache key (`ci-<head>`) gets a `-full-<request time>` suffix once the head has a runner request, so the usual
  CI read after 8/8 is a fresh `gh pr checks` and not the light-run answer.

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
  - A full run here means a CI run on that head that is still going and was asked for by the runner itself
    (`ci-full-sha` with `ci-full-at`; a manual-mode record started no run), dispatched, or started by a push.
  - The merge commit stays unpushed in the worktree and nothing pushes it by itself. The item ends `done-blocked` with the
    reason in `state/<id>/merge-main-held`. After the run ends, T3 pushes it or runs `bqueue retry <id>`.
  - A push that also carries real fix commits always goes out.

## Never cancel (task 5, t239)

The runner never cancels a workflow run. Apart from the one queue-30e dispatch below, it never dispatches one either. `sh()`
refuses these without running gh:

- `gh run cancel` and `gh workflow run`, also behind `-R` or `--repo`;
- `gh api` calls on `/actions/runs/<id>/cancel`, `/force-cancel` and `/actions/workflows/<wf>/dispatches`.

The refusal is logged. The only exception (queue-30e) needs two things together: the caller passes `sh(..., ci_dispatch=True)`,
which only `ci_dispatch_full_once` does, and the command is exactly `gh workflow run ci.yml -R <owner/repo> --ref <branch>`
(`gh_dispatch_ok`). The branch must be a plain name: not `main`, `master`, `trunk`, `integration*` or the trunk of any repo
in `repos.json`, with no `refs/` prefix, leading dash or `..`. Inputs (`-f`), another workflow, a missing `--ref`, a `-R`
before the subcommand, `gh api .../dispatches` and every cancel form stay refused, with or without the flag. An allowed
dispatch is logged (`allowed: gh workflow run ci.yml ...`). Agents still cannot dispatch: their `gh` shim refuses
`gh workflow run` (queue-08). "Bark workflow verification" is never cancelled by the runner, like every other workflow.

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
- full-ci runs per merged PR: for each PR merged in the window, its full CI runs, its CI runs in total, and the full runs
  on the merged head. A run is full when 8 jobs really ran, or one Node 24 job really ran. "Really ran" is the same test
  as in "Reading the full run" (`ci_job_really_ran`): a light run's idle legs report success with every step skipped, so
  a light run never counts as full.

With `--write` it also writes `reports/<date>/ci-load.md`. Queued runs are not viewed (they have no job times yet).

## What stays unverified

- The fake-gh probes check what the runner sends. They do not check how GitHub reacts: the trunk-mode event order
  (`ready_for_review` then a label-only run), the concurrency groups, and `gh pr checks` showing the `workflow` field
  come from the BLOOM patches and gh's documentation, not from a live run.
- The shape `ci_full_run_state` relies on comes from the BLOOM patches and the #124 review, not from a live run read by
  the runner: a light run's idle legs list their steps as `skipped`, and `gh run view --json jobs` shows the steps of a
  queued or finished job. If a real full job showed no succeeded step of its own, the PR would wait at `in-progress`
  (fails closed) until T3 looks.
- Mode detection is by string (`full-ci` or `ready-to-merge` in main's `ci.yml`). A ci.yml that names either string for
  another reason would switch the mode.
- `bqueue ci-load` decides "full run" from job names and their steps, and only within the runs that `--limit` reads.

## queue-30c (T3 t265, 12 Dec 2026): full-ci at creation, superseded cancels, label-aware cache
- **full-ci at PR creation.** In plan-a mode (main's ci.yml names full-ci) a BLOOM item whose declared areas are money code (P4) or match the full-CI paths (settings.fable_paths plus settings.full_ci_paths, default `.github/`, `scripts/check-*`, `docs/audit/protected-changes*`) is opened with the label full-ci (`gh pr create --label full-ci`), so its full run is the one that counts and the runner never adds the label later over a light run it is waiting for (that cancels it, t239). gh pr create --label still fires opened (light) and then labeled (full) in one concurrency group, so the opened run is cancelled seconds later; the superseded-cancel rule below keeps that from counting as a failure. A failed create with the label is retried once without it. The decision uses the areas only, because no PR exists yet to list files from. Everything else keeps the queue-30 request after the light run. `settings.full_ci_at_creation = false` turns it off. The label does not outlive the first head: ci_withdraw_before_push removes it before a fix push, and the queue-30 request follows a clean review (a PR that still carries it from an earlier head is read as already requested: ci-full-at = any).
- **Superseded cancels.** A cancelled check that a newer run of the same workflow replaced on the same head (a check of the same name and workflow with a higher run id and a pass or fail result; never an older run, a skipped or pending check, or another workflow: rev-bq-pr17 B1) is not a failure, in `ci_unexpected_failures` and in `ci_jobs_state`. A cancel with no such twin, or with no run id, is still a cancel; a pending twin keeps the read inconclusive.
- **Cache key.** The cached ci-<head> answer is keyed by whether the PR carries full-ci, so adding or removing the label drops it.
- **hooks/main-watch.sh** (cron, every 3 minutes, t248) is now tracked here; it was live-only.

## queue-30d (T3 t266, 12 Dec 2026): a head whose own ci.yml predates plan A

GitHub reads a pull_request workflow's triggers from the PR's own files. A queue PR cut before #144 carries the old ci.yml
(pull_request with no types), so adding the full-ci label starts no run (12 Dec 16:41: #141, #125, #120 held in-progress with
no run to read). When the runner adds the label it now reads ci.yml at the PR head (git fetch of pull/<n>/head without
FETCH_HEAD, git cat-file, git show; read-only). When that file has no "labeled" trigger it still adds the label, writes
state/<id>/ci-full-dispatch-needed (the head) and ci-full-dispatch-branch, and says in the note and one log line that T3 must
dispatch ci.yml ONCE on the PR branch (gh workflow run ci.yml --ref <branch>) after the label time, unless a CI run on the head
newer than that exists (the runner never dispatches). **Superseded by queue-30e:** the runner now makes that dispatch itself. Once such a run exists the note says it is queued or running. A
dispatched run is a full run of that head; the same 8/8 read (ci_full_run_state takes any event) then moves the PR to
ready-to-merge (a red job: needs-attention). An unknown answer (no fetch, no object, no file) keeps the old behaviour and logs
one line. The check runs when the label is added: a PR labelled before this change (or whose first check was unknown) is not
re-checked; T3 dispatches by hand for it. The label itself has no effect on a head with the old ci.yml; it matters only for a
head that later gets plan A's ci.yml. Probes: tests/test_ci_policy.py, "t266".

## queue-30e (T3, 12 Dec 2026 17:40): the runner dispatches the full run itself

queue-30d made T3 a manual step: on 12 Dec T3 dispatched ci.yml by hand for #141, #125 and #120. Of the two ways in the item, the
runner now takes way **(a)**: one dispatch of ci.yml on the PR branch. Way (b), merging main into the branch, moves the PR head.
The clean reviews (`reviewed-sha`) and the CI of the old head would no longer apply, so the item would need a new review round.
The merge can also conflict, and it needs a push from the runner. (a) keeps the head and its reviews. The cost is a narrow,
logged exception to the queue-30 refusal (see "Never cancel" above).

**When.** `ci_full_gate`, on each label sync of a plan-A full-ci PR with `state/<id>/ci-full-dispatch-needed` equal to the head
(set by the queue-30d label step when the head's own ci.yml has no `labeled` trigger), calls `ci_dispatch_full_once`. It
dispatches only when all of these hold:

- the record is for this head, and `state/<id>/ci-full-dispatched` is not this head (**at most one dispatch per head**);
- the time is past `ci-full-at` + 60 s (the slack it was taken with) + `settings.ci_dispatch_delay_s` (default 120 s). The
  label step itself never dispatches; the first dispatch comes at a later label sync (`label_resync_seconds`, 600 s). If the
  parser misread a plan-A file, the run the label did start is listed by then and the dispatch is skipped;
- the head's ci.yml (read with the queue-30d read-only git, kept in memory per head) still has no `labeled` trigger and has
  `workflow_dispatch`;
- this is the runner process (`bqueue labels` from a shell never dispatches);
- `gh pr view` says the PR head is still this commit, the branch is in the same repository (not a fork), and the branch is
  not the repo's trunk and passes `gh_dispatch_ok`;
- `ci_run_since` finds no CI run on the head created at or after `ci-full-at` (checked first in `ci_full_gate`, and again
  last, right before the call). A hand dispatch by T3 or a label-started run therefore means no runner dispatch.

`ci-full-dispatched` (the head) is written **before** the gh call, and the outcome goes into `ci-full-dispatch-result`
(`ok <UTC time>` or `failed: <reason>`). A failed or timed-out dispatch is never retried, because a timed-out call may still
have started the run. The note then asks T3. MAIN-RED holds the PR before this step, so nothing is dispatched while main
is red. Nothing is ever cancelled.

**The run.** A dispatch of the old ci.yml is a full run of the head. The unchanged `ci_full_run_state` reads any event on the
head created after `ci-full-at`. At 8/8 of jobs that really ran the PR goes `ready-to-merge`; a red job means
`needs-attention`.

**Notes** (each prints `ci-full-at`, review L2):

| State | Note says |
|---|---|
| before the dispatch time | the runner dispatches ci.yml once on `<branch>` after `<time>`, unless a run exists |
| dispatched, run not listed yet | the runner dispatched ci.yml once on `<branch>` at `<time>` |
| a run exists | the dispatched run is queued or running |
| ci.yml has no `workflow_dispatch` (review L5) | no run can be started at this head; T3: merge main into the branch (a normal merge commit; the new head needs a new review round) |
| dispatch failed or impossible (ci.yml unreadable, fork, trunk, head moved, `gh pr view` failed) | the reason, and the queue-30d request to T3 to dispatch once by hand, or merge main into the branch if a dispatch is impossible |

A PR that queue-30d labelled before this change, still with no run since its label time, gets the one dispatch at its next
label sync. #141, #125 and #120 were read at 8/8 from T3's hand-dispatched runs, so a run exists on their heads and they get
none.

**Review lows of #20.** L1: the early return of the head check (no repo path or URL) now logs the same "unknown" line. L2:
the note prints `ci-full-at`. L3: the parser reads only the top-level `on:` block. Quoted keys and items, `'on':`, blank
lines between list items, a scalar `types: labeled` and an inline `on: {pull_request: {...}}` count. A quoted value that is
not a plain word is blanked first, so `branches: ['types: [labeled]']` no longer counts, and neither does a
`pull_request:` key outside `on:`. L4 (the extra `gh run list` per sync) is unchanged. L5: no `workflow_dispatch` gives the
"merge main" note. L6: a `gh pr view` timeout at the label step leaves the branch empty and raises nothing; the note says
"see the PR". At dispatch time the next sync tries again.

**Not verified live.** GitHub's answer to the dispatch and the event of the dispatched run come from gh's documentation and
the hand dispatches of 12 Dec (t268), not from a run the runner made. If GitHub accepts a dispatch but never lists a run, the
note stays at "dispatched, run not listed yet" until T3 looks. `gh workflow run --ref <branch>` runs the branch tip at
dispatch time. The head is checked just before the call; a push in the seconds between would give a run on the new commit,
which the read of the old head ignores. Probes: tests/test_ci_policy.py, "30e" and the queue-30e lines of (5).

## Two-tier CI (t296)

Sources: T3 t296 (13 Dec 2026, under Charlie's t227u "fix the CI load"), research option O3
(`migration/CI-COMBINED-RESEARCH-20261210.md`), item queue-45. Code: `bqlib/github.py` (`ci_run_two_tier`,
`ci_full_names`, `ci_full_run_state`, `ci_ordinary_run_state`, `ci_light_eligible`, `ci_mode`), `bqlib/models.py`
(`ci_policy_gate`), `bqlib/status.py` (`ci_load_report`). Probes: `tests/test_ci_two_tier.py` (cases (a)-(m)), plus
two-tier probes in `tests/test_ci_cancelled_twin.py` and `tests/test_ci_cancelled_newer.py`.

**Deployment order.** This runner change goes live **before** the BLOOM workflow (`ci-07-two-tier-workflow`) merges. A run
without a `CI result` job is therefore read exactly as before (8/8, the light build/gates rule, queue-43 and queue-44b).

### Layouts and mode

BLOOM's two-tier `ci.yml` has a `changes` job that classifies a PR `light` (only light-eligible files), `heavy` (anything
else) or `full` (push to main, schedule, workflow_dispatch, or the `full-ci` label); any doubt gives heavy or full. A
`light` job runs the fast gates on a light PR (build and gates then skip their steps). `unit (22)`/`unit (24)` only work on
schedule and workflow_dispatch (their `npm test` is inside `gates`' `npm run check`), so on PRs and main pushes they skip
every step and report success. A final `CI result` job (`if: always()`, needs every job) fails unless the tier's
required jobs succeeded.

- **Layout, per run.** A CI run is a *two-tier run* when its jobs (`gh run view --json jobs`) include a job named exactly
  `CI result`. The check is per run, not per mode, so the BLOOM PR that brings the workflow is read right before main
  has it. Any other run is a *legacy run* and is read as before.
- **Mode.** `ci_mode` returns `two-tier` when origin/main's `ci.yml` contains `bark-ci-tiers: v1` (checked before the
  plan-a test). It is kept and never downgraded like the other modes (fix1: memory and `state/ci-mode-<repo>`). In
  `two-tier` mode every plan-A rule stays: who gets `full-ci` (money, `fable_paths`, `CI_FULL_PATHS`), full-ci at
  creation (t265), waiting for the first run to finish before adding the label (t239), once per head, the withdraw
  before a push, MAIN-RED, and the queue-30e dispatch rule. Only the CI read below changes.

### Full-ci PR on a two-tier run: 7 required jobs

`CI_TIER_FULL_JOBS` = `build (22)`, `build (24)`, `system (22)`, `system (24)`, `gates (22)`, `gates (24)`, `CI result`.

- `pass` only when one run on the head (created at or after `ci-full-at`, or any run when it is `any`; label-only skipped
  runs never count) has each of the 7 completed, successful and really run (`ci_job_really_ran`).
- `unit (22)`/`unit (24)` are not required and may skip their steps. A unit job that failed, was cancelled or timed out
  (any finished job outside the 7 whose conclusion is not success or skipped) still fails the read; one still going keeps
  it pending.
- One of the 7 that skipped its steps (a heavy or light run) is pending, as an idle leg was before: the full run is
  still to come. A failed, cancelled or skipped one, or one missing from the finished run, is named.
- The queue-43 empty-twin and queue-44b cancelled-newer rules work unchanged. They are one shared run picker
  (`_ci_pick_run`) that reads each run on its own layout: a two-tier earlier pass means the 7 passed and no unit job
  failed. A two-tier run that is more than a label-only run needs a named job that GitHub did not skip at job level.
- Notes and log lines say **"full (7 required, t296)"** instead of "8/8" when the run read was a two-tier run, or when
  no run was read yet and the mode is `two-tier`.

### Ordinary PR on a two-tier run: heavy, or light classified twice

The ordinary read (`ci_ordinary_run_state`) takes the newest CI run on the head that is more than a label-only run (the
same picker) and reads its jobs, never `gh pr checks` alone. `gh pr checks` cannot tell a step-skipped success from a
real one.

- **No CI run on the head yet:** pending (fail closed).
- **Incomplete two-tier run** (no `CI result`, but a `changes` or `light` job, `ci_run_tier_incomplete`): a two-tier run
  whose `CI result` is not listed yet, or is missing. Never green and never read from `gh pr checks`, even when
  `build (22)` and `gates (22)` really ran (a heavy run before `CI result`): pending while the run goes, then
  `needs-attention`. The full read treats it the same way (pending, then `CI result (not in run <id>)`), and it is never
  queue-44b's earlier pass. A legacy run never has a `changes` or `light` job (BLOOM main's jobs are `build`, `unit`,
  `system` and `gates`), so legacy reads do not change.
- **Legacy run** (no `CI result`): exactly the earlier read, `build (22)` and `gates (22)` from `gh pr checks`. One
  addition, which no legacy run can trigger (a legacy build/gates job always really runs): a `build (22)` or
  `gates (22)` of that run that reported success without running a step is never accepted. That is a two-tier run whose
  `CI result` is not listed yet (pending while the run goes) or missing (`needs-attention`).
- **Two-tier run:**
  - any finished job that failed or was cancelled (also `CI result`, and a skipped `CI result`): its name,
    `needs-attention`;
  - pending while `CI result`, `build (22)`, `gates (22)` or `light` is queued or running;
  - `pass` (heavy) when `CI result` succeeded and really ran, and `build (22)` and `gates (22)` both did;
  - `pass` (light) when `CI result` and `light` succeeded and really ran, **and** the runner's own classifier agrees:
    every file of `pr_changed_files` at the reviewed head is `ci_light_eligible`, and so is the old path of every renamed
    file (`pr_renamed_from`: the `rename from` headers of the full `gh pr diff`, read only for a light pass, cached per
    head). `gh pr diff --name-only` lists a renamed file under its new name only, while BLOOM lists both
    (`git diff --no-renames`), so a move from `scripts/` into `docs/` is heavy for both;
  - a light-only pass when the file list or the rename list is unknown (gh error, or GitHub not at the head), the file
    list is empty, or any file is not eligible:
    `needs-attention`, "light CI run on a PR the runner classifies heavy: push again or add full-ci (t296)".

### The runner's classifier, kept in step with BLOOM

`ci_light_eligible(path)`: Markdown files (`*.md`, lower case) under `docs/` or at the repository root
(`CI_LIGHT_PATHS` = `*.md`, `docs/**/*.md`; `settings.ci_light_paths`, a list of globs, replaces this allowlist), **never**
under `docs/audit/`, `docs/review/`, `docs/frontier/`, `.github/`, `scripts/`, `packages/`, `apps/` or `programs/`
(`CI_LIGHT_EXCLUDE`), never a `protected-changes` file anywhere, and never a path of `CI_FULL_PATHS`,
`settings.full_ci_paths` or `settings.fable_paths`, and never a file or folder of `CI_LIGHT_HEAVY_READ_DOCS` (BLOOM's
`HEAVY_READ_DOCS`, below). The exclusions apply under an override too. Like BLOOM's `lightEligible`, only a plain path
can be light: characters `A-Z a-z 0-9 . _ / -` only, at most 4096 of them (a space or a non-ASCII letter is heavy). An
absolute path, a `.` or `..` part, a backslash or an empty name is never light. `tests/test_ci_two_tier.py` (m) pins
the lists.

**The two lists are kept in step.** BLOOM's `scripts/ci-tier.mjs` allowlist and this one must match, or the runner's may
only be **stricter**. A file the runner calls heavy is always safe: a light run on it is never accepted. BLOOM also leaves
out every Markdown file that a heavy-only gate reads (`HEAVY_READ_DOCS` in `scripts/ci-tier.mjs`). The runner mirrors
it as `CI_LIGHT_HEAVY_READ_DOCS` (exact files, and folders ending in `/`), copied on 13 Dec 2026 from ci-07's draft
`ci-tier.mjs` (the sorted union of its `HEAVY_GATE_DOCS`: 19 entries such as `docs/routes.md`, `docs/serve.md`,
`docs/env.md`, `docs/recon/`, `docs/eval/` and `docs/evidence/`), so the runner is never looser than BLOOM. Extra
entries here only make the runner stricter, so a later removal on the BLOOM side stays safe. **An addition to BLOOM's
list, or any other change to BLOOM's allowlist, needs the same or a stricter change here first**; T3 checks the list
once more against `ci-tier.mjs` before ci-07 merges.

### Fail-closed cases

- No CI run on the head, or `gh run list` / `gh run view` failing: never green (pending, or the next sync tries again).
- A run with a `changes` or `light` job but no `CI result`: never green, heavy or light (pending, then
  `needs-attention`).
- `CI result` reported success without running a step, or neither heavy nor light really ran: `needs-attention`.
- A light pass on an unknown, empty or partly heavy file list, or with an unknown rename list or a renamed file whose old
  path is heavy: `needs-attention`.
- A failed or cancelled unit job on a full-ci PR: the read fails even though unit is not required.

### Not verified live

The job names, the `CI result` job and the step-skip behaviour come from the BLOOM item's prompt, not from a real
two-tier run. That GitHub's diff (`gh pr diff`) carries git's `rename from` header for a renamed file is from git's diff
format, not from a live read. T3 checks the first light runs by hand.

