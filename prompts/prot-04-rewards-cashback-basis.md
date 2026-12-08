# prot-04-rewards-cashback-basis: validate cashback rates at use, report true rounding dust, fix the fixture basis

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: fable · risk: money path (protected whole path `packages/rewards/`)
Commit subject: `fix(review-prot-04-rewards-cashback-basis): <summary>`
Depends on: `rf-ledger-curve`, `prot-03-launch-validators` (protected follow-ups append to `docs/audit/protected-changes.md` one at a time)

**Released 8 Dec 2026 (owner pick N6), with a hard criterion.**

1. Protected-path approval: Charlie's 8 Dec 2026 picks N4, N8 and G1 (released one at a time in the listed order; T3 releases the next item when the previous one merges; Charlie's merge of this PR is the sign-off). The queue enforces the order through `depends`.
2. Fee-adjacent money code: **a 0% configuration (zero cashback, zero referral share) must stay valid everywhere**, and must not be treated as "missing". Do not change any rate or the result of any valid split; prove it with a before/after equality check on the existing fixtures. Per F8, referral and cashback code is kept but no programme is funded. If a fix would require a rate or split change, stop and record it under "Needs Charlie's decision".

## Goal and why

The review found three problems in the rewards code:

- **Negative rebates.** `cashbackLamportsPrecise` does not validate the rate when it is used, so a negative rate produces a negative rebate.
- **Mislabelled dust.** `ReferralSplit.dust` holds the platform's entire remainder, not the rounding residue. That misstates the residue owner decision 6 Dec #5 says must be disclosed.
- **Wrong fixture basis.** The Axiom cashback fixtures feed volume-basis rates into a fee-basis API.

## Findings covered

From `docs/review/CLAUDE-money-curve.md`, all low:

- **CLAUDE-money-curve-007:** `cashback-precise.ts:63-67`
- **CLAUDE-money-curve-008:** `referral.ts:71`, `:86`
- **CLAUDE-money-curve-009:** `test/axiom-programs.test.ts:24-45`, `test/cashback-precise.test.ts:6-13`

## Files you may change (exactly)

- `packages/rewards/src/cashback-precise.ts`
- `packages/rewards/src/referral.ts`
- `packages/rewards/test/axiom-programs.test.ts`
- `packages/rewards/test/cashback-precise.test.ts`
- `packages/rewards/test/rewards.test.ts`
- `docs/audit/protected-changes.md` (new rows only)

## Steps

1. **Validate the rate at use.** In `cashbackLamportsPrecise`, apply the same integer and range check that `cashbackLamports` applies.
2. **Separate the platform share from dust.** Return the platform share and the true rounding residue as separate fields. Keep `dust` only if consumers need it, and document exactly what it means. Find consumers with `git grep -n "\.dust" -- packages apps`. If a consumer outside your files would change, stop and report.
3. **Fix the fixture basis.** In the Axiom fixtures, state the basis of every rate and convert it before calling the fee-basis API. Remove the stale "milli-bps" comment.
4. **Protected-change rows.** Add them (rules below).
5. **Regression checks.** Add them inside existing top-level tests, and prove that every valid split's amounts are unchanged.

## Protected-path rules (this item changes protected code)

- For each changed protected region or whole-path seal, add exactly one row to `docs/audit/protected-changes.md`:
  `| <region id> | <new sha256> | self | <reason naming the finding IDs> | frontier review: pending |`
- Compute the digest the way `scripts/check-protected.mjs` does.
- Never edit existing rows or `docs/audit/protected-regions.json`.
- `node scripts/check-protected.mjs` must pass.

## Repository constraints (bark-recon)

These generated docs must not change: `docs/package-index.md`, `README.md`, `docs/review/attack-surface.md`, `docs/frontier-todos.md`, `docs/privacy-data-map.md`. So add none of the following:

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
node --test --test-reporter=tap packages/rewards/dist/test/*.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- Finding IDs
- The dates of Charlie's approvals
- The rows added to `docs/audit/protected-changes.md`
- An equality check showing valid split amounts are unchanged
- Commands run and their results
- "Same-model review only; not an audit; no rate changed."
