# rev-bq-03-runner-pr1-rereview: re-review bark-queue PR #1 after the 9 Dec fixes

Repo: bark-queue · kind: research (report only) · model: Opus 5.5 high
Report: the path the runner gives you.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec section, both 8 Dec sections, both 9 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, no keys, seeds or signing, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split.

## Why

rev-bq-02 (`/home/bark/code/bark-queue/reports/2026-12-09/rev-bq-02-runner-pr1-rereview.md`) inspected PR #1 at `62332e5` and found four must-fix findings partly open (bq1-001, bq1-002, bq1-004, bq1-006) and six new ones (bq2-001 to bq2-006). T3 pushed more commits since, including urgent fixes on 9 Dec (pick Q1: urgent fixes first, review right after):
- Haiku 5.5 pool, Fable-only items, read-only areas copy for CI user `bark-ci` (`/srv/bark-queue/commit-scope-areas.tsv`);
- per-item `TMPDIR`; tamper-warning logic; re-commit instead of force-push when an agent rewrote a pushed commit;
- `bqueue start` in its own systemd user scope;
- no `ready-to-merge` while CI fails beyond `known_trunk_red_gates`;
- `bqueue add` refuses bark-recon commit subjects gate 11 cannot classify.

## Scope

`git fetch -q origin`, then `git log --oneline 62332e5..origin/runner/2026-12-08-batch2` and the diff of `bqueue.py`, `settings.json`, `HOWTO.md`, `templates/` since `62332e5`. Use a scratch `BQ_HOME` under `/tmp` for probes; never touch `/home/bark/code/bark-queue/state`.

## What to check

1. For each rev-bq-02 finding (bq1-001, 002, 004, 006, 008, 011 and bq2-001 to bq2-006): fixed, partly fixed or open, with the line that shows it and a probe where cheap.
2. The new code above: can any of it label a PR `ready-to-merge`, take it out of draft, merge, approve, close or force-push without a clean review or a dated owner decision? Can the CI check (`ci_unexpected_failures`) wrongly pass a red PR (for example a pending run, a cancelled job, a job whose log cannot be fetched) or wrongly block a green one?
3. The push auto-repair (`push()`: `reset --soft` + `commit -C ORIG_HEAD`): can it lose work or produce a commit that does not contain the agent's final tree?
4. The `systemd-run --user --scope` start and the cron watchdog: can two runners start at once? What happens when the user manager is down?
5. List the minimum set of changes that would make PR #1 safe to mark ready.

## Research rules

- Read-only: change no tracked file, commit nothing, open no PR, post no PR comment. Your deliverable is the Markdown report at the path the runner gives you.
- Cite every claim with `path:line` (and SHA) or a URL with its access date. Mark anything you could not verify as **unverified**.
- Rate each defect: frequency 1-10 × severity 1-10; below 5 is "file-only" (owner rule 29 Oct).
- First line of the report: `REREVIEW bark-queue#1 must-fix-open=<n> new-findings=<n> safe-to-mark-ready=<yes|no>`.
