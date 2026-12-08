# rev-bq-02-runner-pr1-rereview: re-review bark-queue PR #1 after the fixes for rev-bq-01

Repo: bark-queue · kind: research (report only) · model: Opus 5.5 high
Report: the path the runner gives you.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec section, both 8 Dec sections and the "8 Dec 2026 evening" section first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

The first review (`/home/bark/code/bark-queue/reports/2026-12-08/rev-bq-01-runner-pr1-review.md`) said PR #1 was not safe to mark ready and named four must-fix findings (bq1-001, bq1-002, bq1-004, bq1-006) and three "should follow quickly" (bq1-007, bq1-008, bq1-010). T3 pushed fixes to `runner/2026-12-08-batch2` on 8 Dec 23:16 and after. The live runner already runs this branch (pick Q1: urgent fixes first, review right after).

## Scope

`git fetch -q origin` then `git log --oneline origin/main..origin/runner/2026-12-08-batch2` and the diff of `bqueue.py`, `settings.json`, `HOWTO.md` since commit `829f3eb`. Use a scratch `BQ_HOME` under `/tmp` for probes; never touch `/home/bark/code/bark-queue/state`.

## What to check

1. For each of bq1-001, 002, 004, 006, 007, 010, 011, 014, 015: fixed, partly fixed or open, with the line that shows it and a probe where one is cheap.
   - bq1-004: T3 kept the open-PR overlap bypass for `fold-*` items on purpose: a fold item's job is to merge the trunk into a 150-file branch and resolve conflicts, so it would otherwise never start; ordering is enforced with explicit `depends`. Judge whether that is sound and what could still go wrong.
   - bq1-002: only a first step was made (`ready-sha`). Say what it does not cover.
2. The new scheduling: 5 Claude slots, the sort that starts OpenCode items in the order hard, standard, simple, the two load gates (`max_load_per_cpu`, `claude_max_load_per_cpu`). Can the sort starve an item for good, or start two items on the same files?
3. The Fable fallback: `state/pause-fable`, `parse_reset` (including "resets Dec 10, 7am (Europe/Stockholm)"), `is_limit_error` (only failed runs count). Find a real limit message this would miss, and a non-limit failure it would treat as a limit.
4. `state/commit-scope-areas.tsv`: written atomically, contains no secret, cannot be written by an agent (or say that it can).
5. Anything new that could label a PR `ready-to-merge`, take it out of draft, merge, approve or close it without a clean review or a dated owner decision.

## Research rules

- Read-only: change no tracked file, commit nothing, open no PR, post no PR comment. Your deliverable is the Markdown report at the path the runner gives you.
- Cite every claim with `path:line` (and branch or SHA) or a URL with its access date. Mark anything you could not verify as **unverified**.
- Rate each defect: frequency 1-10 × severity 1-10; below 5 is "file-only" (owner rule 29 Oct).
- Same-model or cross-model AI review is not an independent or human audit; say so in the report.

## Report format

- First line: `REREVIEW bark-queue#1 must-fix-open=<n> new-findings=<n> safe-to-mark-ready=<yes/no>`.
- Table: `id | status (fixed/partly/open/new) | file:line | what remains | fix needed`.
- "Suggested next steps": proposed queue items. Proposals only.
