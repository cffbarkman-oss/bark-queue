# queue-56b: hooks/regstale.py reads BLOOM's PR-mode form (T3, 17 Dec 2026)

This continues queue-56 (bark-queue #42). T3 accepted the reviewer's proposal on 17 Dec 2026.

## Before

queue-56's runner merge asks `hooks/regstale.py` whether a PR's failed full run is stale-only. The hook knew only BLOOM's
main-mode forms. A pull request run checks the registers in BLOOM's PR mode instead: `registersMode` in
`scripts/counts.mjs` is `pr` on any PR checkout, and that mode prints other lines. So no real PR run could be stale-only,
and the merge never ran. On run 49797953425 of BLOOM #308, the run behind queue-56, origin/main's hook prints `not` with
this note: `gates (22): index: not aggregate staleness: package index failed (pr mode):`.

## The PR-mode form

BLOOM's index check prints the PR-mode header `package index failed (pr mode):` at `scripts/index.mjs:317`. Under that
header, under the `counts failed:` and `map references failed:` headers, and after the unit tests' pretest, it prints one
line per aggregate whose generated parts differ from the PR's base (`pullRequestPartProblems` in `scripts/counts.mjs`). The
log holds it as one line:

    - <aggregate> <label>: this pull request changes a generated part, but on pull requests the aggregate registers stay as on <base> and are refreshed on main after the merge (node scripts/registers-refresh.mjs). Restore <aggregate>'s generated parts from <base> and update <fragments> instead (node scripts/index.mjs writes it)

`PR_PROBLEM_RE` matches the whole line, and `pr_line_base` adds these rules:

- `<aggregate>` is one of the five aggregates, with a label that BLOOM gives it: `is stale` for docs/package-index.md,
  `package table is stale` or `has stale counts` for README.md, and `has stale counts` for the other three.
- `Restore` names the same aggregate, and both bases are one 40-hex commit sha in lower case.
- `<fragments>` is BLOOM's placeholder `docs/registers.d/<package directory>.json` or a comma-separated list of
  `docs/registers.d/<name>.json` files.

A gate's block in PR mode is its header once, then only such lines. Selftest prints the same lines in both modes. A run
whose gates mix main-mode and PR-mode blocks is `not`, and so is a run whose lines name more than one base.

## Why the PR's own diff decides

BLOOM compares each aggregate's generated parts at the CI merge commit with the base commit in `BARK_COMMIT_SCOPE_BASE`
(the pull_request event's base sha). The same line has two causes:

1. Main refreshed the aggregates after that base. The merge commit then carries main's newer registers. After a main
   merge into the branch, the next run compares against a newer base, so the line goes away. BLOOM #308 is this case.
2. The PR itself changed the generated parts. Merging main into the branch does not fix that.

The log cannot tell these apart. So `verdict()` calls a PR-mode run stale-only only when the PR's own diff leaves all five
aggregates alone, by old path and by new path.

## The lookup

`pr_own_aggregates` makes four read-only gh calls with a 60-second time-out each, and `guard/gh.v2` allows all four:

1. `gh run view <run> -R <repo> --json event,headSha,headBranch`. The run id and the repo come from the failed gates
   jobs' URLs (`run_of`). It must be a `pull_request` run.
2. `gh pr list -R <repo> --head <branch> --state open --json number,headRefOid,baseRefName,isCrossRepository` lists the
   branch's open PRs. Exactly one open PR on main must be at the run's head, and it must not come from a fork.
3. `gh pr diff <n> -R <repo> --color never`. This is GitHub's diff of the PR against its merge base with main, so it
   leaves out main's own commits. Each `diff --git a/<old> b/<new>` header counts by both paths (`touched_aggregates`).
4. `gh pr view <n> -R <repo> --json headRefOid,baseRefName,state`. Then the PR must still be open, on main, and at the
   same head.

The runner (`regstale_run_verdict` in `bqlib/models.py`) calls the same `verdict()`. So the runner and the script
(`python3 -I hooks/regstale.py <repo> <run>`) give the same answer; bqlib needed no change. A main-mode run makes no lookup.

## Fail-closed

- `not`: a malformed line, a header that is missing or repeated, mixed modes, or two bases. Also a run that is not a
  pull_request run, or no single open PR on main at the run's head (another head, another base, a fork, two PRs). Also a
  PR that changed while its diff was read, a diff GitHub refuses as too large, or jobs whose URLs name no single run.
- `unknown`: a gh error, a time-out, a missing gh, or output that is neither JSON nor a git diff. `verdict()` raises
  `PrDiffUnknown`. The script prints `unknown PR mode: <why>` and fails, and `hooks/registers-stale.sh` reads that as it
  reads any other unknown. The runner turns the exception into `unknown`, so nothing is cached or merged, and the next
  loop asks again.
- The path test is strict on purpose. A PR that edits README.md's prose, not its generated parts, is still `not`. T3
  merges main by hand then, as before queue-56.

## Real runs (step 2)

The inputs came from read-only `gh run view` (`--json jobs`, `--log`, `--log-failed`), with no `gh api`. This sandbox
refuses `gh pr`, so the PR's own diff came from git in a BLOOM clone: the head against its merge base with the log's base.

| run | PR branch | verdict |
|---|---|---|
| 49797953425 | #308, web-watchlist-screen | stale-only after the cut below: index, selftest, unit tests; base ed271e19 |
| 49726036553 | spec-evm-source-states | stale-only after the cut: all five gates; base 8095d63f |
| 49728164619 | exec-aud006-consent-mandatory | stale-only as read: all five gates; base 8095d63f |
| 49768564689 | exec-aud006-consent-mandatory | stale-only as read: index, selftest, unit tests; base c3c4b0ef |
| 49808816181 | gates-04c-recreate | stale-only after the cut: all five gates; base d18d9634 |
| 50070359996 | indexer-checkpoint | stale-only as read: all five gates; base 836fc3ac |
| 49720443252, 50037884812, 50056577065 | | `not other failed jobs: light` |

Given a diff that touches docs/package-index.md, each of the six stale-only runs reads `not` instead of stale-only.

For three of these runs, read on 17 Dec, `--log-failed` gave each job as one `UNKNOWN STEP` block from "Set up job" on.
The hook then still answers `not` there, with `unexpected line before the first gate`. That comes from queue-51c's log-edge
rule, which this item keeps as it is. "After the cut" means the probe kept only each gates job's "Run npm run check"
section, as gh prints a per-step log.

## Tests

`tests/test_stale_pr_merge_main.py` now uses run 49797953425's real check-all output, in PR mode, for probes (1) to (8).
Probe (1) also checks the lookup's four gh calls. Probe (9) covers the rest of queue-56b:

- (9a) #308's run, given #308's six files, is stale-only with the exact note. Each aggregate added to those files
  makes it `not`.
- (9b) Run 50070359996's wide form, with all five aggregates under the index, counts and map headers and in the pretest,
  is stale-only.
- (9c) `touched_aggregates` reads git's own diffs: a change, renames both ways, a deletion, a mode change, a copy, a
  folder named `x b`, a nested README, a quoted non-ASCII name, a body line that looks like a header, CRLF line ends and
  an empty diff.
- (9d) The lookup runs against a fake gh: its four calls and their time-outs, fourteen `not` cases, and nine that are
  `unknown`. A main-mode run, given paths, or job URLs that name no single run make no call.
- (9e) Eighteen malformed variants of #308's output are each `not`, each for its own reason, before any gh call.
- (9f) The script itself prints stale-only, `not` or `unknown` and exits to match. The script's own two reads keep their
  old time-outs.
- (9g) Through the runner with real git, a PR that changed docs/package-index.md, or renamed README.md away, keeps
  ci_full_gate's needs-attention and note, and `not` is cached. A failing `gh pr diff` merges and caches nothing, and
  then the next loop merges once. Two bases make no lookup. Main mode merges with no lookup.

The new probes fail against origin/main's hook: its `verdict()` takes no `pr_paths`, and it reads #308's run as `not`.

## What stays unverified

- No live `gh pr list`, `gh pr diff` or `gh pr view` call ran at all, because this sandbox refuses `gh pr`. Their JSON
  fields and the diff format follow gh's documented output and `bqlib/github.py`'s own `gh pr diff` use; the tests
  answer them with a fake.
- The real-run verdicts took the PR's own diff from git in a local BLOOM clone, and not from GitHub.
- It is not known which form the runner gets from `--log-failed` for a given run, per-step or `UNKNOWN STEP`. An
  `UNKNOWN STEP` log stays `not`, and that verdict is cached for the run.
- The two causes come from BLOOM's code and these logs. That a main merge moves the next run's base forward is inferred
  from #308, where a plain merge of main fixed the run.

## Left out

- The light tier: a run whose `light` job failed is `not`, as before.
- A PR whose own diff touches an aggregate. A main merge cannot fix that, so T3 handles such a PR by hand.
- The `UNKNOWN STEP` form of `--log-failed`: queue-51c's log-edge rule still applies to it.
