# pnl-01-quote-denomination: PnL must not net or sum different quote assets as one unit

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: fable · risk: money-display correctness
Commit subject: `fix(review-pnl-01-quote-denomination): <summary>`

## Goal and why

`computePosition` (`packages/pnl/src/pnl.ts`) nets fills quoted in different assets. For example, it subtracts lamports of SOL cost from micro-USDC proceeds and returns `realizedPnl: -850000000n` with no flag. Then:

- `walletLeaderboard` ranks wallets on that number;
- `/wallets/:address` sums it across mints;
- the PnL card marks results provisional only for unknown fill order, not for sells that exceed recorded buys (`oversold`), and shows `Unrealized 0` when no prices were given.

Each of these presents a number that is in no unit as exact. Owner principle: missing evidence never implies safety, and a computation that cannot be done must be shown as unavailable, not as a value. The CLI already refuses mixed denominations (`packages/cli/src/commands/fill-input.ts`, "mixed quote denominations cannot be aggregated by this report"), so the pattern exists.

## Findings covered

- CLAUDE-money-curve-004 (medium): `docs/review/CLAUDE-money-curve.md`.
- CLAUDE-server-api-006 (medium): `docs/review/CLAUDE-server-api.md`.
- CLAUDE-web-embed-cli-005 (medium): `docs/review/CLAUDE-web-embed-cli.md`.
- Related audit residuals: AUD-021, AUD-053, AUD-054.

Read the reports with `git show origin/review/claude-r3b-2026-12:docs/review/<file>`. The review also left failing evidence tests at `review-tests/money-curve/CLAUDE-money-curve-004.review.test.mjs` on that branch; use them as a reference for the scenario, but do not add `review-tests/` files in this item. The review was at `74c3c9a5`, so re-locate lines.

## Files you may change (exactly)

- `packages/pnl/src/pnl.ts`
- `packages/pnl/src/leaderboard.ts`
- `packages/pnl/src/card.ts`
- `packages/pnl/test/pnl.test.ts`
- `packages/pnl/test/leaderboard.test.ts`
- `packages/pnl/test/card.test.ts`
- `packages/cli/src/commands/pnlcard.ts`
- `packages/cli/test/pnl-order.test.ts`
- `packages/server/src/server.ts`: only the `/wallets/:address` route block (about lines 896–930 at the review). This item is the first of two queue items that edit `server.ts`; `server-01-ratelimit-history-routes` comes after it.
- `packages/server/test/server.test.ts`: append assertions inside existing tests below its pinned `process.env` lines (27, 28, 31, 32). Do not move those lines.

## Steps

1. Define the quote identity of a fill as the pair (`quoteMint`, `quoteDecimals`). Check how fills without `quoteMint` arise (`packages/pnl/src/fills.ts`, `fillsFromEvents`), and treat "absent" as its own identity, never as a match for a known one.
2. In `computePosition`, refuse with the existing `PnlError` when the selected fills carry more than one quote identity, mirroring the existing refusal for `quoteMint === "unknown"` (about `pnl.ts:143`). Do not change the function's signature or exported types beyond what that needs.
3. In `walletLeaderboard`:
   - a mint whose position is refused contributes no PnL and sets `incomplete: true`;
   - if a wallet's counted positions span more than one quote identity, set `incomplete: true` as well.

   Update the `incomplete` doc comment to name both reasons. Do not change ranking order rules beyond this.
4. In the `/wallets/:address` route:
   - catch the refusal per mint, so one mixed mint cannot fail the request; exclude that mint from the total;
   - add `missing` entries for "exact PnL (mixed quote denominations)" and, when any position is `oversold`, "exact PnL (sells exceed recorded buys)";
   - if the remaining positions span more than one quote identity, add a `missing` entry saying the total is not in a single unit.

   Do not change the response field names or types. If the honest fix needs a response-shape change (for example per-denomination totals), check whether `packages/api` route schemas or `docs/openapi.json` would change. If they would, do the `missing`-entry fix only and say so in the evidence.
5. In `card.ts`, treat `oversold` like `orderUnknown` (the title reads "Provisional PnL", with a visible reason line). Show `Unrealized` as unknown, not `0`, when any open position has no price. In `pnlcard.ts`, keep passing no prices, but make the output honest about that.
6. Regression checks, inside existing top-level tests (constraint 1):
   - a SOL-bought and USDC-sold position is refused;
   - a leaderboard wallet with mixed quotes is `incomplete`;
   - `/wallets/:address` with a mixed mint returns 200 and names the gap in `missing`, including `oversold`;
   - the card shows provisional for `oversold`, and an unknown unrealised value when unpriced;
   - single-denomination results are unchanged.

## Non-goals

- Per-denomination reporting across the whole package (`reporting-cost.ts` already does this; do not refactor it).
- Price sources, unrealised valuation, fee or cost logic.
- Any other `server.ts` route (rate limit, history, orders: `server-01-ratelimit-history-routes`).

## Repository constraints (bark-recon; read before editing)

bark-recon's gates regenerate committed documents that open draft PRs #11/#12 also change, and some paths are protected. This item must leave all of them byte-for-byte unchanged:

1. **Package index and test counts.** No change to `docs/package-index.md`, `README.md` or the count lines in `docs/architecture.md`, `docs/research/bark-map.md` and `docs/state-of-the-project.md`. `scripts/index.mjs` counts top-level `test(`, `test.todo(`, `test.skip(` and `test.only(` lines in `packages/*/test/*.test.ts`, and lists every exported name. So:
   - add regression checks inside an existing, relevant top-level test (extra assertions, or `await t.test("...", ...)` subtests), not as new top-level tests;
   - add, rename or remove no exported name of any package entrypoint (new helpers stay module-private).
2. **Attack surface.** No change to `docs/review/attack-surface.md` (`node scripts/review-surface.mjs --check`). Per file, it pins:
   - the line of every `process.env` read, every filesystem call and every literal network host;
   - every declared function named `parse*`, `decode*`, `validate*`, `sanitize*`, `normalize*`, `encode*`, `scan*`, `readJson*`, `readBody*`, `assertValid*` or `matchRoute*`;
   - which primitive kinds a file uses (`JSON.parse`, `JSON.stringify`, `BigInt`, `URL`, `Buffer.from`, `Number.parseInt`, `TextDecoder`, `.json()`, `.text()` and similar).

   `server.ts` has a pinned `process.env` read at line 293. Your edits are below it, so that line must not move.
3. **Frontier TODOs.** No change to `docs/frontier-todos.md` (`node scripts/frontier-todos.mjs --check`): do not shift a line carrying a frontier TODO marker.
4. **Privacy data map.** No change to `docs/privacy-data-map.md` (`node scripts/privacy-data-map.mjs`). Add no new stored collection: no Map/Set/array fields or variables named like stores, caches, state, journals or records.
5. **Protected regions.** No protected-region change (`node scripts/check-protected.mjs`). Do not edit `docs/audit/`, `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`.

If the correct fix genuinely needs one of these to change, do not rename or restructure code just to dodge an inventory. Stop, leave the worktree clean, and say in your final answer which generated file would change and why.

## DONE when

All of these pass in the worktree, and `git status --porcelain` is empty afterwards (`dist/` and `node_modules/` stay untracked):

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/pnl/dist/test/pnl.test.js packages/pnl/dist/test/leaderboard.test.js packages/pnl/dist/test/card.test.js packages/cli/dist/test/pnl-order.test.js packages/server/dist/test/server.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- The three finding IDs, plus before and after for the review's scenario:
  - SOL buy and USDC sell: before `-850000000n` with no flag; after, refused or flagged.
  - The `/wallets` `missing` list: before and after.
- Whether the response shape changed (it should not), and why.
- Tests extended; commands run and their results.
- "Same-model review only; not an audit; display and reporting fix, no funds move."
