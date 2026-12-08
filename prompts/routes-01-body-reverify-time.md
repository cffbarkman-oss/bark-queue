# routes-01-body-reverify-time: re-check API keys with a fresh clock after the request body arrives

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: opus · risk: authorisation timing (no funds)
Commit subject: `fix(review-routes-01-body-reverify-time): <summary>`
Depends on: `rf-lexical-filter` (it owns `packages/server/src/routes/` until it merges).

## Goal and why

Two route handlers check API keys against the wrong time.

- **Social handler.** It re-verifies the API key after awaiting the request body, but uses the time captured when the request started. A key that expired, or was revoked by expiry, during a slow upload still passes.
- **Market admin POST.** It verifies the key once, before reading the body, and never again before the effect.

The window is bounded by the request timeout, but a write should be authorised at the moment it takes effect.

## Finding covered

CLAUDE-server-api-014 (info; kept after triage because a write authorised after key expiry is a real, if narrow, authorisation gap and the fix is small). Read the report with `git show origin/review/claude-r3b-2026-12:docs/review/CLAUDE-server-api.md`. Locations at the reviewed commit `74c3c9a5` (re-locate them after `rf-lexical-filter` merges):

- `packages/server/src/routes/social/http.ts`, around line 510;
- `packages/server/src/routes/market/http.ts`, around lines 237 and 267.

## Files you may change (exactly)

- `packages/server/src/routes/social/http.ts`
- `packages/server/src/routes/market/http.ts`
- `packages/server/test/social-http.synthetic.test.ts`
- `packages/server/test/market.test.ts`

## Steps

1. Find how each handler gets the current time, for example `ctx.now()` or an injected clock. Do not add a new clock source.
2. **Social handler.** Re-verify with a fresh reading of that clock after the last `await` (body read and any lookup) and immediately before the effect.
3. **Market admin POST.** Verify again with a fresh clock after the body is read and before the effect. Keep the first, early check so unauthenticated callers still fail fast.
4. Both handlers keep their current error responses. An expired key returns exactly what an expired key returns today.
5. **Regression checks**, inside existing top-level tests (see constraint 1). Use an injected clock that advances past the key's expiry while the body is awaited:
   - the social write is refused and no post is stored;
   - the market admin effect is refused;
   - with a non-expiring key, both still succeed.

## Non-goals

- The lexical-filter changes made by `rf-lexical-filter`.
- Rate limits and `server.ts` (`server-01-ratelimit-history-routes`).
- Key storage or revocation (held as `prot-05-auth-key-hardening`).

## Repository constraints (bark-recon; read before editing)

bark-recon's gates regenerate committed documents that open draft PRs #11/#12 also change, and some paths are protected. This item must leave all of them byte-for-byte unchanged:

1. **Package index and test counts.** No change to `docs/package-index.md`, `README.md` or the count lines in `docs/architecture.md`, `docs/research/bark-map.md` and `docs/state-of-the-project.md`. `scripts/index.mjs` counts top-level `test(`, `test.todo(`, `test.skip(` and `test.only(` lines in `packages/*/test/*.test.ts`, and lists every exported name. So:
   - add regression checks inside an existing, relevant top-level test (extra assertions, or `await t.test("...", ...)` subtests), not as new top-level tests;
   - add, rename or remove no exported name of any package entrypoint.
2. **Attack surface.** No change to `docs/review/attack-surface.md` (`node scripts/review-surface.mjs --check`). Per file, it pins:
   - the line of every `process.env` read, every filesystem call and every literal network host;
   - every declared function named `parse*`, `decode*`, `validate*`, `sanitize*`, `normalize*`, `encode*`, `scan*`, `readJson*`, `readBody*`, `assertValid*` or `matchRoute*`;
   - which primitive kinds a file uses;
   - routes.

   `test/social-http.synthetic.test.ts` has pinned `process.env` lines 381, 382, 384 and 398. Add test code only after line 398, or inside a test above line 381 without changing the line count above 381.
3. **Frontier TODOs.** No change to `docs/frontier-todos.md` (`node scripts/frontier-todos.mjs --check`). Do not shift a line carrying a frontier TODO marker.
4. **Privacy data map.** No change to `docs/privacy-data-map.md` (`node scripts/privacy-data-map.mjs`). Add no new stored collection: no Map/Set/array fields or variables named like stores, caches, state, journals or records.
5. **Protected regions.** No protected-region change (`node scripts/check-protected.mjs`). Do not edit `docs/audit/`, `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`.

If the correct fix genuinely needs one of these to change, do not rename or restructure code just to dodge an inventory. Stop, leave the worktree clean, and say in your final answer which generated file would change and why.

## DONE when

All of these pass in the worktree, and `git status --porcelain` is empty afterwards (`dist/` and `node_modules/` stay untracked):

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/server/dist/test/social-http.synthetic.test.js packages/server/dist/test/market.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- The finding ID: server-api-014.
- The clock source used, and the exact point of the second verification in each handler.
- The tests extended, and the commands run with their results.
- "Same-model review only; not an audit."
