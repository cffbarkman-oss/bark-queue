# cli-01-display-units-sanitize: CLI human output must use real units and must not pass terminal control characters

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: opus · risk: display correctness and terminal safety
Commit subject: `fix(review-cli-01-display-units-sanitize): <summary>`

## Goal and why

The `bark-recon` CLI is how operators and researchers read tokens and pools today. The review found three problems in its human-readable output:

- **Hard-coded units.** Amounts are printed in hard-coded units (SOL, 6 decimals, and so on), even when the asset or precision differs. The JSON output paths use a proper denomination lookup.
- **Unsanitised external strings.** Token symbols, names, URIs and provider factor text from external sources go to the terminal unsanitised. C0, C1 and bidirectional control characters can rewrite what the operator sees. `read-cmd.ts` already strips C0/C1, but the renderers do not.
- **Over-broad redaction.** `read-cmd.ts` redacts any cell matching `/safe|verified/i`, so a provider saying "unsafe" or "unverified" shows `[omitted]`. That hides the negative evidence.

Owner principles this item serves:
- Missing evidence never implies safety.
- Show source and precision.
- Label what is unknown.

## Findings covered

From `docs/review/CLAUDE-web-embed-cli.md`. Read it with `git show origin/review/claude-r3b-2026-12:docs/review/CLAUDE-web-embed-cli.md`. The review was at `74c3c9a5`, so re-locate every line.

- CLAUDE-web-embed-cli-001 (medium): hard-coded units in:
  - `render.ts` around old lines 42–46, 59–65 and 73–90;
  - `pool.ts` around 25–45;
  - `commands/pool.ts` around 69;
  - `commands/launchlab.ts` around 79.

  **Excluded:** `providers.ts:38` sits inside the protected `renderOrder` region (lines 6–42) and is held as `prot-07-jupiter-v2-binding`.
- CLAUDE-web-embed-cli-002 (medium): unsanitised external strings in:
  - `render.ts` around 24 and 28;
  - `commands/watch.ts` around 23;
  - `providers.ts` around 49 and 63–64. These lines are inside `renderRisk`, lines 45–65, which is **not** protected.
- CLAUDE-web-embed-cli-012 (low): the `read-cmd.ts` assurance-word redaction around line 112.

## Files you may change (exactly)

- `packages/cli/src/format.ts` (home of the shared terminal-text helper)
- `packages/cli/src/render.ts`
- `packages/cli/src/providers.ts`: `renderRisk` only. Do not change a byte of lines 1–44: `renderOrder` and its imports belong to a protected region.
- `packages/cli/src/pool.ts`
- `packages/cli/src/commands/pool.ts`
- `packages/cli/src/commands/launchlab.ts`
- `packages/cli/src/commands/watch.ts`
- `packages/cli/src/read-cmd.ts`
- `packages/cli/test/render.test.ts`
- `packages/cli/test/commands.test.ts`
- `packages/cli/test/read-cmd.synthetic.test.ts`

## Steps

1. **Shared helper.** Add one helper in `packages/cli/src/format.ts` that removes or replaces:
   - C0 and C1 controls;
   - DEL;
   - bidirectional controls (U+202A–U+202E, U+2066–U+2069, U+200E, U+200F, U+061C).

   Name it without any of the prefixes listed in constraint 2, for example `terminalText`. Export it from `format.ts` only for use inside the CLI package; do not re-export it from the package entry (`src/entry.ts`). Then run `node scripts/index.mjs --check`. If that check reports a changed export list, stop and report.
2. **Use the helper everywhere external text is printed.** Route every externally sourced string through it before human output in `render.ts`, `commands/watch.ts` and `providers.ts` `renderRisk`. That covers token symbol, name and URI, and provider factor labels and text.

   Make `read-cmd.ts`'s `cell()` use the same helper. `read-cmd.ts` has a pinned `process.env` read at line 178, so your edits above it must be line-neutral: replace lines in place and add no lines.
3. **Narrow the redaction.** In `read-cmd.ts`, redact only whole assurance words (`safe`, `verified` and close forms), and keep negated forms (`unsafe`, `unverified`, `not verified`) visible. Redact only the matched term, not the whole cell, if that keeps the line count unchanged. Keep the existing rule that this CLI never prints assurance language.
4. **Units.** Replace hard-coded units in the listed `render.ts`, `pool.ts`, `commands/pool.ts` and `commands/launchlab.ts` lines. Take decimals and the asset label from the same denomination source the JSON paths use (find it with `git grep -n "decimals" -- packages/cli/src`). Where precision is unknown, print base units together with the mint, not a guessed decimal amount.
5. **Regression checks.** Add them inside existing top-level tests (see constraint 1):
   - a symbol containing U+202E and an ESC sequence prints neutralised;
   - "unsafe" prints, while "safe" is still omitted;
   - a 9-decimal and an unknown-decimal quote print correctly;
   - one existing output stays unchanged as a control.

## Non-goals

- `renderOrder` and anything in `providers.ts` lines 1–44 (protected).
- `cli/src/main.ts` endpoint defaults (held item `mainnet-01-read-gating`).
- `operator-status.ts` (held item `cli-03-operator-status-handoffs`).

## Repository constraints (bark-recon; read before editing)

bark-recon's gates regenerate committed documents that open draft PRs #11/#12 also change, and some paths are protected. This item must leave all of them byte-for-byte unchanged:

1. **Package index.** No change to `docs/package-index.md`, `README.md` or the count lines in `docs/architecture.md`, `docs/research/bark-map.md` and `docs/state-of-the-project.md`. `scripts/index.mjs` counts top-level `test(`, `test.todo(`, `test.skip(` and `test.only(` lines in `packages/*/test/*.test.ts`, and lists every exported name. So:
   - add regression checks inside an existing, relevant top-level test (extra assertions, or `await t.test("...", ...)` subtests), not as new top-level tests;
   - add, rename or remove no exported name of any package entrypoint.
2. **Attack surface.** No change to `docs/review/attack-surface.md` (`node scripts/review-surface.mjs --check`). Per file, it pins:
   - the line of every `process.env` read, every filesystem call and every literal network host;
   - every declared function named `parse*`, `decode*`, `validate*`, `sanitize*`, `normalize*`, `encode*`, `scan*`, `readJson*`, `readBody*`, `assertValid*` or `matchRoute*`;
   - which primitive kinds a file uses (`JSON.parse`, `JSON.stringify`, `BigInt`, `URL`, `Buffer.from`, `Number.parseInt`, `TextDecoder`, `.json()`, `.text()` and similar).

   Pinned lines: `read-cmd.ts` has env@178. `test/read-cmd.synthetic.test.ts` has env@25 and env@65, plus a frontier TODO at 419; append below line 65 in a way that does not move line 419, or extend a test located after line 419.
3. **Frontier TODOs.** No change to `docs/frontier-todos.md` (`node scripts/frontier-todos.mjs --check`). Do not shift a line carrying a frontier TODO marker.
4. **Privacy data map.** No change to `docs/privacy-data-map.md` (`node scripts/privacy-data-map.mjs`). Add no new stored collection: no Map/Set/array fields or variables named like stores, caches, state, journals or records.
5. **Protected regions.** No protected-region change (`node scripts/check-protected.mjs`). Do not edit `docs/audit/`, `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`.

If the correct fix genuinely needs one of these to change, do not rename or restructure code just to dodge an inventory. Stop, leave the worktree clean, and say in your final answer which generated file would change and why.

## DONE when

All of these pass in the worktree, and `git status --porcelain` is empty afterwards (`dist/` and `node_modules/` stay untracked):

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/cli/dist/test/render.test.js packages/cli/dist/test/commands.test.js packages/cli/dist/test/read-cmd.synthetic.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- Finding IDs: web-embed-cli-001 (except `providers.ts:38`, held as prot-07), -002 and -012.
- The control-character classes the helper neutralises.
- Before/after output for one hostile symbol, one "unsafe" cell and one unknown-decimal amount.
- The tests you extended, and the commands you ran with their results.
- "Same-model review only; not an audit."
