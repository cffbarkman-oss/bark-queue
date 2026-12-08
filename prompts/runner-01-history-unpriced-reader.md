# runner-01-history-unpriced-reader: one unpriced trade must not kill a mint's chart; the journal size bound must apply to the tail

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: opus · risk: read-path availability and freshness
Commit subject: `fix(review-runner-01-history-unpriced-reader): <summary>`

## Goal and why

Two read-path defects make the server show wrong or no data:

1. **Unpriced trades.** The indexer deliberately emits trades with `price: null` when the quote is unknown.
   - In `packages/runner/src/history-read.ts`, `chartTrade` throws on such a row. The caller counts it as an invalid trade, and then `candlePage` throws "chart history unavailable" for the whole mint, permanently. A second quote denomination does the same.
   - In `packages/stream/src/trades.ts`, `tradesFromEvents` throws on such a row, failing the whole batch.

   One unpriced row should be skipped and counted, not take the chart down.
2. **Journal size bound.** In `packages/runner/src/store.ts`, a separate reader refuses to refresh once the journal's *total* size exceeds 16 MiB (`MAX_REFRESH_BYTES`, about line 113, checked about line 222). After about 56,000 trades, a split writer/reader deployment stays stale for good. The bound is meant to protect against one unbounded read, so it belongs on the appended tail.

This item fixes the runner and stream side. The HTTP mapping is done by `server-01-ratelimit-history-routes`, which depends on this item.

## Findings covered

- CLAUDE-server-api-004 (medium), runner part: `docs/review/CLAUDE-server-api.md`.
- CLAUDE-server-api-005 (medium), store part: same report.
- CLAUDE-decoders-021 (low): `docs/review/CLAUDE-decoders.md`.
- Related: AUD-021, AUD-064.

Read the reports with `git show origin/review/claude-r3b-2026-12:docs/review/<file>` (reviewed at `74c3c9a5`; re-locate lines).

## Files you may change (exactly)

- `packages/runner/src/history-read.ts`
- `packages/runner/src/store.ts`
- `packages/stream/src/trades.ts`
- `packages/runner/test/store-freshness.synthetic.test.ts`
- `packages/stream/test/stream.test.ts`

## Steps

1. **history-read.ts.**
   - Treat a trade with `price === null` as *unpriced*: exclude it from candles and count it in its own counter, next to `invalidTrades` in the per-mint data. Malformed trades stay invalid.
   - `candlePage` must no longer fail for unpriced rows alone.
   - When a mint has more than one quote denomination, keep refusing to merge them into one series. Raise a distinguishable, typed condition that the HTTP layer can map to "chart unavailable for this mint" (for example an existing error class with a specific message or code that the module already exports). Do not use a generic `Error` that maps to 500.
   - If the page result type has a place to carry the unpriced count (or an existing coverage/omitted field), use it. Otherwise add a field to the existing result interface; that is not a new exported name.
   - `store.ts` has the same `price === null` throw (about line 829 at the time of planning). Check what that path feeds. If it feeds chart or candle reads, apply the same skip-and-count rule. If it guards a write or another contract, leave it and say why in the evidence.
2. **stream/trades.ts.**
   - `tradesFromEvents` skips unpriced trade events instead of throwing. `tradeFromEvent` keeps refusing a single non-positive price.
   - Document in the function comment how a caller gets the skipped count (for example: trade events in, minus trades out).
   - Do not add a new exported function.
3. **store.ts.**
   - Apply `MAX_REFRESH_BYTES` to the bytes appended since the last stamp (the tail), not to the total file size.
   - Keep the startup/recovery path's existing whole-journal scan rules.
   - Keep the existing identity and truncation checks (a shrink or a different file still marks the view stale).
   - If the reader currently re-reads from offset 0 on refresh, make it read from the previous end and verify only what is needed to detect a rewritten prefix, using what the module already records.
   - Keep the `MAX_REFRESH_BYTES` declaration on its line. Do not move the frontier TODO marker at about line 709: put any new helper code after it, or edit in place.
4. **Regression checks**, inside existing top-level tests (constraint 1):
   - A mint with one unpriced trade still returns candles, plus the unpriced count.
   - A mint with two denominations raises the typed unavailable condition.
   - `tradesFromEvents` with one unpriced event returns the others.
   - A journal whose total exceeds 16 MiB still refreshes when the tail is small, and is marked stale when a single tail exceeds the bound. Use a small injected bound if the module allows; otherwise generate the file in a temp directory and remove it.

## Non-goals

- HTTP status, stale headers and routes in `packages/server/` (that is `server-01-ratelimit-history-routes`).
- Per-denomination charting (a later design question; mention it in the evidence).
- `packages/indexer/` (open PR #11 touches it).

## Repository constraints (bark-recon; read before editing)

bark-recon's gates regenerate committed documents that open draft PRs #11/#12 also change, and some paths are protected. This item must leave all of them byte-for-byte unchanged:

1. **Package index and test counts.** No change to `docs/package-index.md`, `README.md` or the count lines in `docs/architecture.md`, `docs/research/bark-map.md` and `docs/state-of-the-project.md`. `scripts/index.mjs` counts top-level `test(`, `test.todo(`, `test.skip(` and `test.only(` lines in `packages/*/test/*.test.ts`, and lists every exported name. So:
   - add regression checks inside an existing, relevant top-level test (extra assertions, or `await t.test("...", ...)` subtests), not as new top-level tests;
   - add, rename or remove no exported name of any package entrypoint (new helpers stay module-private).
2. **Attack surface.** No change to `docs/review/attack-surface.md` (`node scripts/review-surface.mjs --check`). Per file, it pins:
   - the line of every `process.env` read, every filesystem call and every literal network host;
   - every declared function named `parse*`, `decode*`, `validate*`, `sanitize*`, `normalize*`, `encode*`, `scan*`, `readJson*`, `readBody*`, `assertValid*` or `matchRoute*`;
   - which primitive kinds a file uses (`JSON.parse`, `JSON.stringify`, `BigInt`, `URL`, `Buffer.from`, `Number.parseInt`, `TextDecoder`, `.json()`, `.text()` and similar).

   `store.ts` makes filesystem calls. Add no new kind of filesystem call, and run the check after editing; if it reports a moved line, restore the line position.
3. **Frontier TODOs.** No change to `docs/frontier-todos.md` (`node scripts/frontier-todos.mjs --check`). Do not shift a line carrying a frontier TODO marker; `store.ts` has one at about line 709.
4. **Privacy data map.** No change to `docs/privacy-data-map.md` (`node scripts/privacy-data-map.mjs`). Add no new stored collection: no Map/Set/array fields or variables named like stores, caches, state, journals or records. A counter field is fine.
5. **Protected regions.** No protected-region change (`node scripts/check-protected.mjs`). Do not edit `docs/audit/`, `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`. `packages/runner/src/market.ts` is protected; do not touch it.

If the correct fix genuinely needs one of these to change, do not rename or restructure code just to dodge an inventory. Stop, leave the worktree clean, and say in your final answer which generated file would change and why.

## DONE when

All of these pass in the worktree, and `git status --porcelain` is empty afterwards (`dist/` and `node_modules/` stay untracked):

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/runner/dist/test/store-freshness.synthetic.test.js packages/stream/dist/test/stream.test.js
node --test --test-reporter=tap packages/runner/dist/test/*.test.js packages/server/dist/test/candles-http.synthetic.test.js packages/server/dist/test/history-window.synthetic.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- Finding IDs: server-api-004 (runner part), server-api-005 (store part) and decoders-021.
- How the unpriced count is exposed.
- The typed condition for mixed denominations, named so that `server-01` can map it.
- The new tail-bound rule, with the before/after reproduction (about 17 MiB journal, small tail).
- Tests extended; commands and results.
- "Same-model review only; not an audit."
