# quote-01-disclosure-bounds: quote disclosures must reject negative units and non-positive denominators

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: fable · risk: money-display correctness
Commit subject: `fix(review-quote-01-disclosure-bounds): <summary>`

## Goal and why

`validateDisclosure` in `@bark/quote` is the gate a consumer is most likely to trust before showing a user the costs of a trade. It checks only that `units`, `numerator` and `denominator` are bigints, so a disclosure with a negative fee or an `exactUnits` of `1/0` validates as `[]` (no errors). The JSON schemas admit negative unit strings too. Owner principle: before consent, show the costs accurately; never present an undefined number as valid.

## Finding covered

CLAUDE-money-curve-013 (low). Report: `git show origin/review/claude-r3b-2026-12:docs/review/CLAUDE-money-curve.md`. The review was at `74c3c9a5` and line numbers may have moved:

- `packages/quote/src/disclosure.ts` around old lines 71–73, 104 and 107;
- the schema unit pattern `^(0|-?[1-9][0-9]*)$`.

Related: R3-G11-004.

## Files you may change (exactly)

- `packages/quote/src/disclosure.ts`
- `packages/quote/schemas/disclosure.schema.json`
- `packages/quote/schemas/quote.schema.json`
- `packages/quote/test/disclosure.test.ts`
- `packages/quote/test/schemas.test.ts`
- `packages/quote/test-kit/vectors.synthetic.ts`

## Steps

1. Read `disclosure.ts`, both schemas and the existing tests. List every field that carries units, a numerator or a denominator. For each one, decide from the types, comments and callers (`git grep -n "validateDisclosure\|exactUnits" -- packages apps`) whether a negative value is ever legitimate. A signed field must be documented as signed in the type or schema. If you find one that is ambiguous, leave it unsigned-checked only if no caller produces a negative value, and list it in the commit evidence.
2. In `validateDisclosure`, report an error (in the module's existing error style) when:
   - a denominator is `<= 0n`;
   - an unsigned unit or numerator is `< 0n`.

   Do not change the function's signature or return type.
3. In the schemas, change the unit patterns that are unsigned from `-?` to non-negative (`^(0|[1-9][0-9]*)$`), and make denominators positive (`^[1-9][0-9]*$`). Leave genuinely signed fields as they are and note them. Review every `-?` pattern in `quote.schema.json` (at review time around lines 60, 74, 78, 227 and 266) against step 1.
4. If any synthetic vector in `test-kit/vectors.synthetic.ts` now fails validation, check whether the vector is wrong or the rule is wrong. Fix only vectors that are genuinely invalid, and say which.
5. Regression checks inside existing top-level tests in `disclosure.test.ts` and `schemas.test.ts` (see constraint 1):
   - negative units rejected;
   - `denominator: 0n` and `-1n` rejected;
   - schema rejects `"-5"` for an unsigned unit field;
   - a valid disclosure still returns `[]`.

## Non-goals

- Fee amounts, fee rates, fee schedules or any fee code. Owner rule: do not change any fee code; the 0.68% figure is under review. This item only rejects malformed disclosures.
- `canonicalJson` bigint/string hashing equivalence: note it in the evidence; do not change hashing.
- F3 `packages/frontier-fees/` (protected).

## Repository constraints (bark-recon; read before editing)

bark-recon's gates regenerate committed documents that open draft PRs #11/#12 also change, and some paths are protected. This item must leave all of them byte-for-byte unchanged:

1. No change to `docs/package-index.md`, `README.md` or the count lines in `docs/architecture.md`, `docs/research/bark-map.md`, `docs/state-of-the-project.md`. `scripts/index.mjs` counts top-level `test(`, `test.todo(`, `test.skip(`, `test.only(` lines in `packages/*/test/*.test.ts` and lists every exported name. So:
   - add regression checks inside an existing, relevant top-level test (extra assertions, or `await t.test("...", ...)` subtests), not as new top-level tests;
   - add, rename or remove no exported name of any package entrypoint (new helpers stay module-private).
2. No change to `docs/review/attack-surface.md` (`node scripts/review-surface.mjs --check`). Per file, it pins:
   - the line of every `process.env` read, every filesystem call and every literal network host;
   - every declared function named `parse*`, `decode*`, `validate*`, `sanitize*`, `normalize*`, `encode*`, `scan*`, `readJson*`, `readBody*`, `assertValid*` or `matchRoute*`;
   - which primitive kinds a file uses (`JSON.parse`, `JSON.stringify`, `BigInt`, `URL`, `Buffer.from`, `Number.parseInt`, `TextDecoder`, `.json()`, `.text()` and similar).

   Do not declare new functions with those prefixes, and do not introduce a primitive kind that a file does not already use.
3. No change to `docs/frontier-todos.md` (`node scripts/frontier-todos.mjs --check`): do not shift a line carrying a frontier TODO marker.
4. No change to `docs/privacy-data-map.md` (`node scripts/privacy-data-map.mjs`): add no new stored collection (Map/Set/array fields or variables named like stores, caches, state, journals or records).
5. No protected-region change (`node scripts/check-protected.mjs`; regions are listed in `docs/audit/protected-regions.json`). Do not edit `docs/audit/`, `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`.

If the correct fix genuinely needs one of these to change, do not rename or restructure code just to dodge an inventory. Stop, leave the worktree clean, and say in your final answer which generated file would change and why.

## DONE when

All of these pass in the worktree, and `git status --porcelain` is empty afterwards (`dist/` and `node_modules/` stay untracked):

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/quote/dist/test/disclosure.test.js packages/quote/dist/test/schemas.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- Finding ID (money-curve-013), the fields now required non-negative or positive, and any field left signed, with the reason.
- Any synthetic vector changed, and why it was invalid.
- Tests extended; commands run and their results.
- "Same-model review only; not an audit; no fee logic changed."
