# rev-bq-01-runner-pr1-review: fresh review of bark-queue PR #1 and the uncommitted runner changes

Repo: bark-queue · kind: research (report only) · model: Opus 5.5 high · risk: the runner starts every agent and sets the merge labels Charlie relies on
Report: the path the runner gives you.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

Owner pick Q1 (8 Dec): runner changes go through a draft PR and a fresh review; urgent fixes are committed first and reviewed right after. PR #1 (`runner/2026-12-08-batch2` → `main`, https://github.com/cffbarkman-oss/bark-queue/pull/1) carries the 8 Dec changes and has had no review.

## Scope

`git fetch -q origin` then `git diff origin/main...origin/runner/2026-12-08-batch2 -- bqueue.py settings.json repos.json models.json HOWTO.md hooks/ tests/`. Prompts and the planner script are out of scope except where the runner parses them.

## What to check

1. Reviews: `reviewers_for` (Gemini Argon plus an extra Opus review for OpenCode items on money, wallet, on-chain or auth paths; `second_review` for critical Claude items). The combined verdict must block when any reviewer blocks or is unparsable. Find a path where a review is skipped, or where a missing or failed review counts as clean.
2. Labels: `merge_signal_for`, `sync_merge_label`, the `owner-approved` and `cleared` markers. No path may label a PR `ready-to-merge` or take it out of draft without a clean review, an owner-approved marker or a cleared marker. Nothing in the runner may merge, approve or close a PR.
3. Overlap and depends: `item_reason`, `overlap_ignore_by_item` (including `"*"`), `overlap_ignore_files`, `TERMINAL_OK`. Find a way two items could edit the same file at once, or an item could start before its dependency's PR is merged.
4. `open_pr` fallback: adopting an existing PR for a branch must never adopt a PR from another item.
5. Limits: Fable falls back to Opus only on a Fable limit; pool pauses resume; no retry loop without a cap.
6. Secrets: no credential is printed, logged, committed or passed on a command line; `.gitignore` keeps logs, state, costs, reviews and reports out of git.
7. Tests in `tests/`: run them (`python3 -m py_compile bqueue.py && for t in tests/*.py; do python3 "$t"; done`) and name the behaviours above that have no test.

## Research rules

- Read-only: change no tracked file, commit nothing, open no PR, post no PR comment. Your deliverable is the Markdown report at the path the runner gives you.
- Cite every claim with `path:line` (and branch or SHA). Mark anything you could not verify as **unverified**.
- Rate each defect: frequency 1-10 × severity 1-10; below 5 is "file-only" (owner rule 29 Oct).
- Same-model or cross-model AI review is not an independent or human audit; say so in the report.

## Report format

- Findings table: `id | severity | file:line | issue | fix needed`. Use ids `bq1-NNN`.
- A verdict: safe to merge as is, or the must-fix list.
- End with "Suggested next steps": proposed queue items. Proposals only.
