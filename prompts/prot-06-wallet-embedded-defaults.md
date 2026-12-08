# prot-06-wallet-embedded-defaults: no implicit mainnet chain, no unknown-custody providers, no auto-selected wallets

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: fable · risk: wallet selection and custody claims (protected `packages/wallet/`, `packages/embedded/`)
Commit subject: `fix(review-prot-06-wallet-embedded-defaults): <summary>`
Depends on: `prot-10-localnet-harness-lows`. This dependency exists only because the protected follow-ups append to `docs/audit/protected-changes.md` one at a time.

**Released 8 Dec 2026.** Protected-path approval: Charlie's 8 Dec 2026 picks N4, N8 and G1 (released one at a time in the listed order; T3 releases the next item when the previous one merges; Charlie's merge of this PR is the sign-off). The queue enforces the order through `depends`.

## Goal and why

Owner rules this item enforces:
- The user keeps control of funds.
- Devnet comes first.
- The public release keeps both embedded and linked wallets (6 Dec #16), so both must state custody honestly.

The review found three gaps:

- **wallet-authority-003.** `@bark/embedded` accepts a provider whose custody, recovery or export status is unknown. Its score can also become `NaN`.
- **wallet-authority-012.** Wallet and provider helpers default to `solana:mainnet`.
- **wallet-authority-014.** `selectWallet` trusts self-declared wallet names and feature counts, and auto-selects a wallet on that basis.

## Findings covered

CLAUDE-wallet-authority-003, -012 and -014 (all low), from `docs/review/CLAUDE-wallet-authority.md`. Locations at review time:
- `embedded/src/providers.ts:48`, `:77-115`
- `wallet/src/standard.ts:88`, `:120`, `:128-138`

## Files you may change (exactly)

- `packages/embedded/src/providers.ts`
- `packages/wallet/src/standard.ts`
- existing test files in `packages/embedded/test/` and `packages/wallet/test/`
- `docs/audit/protected-changes.md` (new rows only)

## Steps

1. **003 (custody).**
   - Allow-list the acceptable custody and recovery values.
   - Require `exportable === true`, and require `policyEngine` to be a boolean.
   - Report anything else as a distinct failure, for example `"unknown-custody"`.
   - Make the score total, so the comparator never sees `NaN`.
2. **012 (mainnet default).**
   - Remove the `solana:mainnet` defaults, so the chain is always explicit.
   - `assess` takes the required chain as an argument.
   - Update callers. If a caller outside your files would need a change, stop and report.
3. **014 (wallet selection).**
   - Do not auto-select. Return the ranked list for the user to choose from.
   - If a stored preference is kept, bind it to the account address.
   - Count only known optional features.
4. **Rows and tests.** Add the protected-change rows (rules below). Add regression checks inside the existing top-level tests.

## Protected-path rules (this item changes protected code)

- For each changed protected region or whole-path seal, add exactly one row to `docs/audit/protected-changes.md`: `| <region id> | <new sha256> | self | <reason naming the finding IDs> | frontier review: pending |`.
- Compute the digest the way `scripts/check-protected.mjs` does.
- Never edit existing rows or `docs/audit/protected-regions.json`.
- `node scripts/check-protected.mjs` must pass.

## Repository constraints (bark-recon)

These generated docs must not change: `docs/package-index.md`, `README.md`, `docs/review/attack-surface.md`, `docs/frontier-todos.md`, `docs/privacy-data-map.md`. So none of the following:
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
node --test --test-reporter=tap packages/embedded/dist/test/*.test.js packages/wallet/dist/test/*.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- Finding IDs, and the date of Charlie's approval.
- The rows added.
- Callers updated for the explicit chain.
- Commands run and their results.
- "Same-model review only; not an audit."
