# recovery-01-task004-fixtures: buy/sell recovery contract fixtures (Task 004 / BLOOM #34) in bark-recon's harness

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: fable · risk: CRITICAL (money and recovery semantics; synthetic only)
Commit subject: `queue(recovery-01-task004-fixtures): <summary>` (**proposed commit class**: the bark-recon commit-scope gate does not accept it yet; see the hold reason)
Depends on: `rf-execution`

**HOLD.** Two owner decisions are needed before this item runs:

1. Charlie must authorise Task 004 / BLOOM issue #34 in a new message (DECISIONS.md: "Skip unless Charlie later authorises it").
2. The work needs a commit class that bark-recon's commit-scope gate accepts. Either Charlie adds a queue commit class (a protected file), or the work waits for the BLOOM import.

Do not start this item until both are answered.

## Goal and why

Task 004 asked for declarative, offline buy/sell recovery contract fixtures. On 7 Dec 2026 it was mapped to bark-recon's harness (BLOOM `docs/bark/context/ARCHIVE-SHAS.md`, "#34 mapping"), where it should land as a bark-recon prompt reviewed as CRITICAL. Its job is to pin owner decision 6 Dec #7:

- after an ambiguous submit, show "Outcome unknown. Don't retry.";
- prove the transaction cannot still land AND did not already execute (expiry alone is not enough);
- show the remaining quantity and cost;
- ask for fresh consent.

These fixtures make that rule a tested contract instead of prose.

## Files you may change (exactly)

- `packages/harness/scenarios/unknown-outcome.synthetic.json`
- `packages/harness/scenarios/interruption-recovery.synthetic.json`
- `packages/harness/scenarios/double-submit.synthetic.json`
- `packages/harness/src/service-actions.ts`
- `packages/harness/src/action-context.ts`
- `packages/harness/test/scenarios.test.ts`

## Steps

1. Read the #34 mapping. Then read the existing scenarios and how `packages/harness/test/scenarios.test.ts` runs them: the `implemented(...)` and `frontier(...)` top-level tests, and the "not-covered" lists.
2. Extend the existing scenario files (do not add new scenario files; see constraint 1) with declarative cases for buy and for sell:
   - submit accepted, outcome unknown → the state shows "Outcome unknown. Don't retry." and no retry action is offered;
   - expiry passed but no proof of non-execution → still unknown;
   - proof that the transaction cannot land plus proof that it did not execute → retry offered only with fresh consent, showing remaining quantity and cost;
   - partial fill observed → remaining quantity correct, no double debit;
   - double submit of the same intent → refused.
3. Implement any missing assertion actions in `service-actions.ts` and `action-context.ts`, reusing the existing execution, order-entry and frontier outcome APIs. Do not change those packages; they are protected.
4. Move cases from "not-covered" to "implemented" only where an assertion really checks them. Leave the rest listed as not covered, and name them.

## Non-goals

- Any change to `packages/execution/`, `packages/orderentry/`, `packages/txbuilder/`, `packages/frontier-*` (protected) or to `packages/harness/src/lifecycle-actions.ts` (held item `harness-01-vacuous-assertions`).
- Devnet or localnet runs.

## Repository constraints (bark-recon; read before editing)

bark-recon's gates regenerate committed documents that open draft PRs #11/#12 also change, and some paths are protected. This item must leave all of them byte-for-byte unchanged:

1. **Package index and test counts.** Make no change to `docs/package-index.md`, `README.md` or the count lines in `docs/architecture.md`, `docs/research/bark-map.md` and `docs/state-of-the-project.md`. `scripts/index.mjs` counts top-level `test(`, `test.todo(`, `test.skip(` and `test.only(` lines in `packages/*/test/*.test.ts`, and lists every exported name. So:
   - Add checks as scenario cases or as assertions inside existing top-level tests, never as new top-level tests.
   - Add, rename or remove no exported name.
2. **Attack surface.** Make no change to `docs/review/attack-surface.md` (`node scripts/review-surface.mjs --check`). Per file, it pins:
   - the line of every `process.env` read, every filesystem call and every literal network host;
   - every declared function named `parse*`, `decode*`, `validate*`, `sanitize*`, `normalize*`, `encode*`, `scan*`, `readJson*`, `readBody*`, `assertValid*` or `matchRoute*`;
   - which primitive kinds a file uses.
3. **Frontier TODOs.** Make no change to `docs/frontier-todos.md` (`node scripts/frontier-todos.mjs --check`). Do not shift a line that carries a frontier TODO marker.
4. **Privacy data map.** Make no change to `docs/privacy-data-map.md` (`node scripts/privacy-data-map.mjs`). Add no new stored collection: no Map, Set or array field or variable named like a store, cache, state, journal or record.
5. **Protected paths.** Make no protected-region change (`node scripts/check-protected.mjs`). Do not edit `docs/audit/`, `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`.

If the correct fix genuinely needs one of these to change, do not rename or restructure code just to dodge an inventory. Stop, leave the worktree clean, and say in your final answer which generated file would change and why.

## DONE when

All of these pass in the worktree, and `git status --porcelain` is empty afterwards (`dist/` and `node_modules/` stay untracked):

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

- The Task 004 / #34 reference, and the owner message that authorised it (date and time).
- The table of cases added (buy or sell, condition, expected state), plus the cases still not covered.
- The commands you ran and their results.
- "Synthetic fixtures only; same-model review is not an audit; CRITICAL review required."
