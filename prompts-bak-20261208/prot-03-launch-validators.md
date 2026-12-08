# prot-03-launch-validators: legacy launch, fee-route, migration and fee-schedule validators must reject malformed input

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: fable · risk: money path and fee code (protected whole path `packages/launch/`)
Commit subject: `fix(review-prot-03-launch-validators): <summary>`
Depends on: `rf-ledger-curve`, `prot-07-jupiter-v2-binding` (protected follow-ups append to `docs/audit/protected-changes.md` one at a time)

**HOLD.** Three conditions must be met before this item can start:

1. It changes the protected `packages/launch/` package, so it needs Charlie's approval for a protected-path change.
2. It touches fee-route and fee-schedule validation. Owner rule (7 Dec 17:22): do not change any fee code; any money-path change needs Charlie's sign-off. This item only rejects malformed input and must not change any fee amount, rate or split. Charlie must still sign off explicitly.
3. `packages/launch/src/config.ts` and `fees.ts` are also changed by open PR #12, so this item waits until #12 is folded.

## Goal and why

The legacy launch validators accept the following inputs:

- NaN, fractional, wrong-typed and unknown-enum values;
- fee routes with duplicate or invalid buckets, where `toClaimPolicies` silently overwrites one policy with another and can merge two recipients into one;
- negative migration thresholds and reserves, with the split-fee-key check covering only one side;
- in the fee-schedule preview, an unknown mode falls through to the exponential curve, and the preview uses floating point.

Malformed launch configuration must fail before anything is built from it. Owner rule: protected rights are fixed before the first deposit (6 Dec #2).

## Findings covered

CLAUDE-money-curve-005, -006, -010 (low) and -014 (info), from `docs/review/CLAUDE-money-curve.md`:

- `config.ts:87`, `:90`, `:105-121`
- `reserved.ts:52`, `:66`
- `routes.ts:53-101`, `:145-149`
- `migration.ts:70`, `:105`, `:137`, `:143-144`
- `fee-schedule.ts:44-58`

## Files you may change (exactly)

- `packages/launch/src/config.ts`
- `packages/launch/src/reserved.ts`
- `packages/launch/src/routes.ts`
- `packages/launch/src/migration.ts`
- `packages/launch/src/fee-schedule.ts`
- `packages/launch/test/` (existing files only: `launch.test.ts`, `reserved.test.ts`, `routes.test.ts`, `migration.test.ts`, `fee-basis.synthetic.test.ts`)
- `docs/audit/protected-changes.md` (new rows only)

## Steps

1. **Validators.** Require safe integers for every bps and count field, bigint for supply and lamport fields, and membership checks for `mode`, `migration`, `venue` and similar enums. Copy the pattern from `packages/rewards`.
2. **Fee routes.**
   - Require each bucket to appear exactly once and to match its route id.
   - Represent PDA destinations as a structured value rather than a `/`-joined string, without changing any amount or split.
3. **Migration.**
   - Refuse negative lamport inputs.
   - Check both sides of the split-key rule.
   - Require `poolBase`.
4. **Fee-schedule preview.**
   - Refuse unknown modes.
   - Do not change the curve values. If integer arithmetic would change any previewed number, keep the floating-point preview, document it, and stop at refusing unknown modes. Record which choice you made.
5. **Protected-change rows and regression checks.** Add the protected-change rows (rules below), and add regression checks inside existing top-level tests. Every existing valid fixture must give identical outputs.

## Protected-path rules (this item changes protected code)

- For each changed protected region or whole-path seal, add exactly one row to `docs/audit/protected-changes.md` in this format: `| <region id> | <new sha256> | self | <reason naming the finding IDs> | frontier review: pending |`. Compute the digest the way `scripts/check-protected.mjs` does.
- Never edit an existing row or `docs/audit/protected-regions.json`.
- `node scripts/check-protected.mjs` must pass.

## Repository constraints (bark-recon)

Do not change any generated doc: `docs/package-index.md`, `README.md`, `docs/review/attack-surface.md`, `docs/frontier-todos.md`, `docs/privacy-data-map.md`. That means none of the following:

- new top-level tests;
- new exported names;
- new parser-named declarations;
- new primitive kinds;
- moved `process.env` or frontier-TODO lines;
- new stored collections.

Do not touch `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`. If a generated doc would change, stop and report.

## DONE when

All of these pass, and `git status --porcelain` is empty afterwards:

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/launch/dist/test/*.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- Finding IDs.
- The dates of Charlie's protected-path approval and fee sign-off.
- The rows added to `protected-changes.md`.
- A statement that no fee amount, rate or split changed, with a before/after equality check on the existing fixtures.
- Commands run and their results.
- "Same-model review only; not an audit."
