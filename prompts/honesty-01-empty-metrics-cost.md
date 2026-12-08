# honesty-01-empty-metrics-cost: no perfect score for no data, no $0 for an unknown price

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: volume · risk: evidence and cost honesty (no funds)
Commit subject: `fix(review-honesty-01-empty-metrics-cost): <summary>`

**HOLD: volume model not set up.** This is routine work for the OpenCode volume model, with review by Opus. It waits until `opencode auth list` shows a login on the server.

## Goal and why

Three small places present missing data as a good result:

- `brierScore([])` returns `0`, which is a perfect score for no data.
- The eval scorer counts any unexpected verdict value as a true negative.
- The cost model enters an unknown sender price as `$0` in the monthly total. The same code also contains a dead ternary branch.

Owner principle: missing evidence never implies safety, and unknown values stay unknown.

## Findings covered

- **CLAUDE-community-intel-011, eval part only** (info): `packages/eval/src/metrics.ts:85` and `packages/eval/src/scoring.ts:40`. Report: `docs/review/CLAUDE-community-intel.md`. The finding's other notes (wallet-tracking quotas, moderation re-imposition, follower approval) are out of scope.
- **CLAUDE-money-curve-011** (low): `packages/costs/src/costs.ts:108-114`, with the dead branch at `:132`. Report: `docs/review/CLAUDE-money-curve.md`.

## Files you may change (exactly)

- `packages/eval/src/metrics.ts`
- `packages/eval/src/scoring.ts`
- `packages/eval/test/eval.test.ts`
- `packages/eval/test/scoring.test.ts`
- `packages/costs/src/costs.ts`
- `packages/costs/test/costs.test.ts`

## Steps

1. **metrics.ts.** An empty input returns `null`, or the module's existing "unavailable" value, instead of `0`. Update the callers inside the package. If a caller outside these files depends on the number, stop and report.
2. **scoring.ts.** Reject unknown verdict values with the module's existing error style.
3. **costs.ts.**
   - Represent an unknown sender price as unknown, not `$0`.
   - Mark the monthly total as a lower bound whenever any line is unknown.
   - Fix or remove the dead ternary.
   - Do not change any known price or any formula.
4. **Regression checks.** Add these inside existing top-level tests (see constraint 1):
   - empty Brier input gives `null`;
   - an unknown verdict is rejected;
   - an unknown price produces a lower-bound total;
   - known inputs give unchanged results.

## Repository constraints (bark-recon; read before editing)

1. **Package index.** Leave `docs/package-index.md` and `README.md` unchanged.
   - Add no new top-level `test(`, `test.todo(`, `test.skip(` or `test.only(` lines. Put checks inside an existing top-level test.
   - Add, rename or remove no exported name.
2. **Attack surface.** Leave `docs/review/attack-surface.md` unchanged (`node scripts/review-surface.mjs --check`).
   - Do not declare a new function whose name starts with `parse`, `decode`, `validate`, `sanitize`, `normalize`, `encode`, `scan`, `readJson`, `readBody`, `assertValid` or `matchRoute`.
   - Do not use a primitive kind the file does not already use.
3. **Frontier TODOs and privacy map.** Leave `docs/frontier-todos.md` and `docs/privacy-data-map.md` unchanged. Do not move frontier TODO lines, and add no stored collections.
4. **Protected paths.** Make no protected-path change. Do not touch `docs/audit/`, `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`.

If a generated doc would change, stop and report which one.

## DONE when

All of these pass, and `git status --porcelain` is empty afterwards:

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/eval/dist/test/*.test.js packages/costs/dist/test/costs.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- The finding IDs, and which parts of community-intel-011 are left out.
- Before and after for each of the three cases.
- The commands run and their results.
- "Same-model review only; not an audit."
