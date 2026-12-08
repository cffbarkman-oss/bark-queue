# server-01-ratelimit-history-routes: fair rate limiting, honest chart and stale answers, and no-store on order reads

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: opus · risk: availability and freshness of the read API
Commit subject: `fix(review-server-01-ratelimit-history-routes): <summary>`
Depends on: `pnl-01-quote-denomination` and `runner-01-history-unpriced-reader` (both must be merged first; this item edits the same `server.ts` after them).

## Goal and why

`packages/server/src/server.ts` has three read-API problems found by review:

- **One shared global rate limit.** The global 6,000-per-minute bucket is consumed before routing or authentication. Anonymous callers share one bucket per route, and the optional per-IP bucket is consumed after the shared ones. One unauthenticated client at about 100 requests per second gets everyone, including authenticated callers, answered with 429.
- **Chart and staleness answers.** When the runner cannot build a chart (unpriced or mixed-denomination trades), the HTTP layer answers 500 and the whole token page, including its risk and evidence panels, is lost. After `runner-01-history-unpriced-reader`, the runner raises a typed "chart unavailable" condition instead; this item maps it. Separately, when the separate reader serves an old view, history routes mark it stale, but `/wallets/:address`, `/launches`, `/tokens/search` and `/tokens/:mint/metrics` present old figures as current.
- **Order reads.** The order read returns the stored record without `cache-control: no-store`.

## Findings covered

From `docs/review/CLAUDE-server-api.md`. Read it with `git show origin/review/claude-r3b-2026-12:docs/review/CLAUDE-server-api.md`. The review was against `74c3c9a5`, so re-locate every line before editing.

- CLAUDE-server-api-007 (medium): rate-limit order. `server.ts` around 490–494, `rate-limit.ts` around 117–132, `limit-policy.ts` around 240.
- CLAUDE-server-api-004 (medium): HTTP part, for candles, `chart.svg`, `/tokens/:mint` and the page routes.
- CLAUDE-server-api-005 (medium): HTTP part. Stale marker and `no-store` on every route that reads the possibly-stale view.
- CLAUDE-server-api-008 (low): **`no-store` part only.** Binding orders to a principal touches the protected `packages/execution/` package and is held as `prot-01-execution-state-lows`.

## Files you may change (exactly)

- `packages/server/src/server.ts`. Only the rate-limit block, the history/candle/token/page routes, the four routes named above, the orders read route and the `/wallets/:address` stale marker. The pinned `process.env` read at line 293 must not move, so keep edits above it line-neutral.
- `packages/server/src/rate-limit.ts`
- `packages/api/src/limit-policy.ts`. Only if consumption order or reserved capacity cannot be done in `rate-limit.ts`. Do not change any declared limit number.
- `packages/server/test/rate-limit.synthetic.test.ts`
- `packages/server/test/candles-http.synthetic.test.ts`
- `packages/server/test/history-window.synthetic.test.ts`
- `packages/server/test/http-security.synthetic.test.ts`
- `packages/server/test/server.test.ts`. Its `process.env` lines 27, 28, 31 and 32 are pinned, so append below them only.
- `packages/api/test/limit-policy.synthetic.test.ts`

## Steps

1. **Rate limit.** Change consumption so that:
   - the per-peer (per-IP) bucket, when configured, is checked and consumed before any shared bucket;
   - a request refused by a narrower bucket consumes nothing from the wider ones (check first, then consume);
   - authenticated principals cannot be starved by anonymous traffic. Either give anonymous traffic its own share of the global budget or have it never consume the authenticated share, using the existing policy values.

   The default per-IP table is empty. Do not invent limit numbers. Report it in the evidence as a deployment decision.
2. **Chart unavailable.** Map the runner's typed condition (from `runner-01`; read its merged code) to a non-500 answer:
   - The candle and `chart.svg` routes return the server's existing "unavailable" style, with a reason. Check how other routes report unavailable data and reuse that pattern.
   - `/tokens/:mint` and the page route keep every other panel and mark the chart part unavailable.
   - Unpriced trades counted by the runner appear in the response's existing coverage or omitted fields.
3. **Stale marker.** Give `/wallets/:address`, `/launches`, `/tokens/search` and `/tokens/:mint/metrics` the same stale marker the history routes already use (header and field) and `cache-control: no-store` whenever the view may be stale.
4. **Order read.** Add `cache-control: no-store` to the order read response. Do not change its body.
5. **Regression checks**, inside existing top-level tests (see constraint 1):
   - An anonymous flood leaves the authenticated principal answered.
   - A refused peer does not drain the shared bucket.
   - An unpriced trade no longer 500s the four token routes.
   - The four routes carry the stale marker when the reader is stale.
   - The order read has `no-store`.

## Non-goals

- Changing declared limit-policy numbers or the route table in `packages/api/src/routes.ts`.
- Binding orders to principals and closed order DTOs (held as `prot-01-execution-state-lows`).
- Anything in `packages/runner/` (done by `runner-01`), or the PnL logic of `/wallets/:address` (done by `pnl-01`).
- Per-denomination charts.

## Repository constraints (bark-recon; read before editing)

bark-recon's gates regenerate committed documents that open draft PRs #11/#12 also change, and some paths are protected. This item must leave all of them byte-for-byte unchanged:

1. **Package index and test counts.** No change to `docs/package-index.md`, `README.md` or the count lines in `docs/architecture.md`, `docs/research/bark-map.md` and `docs/state-of-the-project.md`. `scripts/index.mjs` counts top-level `test(`, `test.todo(`, `test.skip(` and `test.only(` lines in `packages/*/test/*.test.ts`, and lists every exported name. So:
   - add regression checks inside an existing, relevant top-level test (extra assertions, or `await t.test("...", ...)` subtests), not as new top-level tests;
   - add, rename or remove no exported name of any package entrypoint (new helpers stay module-private).
2. **Attack surface.** No change to `docs/review/attack-surface.md` (`node scripts/review-surface.mjs --check`). Per file, it pins:
   - the line of every `process.env` read, every filesystem call and every literal network host;
   - every declared function named `parse*`, `decode*`, `validate*`, `sanitize*`, `normalize*`, `encode*`, `scan*`, `readJson*`, `readBody*`, `assertValid*` or `matchRoute*`;
   - which primitive kinds a file uses (`JSON.parse`, `JSON.stringify`, `BigInt`, `URL`, `Buffer.from`, `Number.parseInt`, `TextDecoder`, `.json()`, `.text()` and similar);
   - HTTP routes, CLI commands and env names.

   Add no route.
3. **Frontier TODOs.** No change to `docs/frontier-todos.md` (`node scripts/frontier-todos.mjs --check`). Do not shift a line carrying a frontier TODO marker.
4. **Privacy data map.** No change to `docs/privacy-data-map.md` (`node scripts/privacy-data-map.mjs`). Add no new stored collection: no Map/Set/array fields or variables named like stores, caches, state, journals or records.
5. **Protected regions.** No protected-region change (`node scripts/check-protected.mjs`). Do not edit `docs/audit/`, `docs/handoff/`, `docs/env.md`, `docs/openapi.json`, root `package.json` or `.github/`.

If the correct fix genuinely needs one of these to change (for example a documented response field in `docs/openapi.json`), do not rename or restructure code just to dodge an inventory. Stop, leave the worktree clean, and say in your final answer which generated file would change and why.

## DONE when

All of these pass in the worktree, and `git status --porcelain` is empty afterwards (`dist/` and `node_modules/` stay untracked):

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/server/dist/test/rate-limit.synthetic.test.js packages/server/dist/test/candles-http.synthetic.test.js packages/server/dist/test/history-window.synthetic.test.js packages/server/dist/test/http-security.synthetic.test.js packages/server/dist/test/server.test.js packages/api/dist/test/limit-policy.synthetic.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- Finding IDs: server-api-007, -004 HTTP part, -005 HTTP part and -008 `no-store` part. Note that the order binding is held as prot-01.
- The new consumption order in a few lines.
- The status codes and bodies, before and after, for an unpriced trade on the four token routes.
- The routes that now carry the stale marker.
- "Default per-IP limits remain empty: deployment decision."
- The tests you extended, and the commands you ran with their results.
- "Same-model review only; not an audit."
