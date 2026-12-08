# venues-01-quote-risk-decode: fix three venue decoders that turn missing or misread data into "safe" values

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: opus · risk: evidence correctness (read-only data)
Commit subject: `fix(review-venues-01-quote-risk-decode): <summary>`

## Goal and why

Three read-only venue adapters in `@bark/venues` produce wrong evidence:

- **Raydium CLMM.** `raydium-clmm.ts` reads the pool `status` byte at offset 397, which is the first byte of `reward_infos[0]`. The status byte in the `PoolState` layout is at 389, so a disabled pool can read as enabled.
- **GoPlus.** `goplus.ts` turns an absent `transfer_fee` or `transfer_hook` into "none" and emits no risk factor. The authority fields in the same function correctly become unknown, so these two are inconsistent with them.
- **Jupiter swap v1.** `jupiter-swap.ts` (`quote`, `parseQuote`) never checks the response's mints, amount, swap mode and slippage against the request. It also turns missing monetary fields into `0n`, `""` or `ExactIn`.

Owner principle: missing evidence never implies safety; unknown, unavailable and observed stay separate states. A quote must describe the trade that was asked for.

## Findings covered

From `docs/review/CLAUDE-decoders.md`, which you can read with `git show origin/review/claude-r3b-2026-12:docs/review/CLAUDE-decoders.md`. The review was at `74c3c9a5`, so re-locate the lines.

- CLAUDE-decoders-009 (medium): `raydium-clmm.ts` around old line 80, and the test pin `raydium-clmm.test.ts:17`.
- CLAUDE-decoders-011 (medium): `goplus.ts` around old lines 103–104 and 180–195.
- CLAUDE-decoders-012 (medium), **v1 only**: `jupiter-swap.ts` `quote` and `parseQuote`. The v2 half (`jupiter-swap-v2.ts`) is a protected region and is held as `prot-07-jupiter-v2-binding`.

## Files you may change (exactly)

- `packages/venues/src/raydium-clmm.ts`
- `packages/venues/src/goplus.ts`
- `packages/venues/src/jupiter-swap.ts`
- `packages/cli/src/commands/basis.ts` (only if it consumes a field whose type becomes nullable)
- `packages/venues/test/raydium-clmm.test.ts`
- `packages/venues/test/raydium-clmm-live.test.ts`
- `packages/venues/test/decoder-validation.synthetic.test.ts`
- `packages/venues/test/jupiter-swap.test.ts`

## Steps

1. **CLMM.**
   - Re-derive the `PoolState` field offsets from the layout the module cites (the field widths must sum to the 1544-byte account size). Confirm that `status` is at 389 and is followed by 7 padding bytes.
   - Read `status` at 389.
   - In the existing tests, build a buffer with different values at 389 and 397 and assert the decoder reads 389. Update the live-fixture pin (`raydium-clmm-live.test.ts`) only if its recorded bytes prove the new offset.
   - If your derivation disagrees with the review, stop and report both derivations instead of editing.
2. **GoPlus.**
   - Distinguish three cases for `transfer_fee` and `transfer_hook`: field absent or malformed; observed empty; observed present.
   - Absent or malformed must emit a factor with `severity: null` (unknown), following the existing unknown-authority handling in the same function.
   - Observed empty stays "no factor".
3. **Jupiter v1.**
   - After parsing, compare the response's input mint, output mint, amount and swap mode with the request (and its slippage, if the request carries one). On any mismatch, reject with the adapter's existing typed error.
   - Required monetary fields that are missing must not become `0n` or `""`. Either reject the quote or carry them as unavailable (nullable), whichever the existing types allow with the smaller change.
   - If a type becomes nullable, update `cli/src/commands/basis.ts` to print `unknown` instead of a number.
   - `quote` may need the request passed into `parseQuote`. Keep both module-private signatures stable where they are exported (constraint 1).
4. Add regression checks inside existing top-level tests (see constraint 1): one for each of the three behaviours above, plus one showing a well-formed matching response is unchanged.

## Non-goals

- `packages/venues/src/jupiter-swap-v2.ts`, `packages/venues/src/http.ts` (`JsonHttpClient`) and `packages/venues/test/providers.test.ts`. These contain protected regions and are held as `prot-07-jupiter-v2-binding`.
- Adding new providers or calling any network endpoint. All tests stay offline.

## Repository constraints (bark-recon; read before editing)

bark-recon's gates regenerate committed documents that open draft PRs #11/#12 also change, and some paths are protected. This item must leave all of the following byte-for-byte unchanged.

1. **Package index and test counts.** Leave unchanged `docs/package-index.md`, `README.md`, and the count lines in `docs/architecture.md`, `docs/research/bark-map.md` and `docs/state-of-the-project.md`. `scripts/index.mjs` counts top-level `test(`, `test.todo(`, `test.skip(` and `test.only(` lines in `packages/*/test/*.test.ts`, and lists every exported name. So:
   - Add regression checks inside an existing, relevant top-level test, as extra assertions or `await t.test("...", ...)` subtests, never as new top-level tests.
   - Add, rename or remove no exported name of any package entrypoint. New helpers stay module-private.
2. **Attack surface.** Leave `docs/review/attack-surface.md` unchanged (`node scripts/review-surface.mjs --check`). Per file, it pins:
   - the line of every `process.env` read, every filesystem call and every literal network host;
   - every declared function named `parse*`, `decode*`, `validate*`, `sanitize*`, `normalize*`, `encode*`, `scan*`, `readJson*`, `readBody*`, `assertValid*` or `matchRoute*`;
   - which primitive kinds a file uses (`JSON.parse`, `JSON.stringify`, `BigInt`, `URL`, `Buffer.from`, `Number.parseInt`, `TextDecoder`, `.json()`, `.text()` and similar).

   So declare no new function with those prefixes, and introduce no primitive kind a file does not already use. `packages/venues/test/providers.test.ts` has a pinned env line, which is one more reason not to touch it.
3. **Frontier TODOs.** Leave `docs/frontier-todos.md` unchanged (`node scripts/frontier-todos.mjs --check`). Do not shift a line that carries a frontier TODO marker.
4. **Privacy map.** Leave `docs/privacy-data-map.md` unchanged (`node scripts/privacy-data-map.mjs`). Add no new stored collection: no Map, Set or array fields or variables named like stores, caches, state, journals or records.
5. **Protected regions.** Make no protected-region change (`node scripts/check-protected.mjs`). Do not edit `docs/audit/`, `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`.

If the correct fix genuinely needs one of these to change, do not rename or restructure code just to dodge an inventory. Stop, leave the worktree clean, and say in your final answer which generated file would change and why.

## DONE when

All of these pass in the worktree, and `git status --porcelain` is empty afterwards (`dist/` and `node_modules/` stay untracked):

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/venues/dist/test/raydium-clmm.test.js packages/venues/dist/test/raydium-clmm-live.test.js packages/venues/dist/test/decoder-validation.synthetic.test.js packages/venues/dist/test/jupiter-swap.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- The CLMM offset derivation in a short table (field, width, offset up to `status`).
- The GoPlus before/after factor output for an absent `transfer_hook`.
- The Jupiter v1 fields now bound to the request, and how missing monetary fields are represented.
- Finding IDs: decoders-009, -011, and -012 v1. Note that the v2 half is held as prot-07.
- The tests you extended, and the commands you ran with their results.
- "Same-model review only; not an audit."
