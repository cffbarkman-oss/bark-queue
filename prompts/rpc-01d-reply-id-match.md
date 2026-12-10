# rpc-01d-reply-id-match: compare each JSON-RPC reply id with the request id, and guard `callOnce`

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: Opus 5.5 high · risk: read-only RPC client strictness (no signing, no funds)
Commit subject: `fix(review-rpc-01d-reply-id-match): <summary>`
Depends on: `rpc-01b-rpc-allowlist-strict` (PR #41), which owns `packages/solana/src/rpc.ts` until it merges.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Goal and why

PR #41 type-checks the reply id but does not compare it with the request id, because three tests outside its areas answer every request with `id: 1` (review: `/home/bark/code/bark-queue/reviews/rpc-01b-rpc-allowlist-strict.round0.md`, "Needs Charlie's decision" item 1 and the first low finding). A reply that belongs to another request must be refused, never decoded: missing or mismatched evidence never reads as valid.

## Files you may change (exactly)

- `packages/solana/src/rpc.ts`
- `packages/solana/test/rpc.test.ts`
- `packages/cli/test/account-validation.synthetic.test.ts`
- `packages/venues/test/account-validation.synthetic.test.ts`

## Steps

1. In `call()` / `callOnce()`, pass the request's own id to `readJsonRpcResult` as the expected id, so a reply with another id is an "invalid response" error (code 0, not retried).
2. Repeat the `READ_METHODS` check at the top of `callOnce()`, so the allow-list cannot be bypassed through the private method.
3. Change the test doubles in the two `account-validation` test files to echo the request id. Change nothing else in them and delete no test.
4. Add subtests in `rpc.test.ts`: a mismatched numeric id, a mismatched string id, and `rpc["callOnce"]("sendTransaction", [])` refused with zero fetches.

## Repository constraints (bark-recon)

- Make no change to generated docs (`docs/package-index.md`, `README.md`, `docs/review/attack-surface.md`, `docs/frontier-todos.md`, `docs/privacy-data-map.md`), `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`. If an inventory gate fails because a pinned line moved, restructure nothing to dodge it: stop and report it under "Needs Charlie's decision".
- Do not add a `process.env` read or a filesystem call.
- Nothing here may contact devnet or mainnet.

## DONE when

All of these pass, and `git status --porcelain` is empty afterwards:

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/solana/dist/test/*.test.js packages/venues/dist/test/*.test.js packages/cli/dist/test/*.test.js
node scripts/review-surface.mjs --check
node scripts/index.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-commit-scope.mjs
```

`npm run check` may still be red on the trunk's known reds (handoff index until #32 merges; protected-regions until #46 merges). Compare with the trunk and list only differences.

End your final message with a short summary, the finding ids closed, "Same-model review only; not an audit", and the line `DONE rpc-01d-reply-id-match`.
