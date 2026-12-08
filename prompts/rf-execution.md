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
- Commit with a subject that matches `fix(review-execution): …` and no Prompt trailer. One or a few commits is fine; do not use Sol/Astra/`r3-runner` subjects.
- Run the relevant unit tests and `npm run check` after committing. If a setup issue (symlinks, missing dist) appears, fix the worktree setup without committing those artifacts (`node_modules/` and `dist/` stay untracked).
- Push the branch and open ONE draft PR into `frontier/round3b-2026-12`. In the PR body, note that it is stacked on Batch 0 and should be rebased onto round3b after Batch 0 merges. Charlie merges; you do not.
- Cap at two fix rounds if a later reviewer comments; this session is the implementation pass.
- Never print secrets, including anything in `~/.config/bark/*.env`, API keys, or payer key material.
- Same-model Claude review is not an independent or human audit. Nothing is cleared for real funds.
- On 7 Dec 2026 at 19:00 Europe/Stockholm, Charlie approved all five money-path decisions in FIX-PLAN section 7. Follow those approvals as written; do not invent further policy.

The full plan is at /home/bark/code/claude-review/FIX-PLAN.md (read it). Head under review was 74c3c9a5.

When you are finished, print a single line:
DONE execution pr=<url-or-none> checks=<pass|fail|not-run> note=<short status>


## This batch

Batch id: `execution` (batch 4)
Model: fable  Implement effort: high  Review effort: high

Exclusive files:
- `packages/execution/src/order-state.ts`, `order-store.ts`
- `packages/orders/src/keeper.ts`, `orders.ts`
- `packages/runner/src/market.ts` (must carry `mint` on `MarketSnapshot`; not owned by another batch)
- `scripts/validator-send.mjs`, `scripts/verify-chain.mjs`
- tests next to those files, and `review-tests/execution/CLAUDE-execution-00{1-3}.review.test.mjs`

## Task

Open a draft PR into `frontier/round3b-2026-12` that fixes the confirmed execution highs at 74c3c9a5. `expireStale` may expire `quoted` orders on block height, but a `signed` order past its height must go to `unknown-pending-reconciliation` and be included in `inFlight()`; repair stored `expired` records whose history contains `signed`, the same way submitted/pending already are; `applyChainStatus` must still be able to record a later landing. Validate `register` and transitions with the same predicate the file-store loader uses (execution-005). Give `Market` a required `mint` (and quote denomination if already present on the order), carry that mint through `marketFromStore` / `MarketSnapshot`, and make `tick` / `evaluate` leave an order waiting, without mutating trailing state, when the mints differ; trailing `distanceBps` must keep following the live order (execution-009). In `scripts/validator-send.mjs`, before reading the payer key or signing, reject non-loopback URLs and call `requireCluster` with the localnet genesis pin; a loopback check alone is not enough. Do not add a new send path. At most two fix rounds. Do not merge. The cluster check is a money/signing-path policy: if the exact refusal rule is unclear, implement the conservative version (localnet genesis + loopback only) and flag it for Charlie rather than inventing a devnet send allowance.
