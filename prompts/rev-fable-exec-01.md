# rev-fable-exec-01: post-merge Fable review of bark-recon #48 (exec-01, owner pick K9)

Repo: bark-recon · kind: research (report only) · model: Fable 5.2 high (Fable only: this item waits for the Fable reset, no Opus fallback)
Report: the path the runner gives you.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (afternoon picks K1–K10)"; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet sends, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

bark-recon #48 (`exec-01-keeper-market-mint`, the execution-003 follow-up: the keeper must never fire one token's order on another token's price) was reviewed Opus + Opus during the Fable fallback and merged at 2026-12-09 00:12Z (merge commit `821ddd97`), before P4 (9 Dec 02:45) required one extra Fable review for money, wallet, on-chain and authority items. K9 (9 Dec afternoon) orders this review after the fact.

## Scope

Read the change at `git -C /home/bark/code/bark-recon show 821ddd979d5059ce8e3423e819d0a9df076425fb` and the current trunk `origin/frontier/round3b-2026-12` versions of: `packages/orders/src/keeper.ts`, `packages/orders/src/orders.ts`, `packages/runner/src/market.ts`, `packages/integration/src/scenario.ts`, their tests, `review-tests/execution/CLAUDE-execution-003.review.test.mjs`, `CLAUDE-execution-009.review.test.mjs` and the `docs/audit/protected-changes.md` rows it added. Work in a scratch clone under `$TMPDIR`; build and run the orders, runner and integration tests there.

## What to check

1. Can the keeper still fire an order on another token's price, a stale price, a price from the wrong venue or decimals, or a missing price (missing evidence must never read as a trigger or as safety)?
2. Are the new tests real (they fail without the fix), and do they cover mint mismatch, missing market, equal-price ties and decimals?
3. B1 (no custody): does any path execute without the user's signature, or present a stop as protection?
4. Did the change alter any fee amount, rate or split? (It must not.)

## Rules

- Read-only: change no tracked file, commit nothing, open no PR. Deliverable: the Markdown report.
- Cite `path:line` at the commit you read. Rate each defect frequency × severity (below 5 = file-only).
- First line: `REVIEW exec-01 blocking=<n> high=<n> file-only=<n>`. Propose a follow-up queue row (id, repo, areas, model) for each blocking or high finding.
