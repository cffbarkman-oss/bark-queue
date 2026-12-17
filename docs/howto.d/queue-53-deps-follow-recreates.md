# queue-53: dependencies now follow a merged recreate or continuation (T3, 16 Dec 2026 13:40)

A dependency used to be met only when the dependency item had ended ok and its own PR was MERGED. When that PR was closed
unmerged because the work landed through a recreate or continuation item (#183-#186 -> #263-#267, #157 -> #176, #233 -> #274,
#190 -> #268), its dependents waited for ever. On 16 Dec six items stalled until T3 repointed queue.tsv by hand at 10:38.

## What changed

Dependency `d` is met as before (ended `done` / `done-blocked`, PR merged or no PR), **or** when all three of these hold:

1. `d` has ended (any terminal status: `done`, `done-blocked`, `failed`, `no-changes`). A running or queued `d` still waits.
2. GitHub says `d`'s PR is `CLOSED` (not merged).
3. A successor `s` of `d` has ended `done` / `done-blocked` and GitHub says `s`'s PR is `MERGED`.

`s` succeeds `d` when either:

- `settings.json` has `"superseded_by": {"<d>": "<s>"}` (string values only; anything else is ignored), or
- `s`'s row (queue.tsv or queue-held.tsv) is in `d`'s repo and its title names `d`'s PR with one of these markers (the
  keyword's case is ignored; all fit in the existing title column, so the row format does not change):
  - `Recreate #N`
  - `supersedes #N`
  - `Continuation on <repo> #N`, where `<repo>` is `d`'s repo: its repos.json name, its `owner/repo` slug, or the repo part.

  `d`'s repo is the repos.json entry whose slug matches the URL of `d`'s PR. One number per marker: `Recreate #183-#186` names
  #183 only. Write one marker per PR, for example `Recreate #183, recreate #184`.

A successor whose own PR was closed is followed the same way (a recreate of a recreate), at most 5 hops in all. The walk is
breadth-first and takes each item once, at its smallest depth, so a cycle ends; the dependent is never its own dependency's
successor.

A successor whose own PR is the closed PR it succeeds (a continuation that pushed to that PR) is transparent. It can merge
only through that PR, so it never meets the dependency, is never named in a wait and never counts as a hop. Only a
`superseded_by` entry for it is followed, at its depth.

When a dependency is met this way the runner logs once per dependent (per runner process):

    <id>: dependency <d> met through merged successor <s> (#M)

Only the runner loop writes it. `plan-check` and the planning gate of `add` and `release` never print or log it, so
`plan-check --json` output stays valid.

While the successor has not merged yet, the waiting reason names it first, so the 120-character STATUS.md note shows it:

    depends on <d>: successor <s> #M not merged yet (#N closed unmerged)
    depends on <d>: successor <s2> #M not merged yet (via <s1>; #N closed unmerged)
    depends on <d>: successor <s> not done (#N closed unmerged)
    depends on <d>: successor <s> ended failed (#N closed unmerged)

The wait names the nearest live successor that is not followed further (`superseded_by` first, then file order), so a
closed successor gives way to its own successor. When no live successor is left unfollowed (a cycle,
or nothing but transparent or dead rows beyond), the nearest followed one is named.

A dead successor gives way to all others (queue-53b). It is not followed, and as it stands it can never meet the
dependency. It ended `failed` or `no-changes`, or it ended `done` / `done-blocked` without a PR. A continuation that fails
before it pushes is one. It has no PR on record, so it is not transparent. A dead successor is named only when no other
successor is left to name. Its reason then says `ended failed`, `ended no-changes` or `done without a PR`. Until then,
the wait and the fan-in count go to a live successor that can still clear the dependency.

`bqueue status` (STATUS.md and the waiting counts), `bqueue plan-check` (a `note: <id> waits for a successor: ...` line, and
`successor_waits` in `--json`) and the fan-in count show it. Fan-in counts the dependent on the successor (its PR, or `item:<s>`
before it has one), so a blocker-first lane goes to the item that can clear it, not to the closed PR nobody can clear. A
successor wait is a note, never a plan-check violation: exit codes and the add / release gate are unchanged.

Code: `bqlib/overlap.py` (`dep_waits`, `follow_successors`, `successor_ids`, `pr_state`, `superseded_by`), `bqlib/tsv.py`
(`supersedes_of`). Tests: `tests/test_deps_recreate.py`.

## Why it is no weaker

- Every unknown answer waits. A gh failure, a timeout, a poll whose gh budget is used up, a state that is not one of
  `OPEN` / `CLOSED` / `MERGED`, or a PR URL that is not a github.com pull request all count as not met, as `pr_merged`
  does. A failed state read is kept for `pr_merged_ttl_seconds` (120 s); a refused one is asked again in the next poll.
- An `OPEN` dependency PR still waits for that PR, even when a successor has merged, since that PR may still merge itself.
- The successor must itself be done ok **and** merged. A successor that failed, is still running, ended without a
  PR, or has an open or a closed PR does not count.
- Title markers only match inside the same repo, so `Recreate #12` in another repo's row never stands in for this repo's
  #12. Only `superseded_by` can point across repos (for work that moved repo), and only T3 edits settings.json.
- A dependency with no successor costs no extra gh call and keeps its old reason and blocker key exactly
  (`depends on <d>: PR not merged yet`).
- A continuation whose own PR is the closed PR never meets a dependency by itself, since that PR stays closed. Each item
  is walked at most once per dependency, so continuations on one closed PR cost one title scan each.
- queue-53b changes the wording and the choice of the named successor, nothing more. Whether a dependency is met is
  unchanged. A successor that ended `failed` or `no-changes` never meets it. If its own PR is `CLOSED`, it is still
  followed to its own successors, as before.
- Nothing else in the scheduler changed: overlap, O1, the brake, the planning gate's rules and every review or CI rule
  read the same inputs as before.

## How to undo it

- One dependency: if `s` was wrongly matched, edit `s`'s title so it no longer carries the marker, or remove the
  `superseded_by` entry. The dependent waits again from the next poll.
- queue-53b alone: revert its fix commit. The wait then names the first unfollowed successor, dead or not, as before.
- All of it: revert this PR's commits. The old rule (wait for `d`'s own merged PR) comes back unchanged, and nothing on disk
  (state files, queue rows, settings) needs a migration, because the markers are plain title text and `superseded_by` is
  then ignored.
