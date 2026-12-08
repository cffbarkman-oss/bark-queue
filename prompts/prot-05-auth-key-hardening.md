# prot-05-auth-key-hardening: reject small-order keys, bound address decoding, store bindings safely, make API keys revocable

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: fable · risk: authority (protected `packages/auth/`, `authenticity/src/claims.ts` `verifyClaim`)
Commit subject: `fix(review-prot-05-auth-key-hardening): <summary>`
Depends on: `rf-programs-wallet`, `prot-02-txbuilder-simulate-guards` (protected follow-ups append to `docs/audit/protected-changes.md` one at a time)

**Released 8 Dec 2026.** Protected-path approval: Charlie's 8 Dec 2026 picks N4, N8 and G1 (released one at a time in the listed order; T3 releases the next item when the previous one merges; Charlie's merge of this PR is the sign-off). The queue enforces the order through `depends`. It starts only after `rf-programs-wallet` (which owns `packages/authenticity/src/`) and `prot-02` have merged.

## Goal and why

Four low-severity gaps in identity and authority code:

- **wallet-authority-006.** `@bark/auth` and `@bark/authenticity` accept small-order ed25519 public keys. A "control proof" can be forged for such an address without a private key. `frontier-wallet/src/proof.ts` already rejects these keys; the other packages do not.
- **wallet-authority-007.** `isWalletAddress` runs a quadratic base58 decode on unbounded chat input.
- **wallet-authority-008.** The Telegram binding file is world-readable and is written through a predictable temp path. When the file is corrupt, it is silently treated as empty.
- **wallet-authority-009.** `KeyStore` cannot revoke an API key, and `issueKey` does not validate what it issues.

Owner principle: nobody may impersonate a user.

## Findings covered

CLAUDE-wallet-authority-006, -007, -008 and -009 (all low), in `docs/review/CLAUDE-wallet-authority.md`. Read it with `git show origin/review/claude-r3b-2026-12:docs/review/CLAUDE-wallet-authority.md`.

## Files you may change (exactly)

- `packages/auth/src/` (`wallet-proof.ts`, `binding-store-file.ts`, `keys.ts`, `telegram-binding.ts` as needed)
- `packages/auth/test/` (existing files only)
- `packages/authenticity/src/claims.ts` (`verifyClaim` small-order check only)
- `packages/authenticity/test/` (existing files only)
- `docs/api-keys.md` (the revocation paragraph)
- `docs/audit/protected-changes.md` (new rows only)

## Steps

1. **Small-order keys (006).** Reject small-order keys in `auth` and `authenticity`, both at issue time and at verification. Reuse the existing implementation in `packages/frontier-wallet/src/proof.ts`, either by importing it if that package already exports it, or as a module-private copy with a comment that names the source. Do not edit `packages/solana/` or `packages/frontier-wallet/`. If neither route works without a new exported name (see the constraint below), stop and report.
2. **Bounded decode (007).** Reject strings longer than 44 characters before decoding. Use the repository's standard base58 decoder instead of the third copy.
3. **Binding file (008).** Create the file with mode 0600 through an exclusive, randomly named temp file in the same directory. `fsync` the file and the directory around the rename. On a corrupt file, refuse to start, or move it aside and report it; never treat it as empty.
4. **Key revocation (009).** Add revocation by key id or hash, without adding a new exported name: a method on the existing class is fine. A removed key answers "unknown". `issueKey` applies the same validation as `add`.
5. Add the protected-change rows, plus regression checks inside existing top-level tests.

## Protected-path rules (this item changes protected code)

- For each changed protected region or whole-path seal, add exactly one row to `docs/audit/protected-changes.md`: `| <region id> | <new sha256> | self | <reason naming the finding IDs> | frontier review: pending |`. Compute the digest the way `scripts/check-protected.mjs` does.
- Never edit existing rows or `docs/audit/protected-regions.json`.
- `node scripts/check-protected.mjs` must pass.

## Repository constraints (bark-recon)

These generated documents must not change: `docs/package-index.md`, `README.md`, `docs/review/attack-surface.md`, `docs/frontier-todos.md`, `docs/privacy-data-map.md`. That means:

- no new top-level tests;
- no new exported names;
- no new parser-named declarations;
- no new primitive kinds or new kinds of filesystem call in a file;
- no moved `process.env` or frontier-TODO lines;
- no new stored collections.

Step 3 changes filesystem calls in `binding-store-file.ts`. If `node scripts/review-surface.mjs --check` then reports a change, stop and report: the attack-surface document is shared with PRs #11/#12.

Do not touch `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`.

## DONE when

All of these pass, and `git status --porcelain` is empty afterwards:

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/auth/dist/test/*.test.js packages/authenticity/dist/test/*.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- The finding IDs, and the date of Charlie's approval.
- The rows added to `docs/audit/protected-changes.md`.
- Before and after for the small-order forgery case and for the corrupt binding file.
- The commands run, with their results.
- "Same-model review only; not an audit."
