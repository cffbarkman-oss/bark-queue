# RUNNER OVERRIDE (Bark queue, 7 Dec 2026 20:30)

This item was re-queued after the first run was cut off by the Claude 5-hour limit. Where the original text below conflicts, these win:
- Batch 0 is already merged into trunk `frontier/round3b-2026-12`; do not stack on it. You start from the current trunk head.
- Do NOT push or open a PR; commit only. The runner pushes the branch and opens ONE draft PR, then a fresh-session review runs.
- Routing: model/effort are set by the runner (Fable 5.2 or Opus 5.5, xhigh). Ignore any other effort/model wording.
- If the worktree already holds partial uncommitted work from the interrupted run, inspect `git status`/`git diff`, keep what is correct, and finish.

---

# ORIGINAL BATCH PROMPT

You are implementing a review-fix batch for the bark-recon repository on the netcup server.

Routing (Charlie, 7 Dec 2026 19:31 Europe/Stockholm, supersedes 19:05): every session runs at --effort high, including Fable 5.2 money-batch implementation, review and fix rounds. Never use xhigh or max. Batches 5-6 use Sonnet 5.5 high.


Rules (mandatory):
- Work only in this worktree. Base branch is stacked on Batch 0 (`fix/review-commit-scope-2026-12-07`) so the commit-scope gate already allows `fix(review-…)` subjects. Open the draft PR into `frontier/round3b-2026-12`.
- Do not merge anything. Do not touch PRs #11 or #12. Do not push to `main`. Do not force-push.
- Do not edit `.github/workflows/ci.yml` or `ci-optional.yml` (PR #16 owns them), root `package.json`, `docs/handoff/INDEX.md`, `docs/package-index.md`, `docs/frontier/owner/decisions.json`, or any file that is not in this batch's exclusive file list.
- Commit with a subject that matches `fix(review-ledger-curve): …` and no Prompt trailer. One or a few commits is fine; do not use Sol/Astra/`r3-runner` subjects.
- Run the relevant unit tests and `npm run check` after committing. If a setup issue (symlinks, missing dist) appears, fix the worktree setup without committing those artifacts (`node_modules/` and `dist/` stay untracked).
- Push the branch and open ONE draft PR into `frontier/round3b-2026-12`. In the PR body, note that it is stacked on Batch 0 and should be rebased onto round3b after Batch 0 merges. Charlie merges; you do not.
- Cap at two fix rounds if a later reviewer comments; this session is the implementation pass.
- Never print secrets, including anything in `~/.config/bark/*.env`, API keys, or payer key material.
- Same-model Claude review is not an independent or human audit. Nothing is cleared for real funds.
- On 7 Dec 2026 at 19:00 Europe/Stockholm, Charlie approved all five money-path decisions in FIX-PLAN section 7. Follow those approvals as written; do not invent further policy.

The full plan is at /home/bark/code/claude-review/FIX-PLAN.md (read it). Head under review was 74c3c9a5.

When you are finished, print a single line:
DONE ledger-curve pr=<url-or-none> checks=<pass|fail|not-run> note=<short status>


## This batch

Batch id: `ledger-curve` (batch 1)
Model: fable  Implement effort: high  Review effort: high

Exclusive files:
- `packages/frontier-ledger/src/session.ts`
- `packages/frontier-ledger/src/replay.ts`
- `packages/projection/src/sources/rpc.ts`
- `packages/frontier-curve/src/engine.ts`
- `packages/frontier-fees/src/waterfall.ts`
- `packages/launch/src/fees.ts`, `migration.ts`, `routes.ts`, `claims.ts`
- `packages/rewards/src/referral.ts`
- plus tests next to those files, and `review-tests/money-ledger/CLAUDE-money-ledger-*.review.test.mjs` / `review-tests/money-curve/…` if copied in

## Task

Open a draft PR into `frontier/round3b-2026-12` that fixes the confirmed ledger and F1-curve money-path findings at 74c3c9a5, without changing fee *policy* (do not hard-code 0.68%, and do not invent a new revenue model). In `session.ts`, unmatched vault debits in `settle` and `recordExpense` must take the existing mismatch/quarantine branch rather than throwing `no reserved claim` / `unreserved expense` before a fault is recorded; tighten `plan` so a reservation is admitted only when the beneficiary-liabilities view and the claimant's lots agree. In `replay.ts`, encode/decode must round-trip every bigint the encoder writes, including negatives. In the projection RPC adapter, do not accept a mainnet endpoint from the adapter flag alone; use the same cluster/profile rules as `requireCluster`. On the F1 engine, add a completion latch so a sell cannot withdraw graduation backing or reopen a completed sale; stop ClaimLedger from replacing a bucket owner after accrual or accruing into an ownerless bucket; make fee rounding preserve earned creator/beneficiary claims per owner decision 5 (carry or equivalent, no silent erosion). Keep work inside the file list above. Reuse the #14 review tests. At most two fix rounds. Do not merge. Stop and report if a change would alter what a user is charged or paid without a written owner decision.
