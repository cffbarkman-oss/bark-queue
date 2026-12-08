# venues-02-provider-ids-decimals: validate mints before building provider URLs, and stop inventing decimals

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: opus · risk: request integrity next to bearer tokens; evidence correctness
Commit subject: `fix(review-venues-02-provider-ids-decimals): <summary>`

## Goal and why

Four read-only provider adapters in `@bark/venues` have two problems:

- **Unvalidated mints in URLs.** They concatenate a caller-supplied `mint` into URL paths without validation or encoding. Two of them (Birdeye and Fomo) do it right next to a bearer token, so a crafted id can change the path or query sent with the credential.
- **Invented decimals.** When the provider omits decimals, they fill in `0` or `6`, and amounts are then scaled wrongly with no "unknown" mark.

Owner principle: missing evidence never implies safety; unknown stays unknown.

## Finding covered

CLAUDE-decoders-020 (low). Read the report with `git show origin/review/claude-r3b-2026-12:docs/review/CLAUDE-decoders.md`. Locations at review time (`74c3c9a5`; re-locate them, as lines may have moved):

| File | Lines |
| --- | --- |
| `dexscreener.ts` | 101, 123, 143 |
| `birdeye.ts` | 102, 118 |
| `fomo.ts` | 78, 91 |
| `pumpfun.ts` | 81, 92, 129 |

## Files you may change (exactly)

- `packages/venues/src/dexscreener.ts`
- `packages/venues/src/birdeye.ts`
- `packages/venues/src/fomo.ts`
- `packages/venues/src/pumpfun.ts`
- `packages/venues/test/credentials.test.ts`
- `packages/venues/test/dexscreener-pairs.test.ts`
- `packages/venues/test/venues.test.ts`
- `packages/venues/test/identity-observation.synthetic.test.ts`

## Steps

1. **Validate mints.** Find the repository's existing base58 32-byte public-key check, for example in `@bark/solana`, with `git grep -n "isPublicKey\|base58\|PublicKey" -- packages/solana/src`. Use it; do not write a new decoder.

   In each adapter, before any URL is built, reject a `mint` (or pair or pool address) that is not a valid 32-byte base58 key. Use the adapter's existing typed error and do not send the request. Pass the value through `encodeURIComponent` when splicing it into the path, as defence in depth.

   Do not declare a new function whose name starts with a pinned prefix (constraint 2). An inline check, or a helper named like `requireMintKey`, is fine.
2. **Stop inventing decimals.** Where a provider omits decimals, do not substitute `0` or `6`.
   - If the result type already allows `null` or `undefined` for decimals, use that.
   - If it does not, change the field to nullable only when every consumer is inside the files listed above. Find consumers with `git grep -n "\.decimals" -- packages apps`.
   - For any field whose consumers sit outside this item's files, leave it, and list each one (file:line) in the evidence for a follow-up.
3. **Regression checks.** Add them inside existing top-level tests (constraint 1):
   - a mint containing `/`, `?` or `..` is rejected and the injected fetch is not called;
   - for Birdeye and Fomo, the Authorization header is never sent for a rejected id;
   - an omitted decimals field yields unknown, not 0 or 6;
   - a valid mint still produces the same URL as before.

## Non-goals

- `packages/venues/src/http.ts` (`JsonHttpClient`, protected), `jupiter-swap-v2.ts` (protected) and `helius.ts` (owned by `rpc-01-solana-rpc-read-only`).
- Any network call; all tests stay offline with injected fetch.

## Repository constraints (bark-recon; read before editing)

bark-recon's gates regenerate committed documents that open draft PRs #11/#12 also change, and some paths are protected. This item must leave all of them byte-for-byte unchanged:

1. **Package index and test counts.** No change to `docs/package-index.md`, `README.md` or the count lines in `docs/architecture.md`, `docs/research/bark-map.md` and `docs/state-of-the-project.md`. `scripts/index.mjs` counts top-level `test(`, `test.todo(`, `test.skip(` and `test.only(` lines in `packages/*/test/*.test.ts`, and lists every exported name. So:
   - add regression checks inside an existing, relevant top-level test (extra assertions, or `await t.test("...", ...)` subtests), not as new top-level tests;
   - add, rename or remove no exported name of any package entrypoint. New helpers stay module-private.
2. **Attack surface.** No change to `docs/review/attack-surface.md` (`node scripts/review-surface.mjs --check`). Per file, it pins:
   - the line of every `process.env` read, every filesystem call and every literal network host;
   - every declared function named `parse*`, `decode*`, `validate*`, `sanitize*`, `normalize*`, `encode*`, `scan*`, `readJson*`, `readBody*`, `assertValid*` or `matchRoute*`;
   - which primitive kinds a file uses (`JSON.parse`, `JSON.stringify`, `BigInt`, `URL`, `Buffer.from`, `Number.parseInt`, `TextDecoder`, `.json()`, `.text()` and similar).

   Do not introduce a primitive kind (for example `URL` or `Buffer.from`) into a file that does not already use it.
3. **Frontier TODOs.** No change to `docs/frontier-todos.md` (`node scripts/frontier-todos.mjs --check`). Do not shift a line carrying a frontier TODO marker.
4. **Privacy data map.** No change to `docs/privacy-data-map.md` (`node scripts/privacy-data-map.mjs`). Add no new stored collection: no Map/Set/array fields or variables named like stores, caches, state, journals or records.
5. **Protected paths.** No protected-region change (`node scripts/check-protected.mjs`). Do not edit `docs/audit/`, `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`.

If the correct fix genuinely needs one of these to change, do not rename or restructure code just to dodge an inventory. Stop, leave the worktree clean, and say in your final answer which generated file would change and why.

## DONE when

All of these pass in the worktree, and `git status --porcelain` is empty afterwards (`dist/` and `node_modules/` stay untracked):

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/venues/dist/test/credentials.test.js packages/venues/dist/test/dexscreener-pairs.test.js packages/venues/dist/test/venues.test.js packages/venues/dist/test/identity-observation.synthetic.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- Finding ID: decoders-020.
- The validator reused, and the adapters now guarded.
- Decimals fields made nullable, and any left for follow-up (with file:line).
- The tests extended, and the commands run with their results.
- "Same-model review only; not an audit."
