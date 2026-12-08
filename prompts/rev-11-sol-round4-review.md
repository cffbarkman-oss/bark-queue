# rev-11-sol-round4-review: fresh review of bark-recon PR #11 (Sol round 4)

Repo: bark-recon · kind: research (report only) · model: Opus 5.5 high · risk: HIGH (money oracles, on-chain decoders)

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

PR #11 (`frontier/round4-sol-2026-12` → `frontier/round3b-2026-12`, 150 files, +124,787 lines of which about 121k are docs/oracle vectors, no reviews yet) must be folded before the queue can touch the generated docs and the pump packages (owner picks I8, Q2). `fold-11-sol-round4` fixes the blocking findings afterwards.

## Scope

The whole #11 diff, weighted to code: `packages/pumpfun/` (12 files), `packages/pumpswap/` (8), `indexer` (3), `projection` (4), `eval`, `bags`, `labels`, `scripts/oracle-diff*.mjs`, `scripts/decoder-contracts.mjs`, `scripts/runner-preflight.mjs`, `docs/oracles/staged/` (money oracles: test-only, independently authored per 5 Dec N8), root `package.json`. Skim the generated docs only for consistency with their generators.

Fetch: `git -C <your worktree> fetch -q origin frontier/round4-sol-2026-12`; diff against `origin/frontier/round3b-2026-12`. You may check it out detached in your worktree and run targeted tests. Commit nothing.

## What to check

1. Oracles (`docs/oracles/staged/`): independence from the code under test (5 Dec N8: test-only, not qualification artefacts), exact rational arithmetic, vectors that can actually fail.
2. Decoders: SOL-on-base pool orientation, failed-transaction semantics, router attribution (cross-check `/home/bark/code/bark-queue/reports/2026-12-08/research-03-test-gap-pump-decoders.md` F1, F5, F9: does #11 fix or worsen them?).
3. `package.json` script changes: nothing that runs network, mainnet or signing in `npm test`/`check`.
4. Gates on the PR head: run `npm run check` once; list every red gate with its first error line.

## Research rules

- Read-only: change no tracked file, commit nothing, open no PR. Your deliverable is the Markdown report at the path the runner gives you.
- Cite every claim with `path:line` (and branch or SHA) or a URL with its access date. Mark anything you could not verify as **unverified**.
- End with "Suggested next steps": proposed queue items (id, repo, areas, model tier, why). Proposals only; nothing is queued by you.
- Rate each defect: frequency 1-10 × severity 1-10; below 5 is "file-only" (owner rule 29 Oct).

## Report format

Findings table `id | severity | file:line on the PR head | issue | fix needed | must fix before fold?` with ids `rev11-NNN`, a fold verdict, and a "Needs Charlie" section.
