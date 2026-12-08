# harness-01-vacuous-assertions: make two harness assertions test real product logic or report them as not covered

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: volume · risk: test coverage honesty
Commit subject: `fix(review-harness-01-vacuous-assertions): <summary>`

**HOLD: volume model not set up.** This is routine work for the OpenCode volume model, with review by Opus. It waits until `opencode auth list` shows a login on the server.

## Goal and why

Two harness assertions count as "checked" without testing what their names suggest:

- **`expired-quote`.** It advances the harness's own clock by 2 s, then checks that this passed an expiry that the fixture itself set 1 s ahead. No product expiry logic runs.
- **`unknown-transition`.** It checks only that the transition belongs to the graph.

As a result, "checked assertions" overstates coverage of quote expiry, which is part of the consent rules: before consent, the user must see the expiry.

## Finding covered

CLAUDE-execution-017 (info) in `docs/review/CLAUDE-execution.md`. Location: `packages/harness/src/lifecycle-actions.ts:168-176`.

## Files you may change (exactly)

- `packages/harness/src/lifecycle-actions.ts`
- `packages/harness/scenarios/quote-expiry.synthetic.json`

Do not edit `packages/harness/scenarios/unknown-outcome.synthetic.json` or `packages/harness/test/scenarios.test.ts`; they belong to the held item `recovery-01-task004-fixtures`.

## Steps

1. Change `expired-quote` so it asserts against a real product expiry check. The reviewer suggests `OrderEntry.beginSigning` or `evaluateGates`; use whichever is reachable through the harness's existing context. If neither is reachable without changing a protected package, move the case to the not-covered list in `quote-expiry.synthetic.json`, with a reason.
2. For `unknown-transition`, which is used by `unknown-outcome.synthetic.json`, change only `lifecycle-actions.ts`. Either assert that the product refuses the transition, or make the assertion's reported label say "graph membership" so it is honest. Do not edit the scenario JSON.
3. Run the scenario tests unchanged, and confirm that their implemented and not-covered lists still match.

## Repository constraints (bark-recon; read before editing)

1. **Package index.** Leave `docs/package-index.md` and `README.md` unchanged. Add no new top-level `test(`, `test.todo(`, `test.skip(` or `test.only(` lines. Add, rename or remove no exported name.
2. **Attack surface.** Leave `docs/review/attack-surface.md` unchanged. Add no new parser-named declarations and no new primitive kinds.
3. **Frontier TODOs and privacy map.** Leave `docs/frontier-todos.md` and `docs/privacy-data-map.md` unchanged. Do not move frontier TODO lines, and add no stored collections.
4. **Protected paths.** Make no protected-path change: `packages/orderentry/` is not protected, but `packages/execution/` is. Do not touch `docs/audit/`, `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`.

If a generated doc would change, stop and report which one.

## DONE when

All of these pass, and `git status --porcelain` is empty afterwards:

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/harness/dist/test/scenarios.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- The finding ID.
- What each assertion now checks, or that it was moved to not-covered.
- The commands run and their results.
- "Same-model review only; not an audit."
