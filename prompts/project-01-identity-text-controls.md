# project-01-identity-text-controls: token names and symbols must reject invisible and bidirectional control characters

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: volume · risk: impersonation through look-alike token text
Commit subject: `fix(review-project-01-identity-text-controls): <summary>`

**HOLD: volume model not set up.** Routine work for the OpenCode volume model, with review by Opus. It waits until `opencode auth list` shows a login on the server.

## Goal and why

`packages/project/src/validate.ts` accepts token names and symbols that contain zero-width and bidirectional control characters. A launch can therefore display as a known token's name or symbol while being a different string. Owner decision 6 Dec #18 lists impersonation as misconduct, and identity must stay visible.

## Finding covered

CLAUDE-community-intel-009 (low), in `docs/review/CLAUDE-community-intel.md`. At review time it pointed to `validate.ts:89-95` and `:264-266`. Read it with `git show origin/review/claude-r3b-2026-12:docs/review/CLAUDE-community-intel.md`.

## Files you may change (exactly)

- `packages/project/src/validate.ts`
- `packages/project/test/validate.test.ts`

## Steps

1. In the name and symbol validation, reject Unicode default-ignorable code points and bidirectional controls:
   - U+200B–U+200F
   - U+202A–U+202E
   - U+2060–U+2064
   - U+2066–U+2069
   - U+FEFF
   - U+061C
   - U+180E
   - variation selectors where they are not part of an emoji sequence the module already allows

   Use the module's existing error style.
2. If the module has no length limits on name and symbol, add them, but only if the package docs or existing tests already state a limit. Otherwise leave length alone and note it in the evidence.
3. Add regression checks inside existing top-level tests in `validate.test.ts` (see constraint 1):
   - "BONK" with a zero-width joiner is rejected;
   - a symbol containing U+202E is rejected;
   - ordinary names, including non-Latin scripts, still pass.

## Repository constraints (bark-recon; read before editing)

1. **Package index.** Leave `docs/package-index.md` and `README.md` unchanged. Add no new top-level `test(`, `test.todo(`, `test.skip(` or `test.only(` lines; put checks inside an existing top-level test as assertions or `await t.test(...)` subtests. Add, rename or remove no exported name.
2. **Attack surface.** Leave `docs/review/attack-surface.md` unchanged (`node scripts/review-surface.mjs --check`). Do not declare a new function named `parse*`, `decode*`, `validate*`, `sanitize*`, `normalize*`, `encode*`, `scan*`, `readJson*`, `readBody*`, `assertValid*` or `matchRoute*`; extend the existing validator instead. Use no primitive kind the file does not already use.
3. **Frontier TODOs and privacy map.** Leave `docs/frontier-todos.md` and `docs/privacy-data-map.md` unchanged. Do not move frontier TODO lines, and add no stored collections.
4. **Protected paths.** Make no protected-path change. Do not touch `docs/audit/`, `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`.

If a generated document would change, stop and report which one.

## DONE when

All of these pass, and `git status --porcelain` is empty afterwards:

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/project/dist/test/validate.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- Finding ID
- The code-point classes now rejected
- Before/after for one look-alike name
- Commands and results
- "Same-model review only; not an audit."
