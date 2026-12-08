# intel-01-sentiment-lookalike: fix the "constructor" sentiment bug and the subdomain look-alike check

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: volume · risk: evidence correctness (no funds)
Commit subject: `fix(review-intel-01-sentiment-lookalike): <summary>`
Depends on: `rf-lexical-filter`. It owns `packages/market-intel/src/` and `packages/community/src/` until it merges.

**HOLD: volume model not set up.** This is routine work for the OpenCode volume model, and Opus reviews it. It waits until `opencode auth list` shows a login on the server.

## Goal and why

Two small defects produce wrong evidence:

- **Sentiment.** In `packages/market-intel/src/sentiment.ts`, the word lookup uses `in` on a plain object, so the word "constructor" (and other inherited property names) turns a sentiment score into `NaN`.
- **Look-alike domains.** In `packages/community/src/abuse.ts`, the look-alike-domain check compares the wrong label for subdomain references, so `official.examp1e.com` is not compared on `examp1e`.

## Findings covered

From `docs/review/CLAUDE-community-intel.md`:

- CLAUDE-community-intel-007 (low): `sentiment.ts:45-54`.
- CLAUDE-community-intel-008 (low): `abuse.ts:230-243`.

## Files you may change (exactly)

- `packages/market-intel/src/sentiment.ts`
- `packages/market-intel/test/sentiment.test.ts`
- `packages/community/src/abuse.ts`
- `packages/community/test/abuse.synthetic.test.ts`

## Steps

1. **Sentiment.** In `sentiment.ts`, use `Object.hasOwn` for the lexicon lookup. Do not switch to a new `Map`, because a new collection may be inventoried.
2. **Look-alike check.** In `abuse.ts`, compare the registrable label (the label before the public suffix) for subdomain references. Do not add a public-suffix dependency. If the existing code has a known-suffix list, use it. If not, require the caller to supply the registrable label explicitly, as the reviewer suggested.
3. **Keep `abuse.ts` line positions.** `abuse.ts` has a frontier TODO marker at about line 346, and your edits sit above it. The total line count of lines 1–345 must stay the same: replace lines in place, and if you need extra lines, remove the same number of blank or comment lines in the same function.
4. **Regression checks.** Add these inside existing top-level tests:
   - "constructor" scores as neutral, not `NaN`;
   - `official.examp1e.com` is flagged against `example.com`;
   - existing look-alike cases are unchanged.

## Repository constraints (bark-recon; read before editing)

1. **Package index.** Leave `docs/package-index.md` and `README.md` unchanged. Add no new top-level `test(`, `test.todo(`, `test.skip(` or `test.only(` lines; put checks inside an existing top-level test. Add, rename or remove no exported name.
2. **Attack surface.** Leave `docs/review/attack-surface.md` unchanged (`node scripts/review-surface.mjs --check`). Do not declare any new function named `parse*`, `decode*`, `validate*`, `sanitize*`, `normalize*`, `encode*`, `scan*`, `readJson*`, `readBody*`, `assertValid*` or `matchRoute*`. Use no primitive kind the file does not already use.
3. **Frontier TODOs and privacy map.** Leave `docs/frontier-todos.md` and `docs/privacy-data-map.md` unchanged. Do not move frontier TODO lines, and add no stored collections.
4. **Protected paths.** Make no protected-path change. Do not touch `docs/audit/`, `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`.

If a generated doc would change, stop and report which one.

## DONE when

All of these pass, and `git status --porcelain` is empty afterwards:

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/market-intel/dist/test/sentiment.test.js packages/community/dist/test/abuse.synthetic.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- The finding IDs.
- Before and after for "constructor" and for the subdomain case.
- The commands run and their results.
- "Same-model review only; not an audit."
