# rev-bq-04-runner-pr1-rereview: re-review bark-queue PR #1 after the rev-bq-03 fixes

Repo: bark-queue · kind: research (report only) · model: Opus 5.5 high (second reviewer: Fable, running on Opus while the Fable limit lasts)
Report: the path the runner gives you.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec, both 8 Dec and all 9 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, no keys, seeds or signing, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split.

## Why

rev-bq-03 (`/home/bark/code/bark-queue/reports/2026-12-09/rev-bq-03-runner-pr1-rereview.md`) found one must-fix open and seven new findings (bq3-001 to bq3-007). T3 pushed urgent fixes on 9 Dec (pick Q1: urgent fixes first, review right after), commits `265442d`, `a59355b`, `53f20e6` on `runner/2026-12-08-batch2`:
- three-state CI result (no checks, pending, gh error or unreadable log = inconclusive; cancelled = needs-attention; only conclusive results cached; only the newest run of each check name counts);
- when CI fails only on a known red gate, the later gates run locally (`verify_later_gates`: `npm ci && npm run build && node scripts/check-all.mjs --from <next gate>` in the item worktree, background thread, runner process only);
- "Merge now" requires the `ready-to-merge` label and a non-draft PR; leaving `ready-to-merge` returns the PR to draft;
- push repair only when the remote tip is the runner's own last push (`pushed-sha`) or holds only commits the agent amended; `commit-tree` of the agent's final tree; a resumed worktree fast-forwards first;
- `overloaded_error` retried with backoff, not a pool pause;
- own tmux socket (`tmux -L bqueue`);
- automatic P4 hold (`needs-fable-review`) for money-path items reviewed on Opus during the Fable fallback.

## Scope

`git fetch -q origin`, then `git log --oneline 0bf6b03..origin/runner/2026-12-08-batch2` and the diff of `bqueue.py`, `tests/test_bqueue.py`, `HOWTO.md`, `templates/` since `0bf6b03`. Run `python3 -I tests/test_bqueue.py` in a scratch copy. Use a scratch `BQ_HOME` under `$TMPDIR` for probes; never touch `/home/bark/code/bark-queue/state`.

## What to check

1. For each rev-bq-03 finding (bq3-001 to bq3-007, and bq1-002 (c), bq1-008): fixed, partly fixed or open, with the line that shows it and a probe where cheap.
2. `verify_later_gates`: can it run untrusted PR code in a way that is worse than what agents already do as `bark`? Can it leave stray processes, fill the disk, block the main loop, run twice at once, or record a pass for a head it did not check? Can a local environment failure (npm registry down) wrongly block a green PR forever?
3. The new push repair: can it still lose work, revert another commit, or report success with the fix not pushed?
4. The P4 hold: can a money item reviewed on Opus during the fallback still reach `ready-to-merge` without a Fable re-review or an owner decision? Can it hold a non-money item by mistake?
5. Anything in the new code that labels a PR `ready-to-merge`, takes it out of draft, merges, approves, closes or force-pushes without a clean review or a dated owner decision.
6. List the minimum set of changes that would make PR #1 safe to mark ready.

## Research rules

- Read-only: change no tracked file, commit nothing, open no PR, post no PR comment. Your deliverable is the Markdown report at the path the runner gives you.
- Cite every claim with `path:line` (and SHA) or a URL with its access date. Mark anything you could not verify as **unverified**.
- Rate each defect: frequency 1-10 × severity 1-10; below 5 is "file-only" (owner rule 29 Oct).
- First line of the report: `REREVIEW bark-queue#1 must-fix-open=<n> new-findings=<n> safe-to-mark-ready=<yes|no>`.
