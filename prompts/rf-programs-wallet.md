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
- Commit with a subject that matches `fix(review-programs-wallet): …` and no Prompt trailer. One or a few commits is fine; do not use Sol/Astra/`r3-runner` subjects.
- Run the relevant unit tests and `npm run check` after committing. If a setup issue (symlinks, missing dist) appears, fix the worktree setup without committing those artifacts (`node_modules/` and `dist/` stay untracked).
- Push the branch and open ONE draft PR into `frontier/round3b-2026-12`. In the PR body, note that it is stacked on Batch 0 and should be rebased onto round3b after Batch 0 merges. Charlie merges; you do not.
- Cap at two fix rounds if a later reviewer comments; this session is the implementation pass.
- Never print secrets, including anything in `~/.config/bark/*.env`, API keys, or payer key material.
- Same-model Claude review is not an independent or human audit. Nothing is cleared for real funds.
- On 7 Dec 2026 at 19:00 Europe/Stockholm, Charlie approved all five money-path decisions in FIX-PLAN section 7. Follow those approvals as written; do not invent further policy.

The full plan is at /home/bark/code/claude-review/FIX-PLAN.md (read it). Head under review was 74c3c9a5.

When you are finished, print a single line:
DONE programs-wallet pr=<url-or-none> checks=<pass|fail|not-run> note=<short status>


## This batch

Batch id: `programs-wallet` (batch 2)
Model: fable  Implement effort: high  Review effort: high

Exclusive files:
- `programs/bark-liquidity-controller/controller.localnet.c`
- `programs/bark-liquidity-controller/token.localnet.h` (if 002 needs it)
- `programs/bark-settlement/settlement.localnet.c`
- `packages/frontier-liquidity/src/controller.synthetic.ts`
- `packages/frontier-localnet/src/harness.localnet.ts`
- `packages/frontier-localnet/README.md`
- `docs/frontier/LOCALNET.md`
- `packages/frontier-compliance/src/hooks.ts`
- `packages/frontier-gates/src/cluster.ts`, `keys.ts`, `profile.ts`, `test/guards.test.ts`
- `packages/frontier-wallet/src/gate.ts`, `test/scenario.synthetic.ts`
- `packages/authenticity/src/claims.ts`
- **Do not** take `docs/env.md` (shared with deferred CLI/mainnet findings and edited in #11). Record any profile-variable documentation in the gate/wallet tests or a short note in the PR body instead.
- **Do not** take root `package.json` (programs-005 deferred).

## Task

Open a draft PR into `frontier/round3b-2026-12` that fixes the localnet program and wallet-authority findings at 74c3c9a5. In the paired settlement fixture, opcode 1 must not be able to spend `remaining` and strand units in intake: remove or gate opcode 1 in the `BARK_SETTLEMENT_FIXTURE` build so only the collect-and-forward path can move fee units, and add a host-model or review test that an unauthorized claim cannot block later settlement. Fix the settlement-chain stall where one beneficiary can block every later claim, and the one-unit transfer that voids the principal witness (including the synthetic TypeScript mirror). Bind the localnet validator/RPC/PubSub/faucet to loopback in the harness and correct the docs that call it loopback today. For wallet/gates: an unset `BARK_FRONTIER_PROFILE` must not silently become `test`; the F9 consent cap must be checked against an observed network fee, not only a self-declared figure; `verifyClaim` must not treat a self-asserted claim as valid for an arbitrary mint when the creator is not pinned. Do not edit `docs/env.md` or root `package.json`. These programs are synthetic localnet fixtures; do not widen them toward mainnet. At most two fix rounds. Do not merge.
