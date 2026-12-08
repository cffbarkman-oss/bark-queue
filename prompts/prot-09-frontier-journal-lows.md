# prot-09-frontier-journal-lows: close six low-severity gaps in the F4/F8/F10 synthetic journals and sessions

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: fable · risk: money accounting semantics (protected `packages/frontier-*`)
Commit subject: `fix(review-prot-09-frontier-journal-lows): <summary>`
Depends on: `rf-ledger-curve`, `rf-programs-wallet`, `prot-04-rewards-cashback-basis` (protected follow-ups append to `docs/audit/protected-changes.md` one at a time)

**Released 8 Dec 2026.**

- Protected-path approval: Charlie's 8 Dec 2026 picks N4, N8 and G1 (released one at a time in the listed order; T3 releases the next item when the previous one merges; Charlie's merge of this PR is the sign-off). The queue enforces the order through `depends`.
- money-ledger-010 decided: Q10 (a), 7 Dec 23:15 — one unregistered holder's exact share is kept as a held lot bound to that holder; the rest is distributed (see the step below).
- Open PR #12 still changes some of this item's files. The queue holds this item automatically until #12 is folded (its overlap check), so do not work around that.

## Goal and why

The review found six low-severity correctness gaps in the synthetic frontier money journals:

| Finding | Gap |
| --- | --- |
| money-ledger-005 | The F10 localnet destination port can never bind in an F8 journal, and its offline test cannot detect that. |
| money-ledger-006 | The standalone session `sourceJournalHead` does not commit to rights. |
| money-ledger-007 | The first external receipt pins an unvalidated plan and fill, leaving the launch in permanent `plan-conflict`. |
| money-ledger-008 | The F4 journal allows at most one retry per step. |
| money-ledger-009 | An F3 reservation can be committed while the F4 phase stays `intent`, with no release. |
| money-ledger-010 | One holder without a registered instruction blocks the holder-pool close for everyone. |

These are the accounting rules the recovery and claims decisions depend on.

## Findings covered

CLAUDE-money-ledger-005 to -010 (all low), from `docs/review/CLAUDE-money-ledger.md`. The locations are in the report:

- `frontier-settlement/src/destination.localnet.ts:33`
- `frontier-migration/src/coordinator.synthetic.ts:129`, `:169`, `:201`
- `frontier-ledger/src/session.ts:256`, `:425`
- `frontier-reconcile/src/journal.synthetic.ts:136`, `:194`, `:217`

## Files you may change (exactly)

- `packages/frontier-ledger/src/session.ts`
- `packages/frontier-migration/src/coordinator.synthetic.ts`
- `packages/frontier-reconcile/src/journal.synthetic.ts`
- `packages/frontier-settlement/src/destination.localnet.ts`
- `packages/frontier-settlement/test/destination.synthetic.test.ts`
- existing test files under `packages/frontier-ledger/test/`, `packages/frontier-migration/test/` and `packages/frontier-reconcile/test/`
- `docs/audit/protected-changes.md` (new rows only)

## Steps

Apply the reviewer's suggested fix for each finding, as follows.

1. **005: decide whether the fixture is meant to compose with F8.**
   - If it is: give the fixture distinct predecessor and successor evidence.
   - If it is not: say so in the package README, but only if the README is not generated; otherwise stop and report.
   - Either way: make the offline base receipt valid, add a positive control, and vary one field per negative case.
2. **006: make the standalone digest cover the full accounting state.** If that is not possible, require a history head wherever a commitment is sealed.
3. **007: change how the first external receipt is handled.** Either record the external observation without pinning it, or pin only a plan and fill that have passed `eligible` and `exactPlan`.
4. **008: allow a further retry under strict conditions.** Accept a retry when every earlier same-step attempt is negatively resolved and its `retryOf` chain links back to them.
5. **009: release a stuck reservation.** Allow `preventDispatch` from `intent` when no exposure entry exists, and post the zero-effect terminal to F3.
6. **010: follow Charlie's answer.** Either keep the unregistered holder's exact share as a held lot bound to that owner, or record that blocking is intended.
7. **Protected-change rows and regression tests.** Add the protected-change rows (rules below), then add regression checks inside the existing top-level tests.

## Protected-path rules (this item changes protected code)

- For each changed protected region or whole-path seal, add exactly one row to `docs/audit/protected-changes.md`. Use this format: `| <region id> | <new sha256> | self | <reason naming the finding IDs> | frontier review: pending |`. Compute the digest the way `scripts/check-protected.mjs` does.
- Never edit existing rows, and never edit `docs/audit/protected-regions.json`.
- `node scripts/check-protected.mjs` must pass.

## Repository constraints (bark-recon)

These generated docs must not change: `docs/package-index.md`, `README.md`, `docs/review/attack-surface.md`, `docs/frontier-todos.md`, `docs/privacy-data-map.md`. To keep them unchanged, add none of the following:

- new top-level tests
- new exported names
- new parser-named declarations
- new primitive kinds
- moved `process.env` or frontier-TODO lines
- new stored collections

Do not touch `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`. If a generated doc would change, stop and report.

## DONE when

All of these pass, and `git status --porcelain` is empty afterwards:

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/frontier-ledger/dist/test/*.test.js packages/frontier-migration/dist/test/*.test.js packages/frontier-reconcile/dist/test/*.test.js packages/frontier-settlement/dist/test/*.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- Finding IDs.
- Charlie's approval and his answer on money-ledger-010, each with its date.
- The rows added to `docs/audit/protected-changes.md`.
- A before/after scenario for each finding.
- The commands run and their results.
- "Synthetic and localnet only; same-model review is not an audit."
