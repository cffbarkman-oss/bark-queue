# prot-08-ws-robustness: make the Solana WebSocket client validate frames, contain callback errors and never leak its URL

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: fable · risk: read-path robustness and credential exposure (protected regions `LogsSubscriber.handleMessage`, `LogsSubscriber.open`)
Commit subject: `fix(review-prot-08-ws-robustness): <summary>`
Depends on: `rpc-01-solana-rpc-read-only` and `prot-06-wallet-embedded-defaults`. The second dependency exists only because protected follow-ups append to `docs/audit/protected-changes.md` one at a time.

**Released 8 Dec 2026.** Protected-path approval: Charlie's 8 Dec 2026 picks N4, N8 and G1 (released one at a time in the listed order; T3 releases the next item when the previous one merges; Charlie's merge of this PR is the sign-off). The queue enforces the order through `depends`. It starts after `rpc-01b-rpc-allowlist-strict` (which owns `packages/solana/src/rpc.ts`) and `prot-06` have merged.

## Goal and why

`packages/solana/src/ws.ts` (`LogsSubscriber`) has these robustness problems:

- It does not validate frame shape.
- It lets a subscriber callback's exception break the socket loop.
- It does not reset backoff after an acknowledgement.
- On reconnect, it does not close and detach the old socket.
- It puts the full, possibly keyed, endpoint into socket errors.

`rpc-01` already made the HTTP client keep its URL private. This item does the same for the WebSocket client.

## Findings covered

- CLAUDE-decoders-015 (low): `ws.ts:90-96`, `:126`, `:170-190`.
- CLAUDE-decoders-016, ws part (low): `ws.ts:118`.
- The AUD-071 residual named in the decoders report.

Read the report with `git show origin/review/claude-r3b-2026-12:docs/review/CLAUDE-decoders.md`.

## Files you may change (exactly)

- `packages/solana/src/ws.ts`
- `packages/solana/test/ws.test.ts`. Its frontier TODO at about line 206 must not move.
- `docs/audit/protected-changes.md` (new rows only)

## Steps

1. Validate the shape of each incoming frame before dispatch. Drop malformed frames and count them.
2. Wrap subscriber callbacks so that an exception is reported and cannot break the receive loop.
3. Reset backoff when a subscription is acknowledged.
4. On reconnect, close and detach the old socket's listeners before opening the new one.
5. Keep the endpoint in a `#private` field. Socket errors must use the existing `safeEndpointHost` helper, or whatever `rpc-01` used, and must never include path or query.
6. Add the protected-change rows (rules below). Add regression checks inside existing top-level tests, using the existing fake-socket test pattern.

## Protected-path rules (this item changes protected code)

- For each changed protected region, add exactly one row to `docs/audit/protected-changes.md`, in the format `| <region id> | <new sha256> | self | <reason naming the finding IDs> | frontier review: pending |`. Compute the digest the way `scripts/check-protected.mjs` does.
- Never edit existing rows, and never edit `docs/audit/protected-regions.json`.
- `node scripts/check-protected.mjs` must pass.

## Repository constraints (bark-recon)

Do not change any of these generated docs: `docs/package-index.md`, `README.md`, `docs/review/attack-surface.md`, `docs/frontier-todos.md`, `docs/privacy-data-map.md`. That means:

- no new top-level tests;
- no new exported names;
- no new parser-named declarations;
- no new primitive kinds;
- no moved `process.env` or frontier-TODO lines;
- no new stored collections.

Do not touch `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`. If a generated doc would change, stop and report.

## DONE when

All of these pass, and `git status --porcelain` is empty afterwards:

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/solana/dist/test/ws.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- Finding IDs.
- The date of Charlie's approval.
- The rows added to `docs/audit/protected-changes.md`.
- Before and after for a throwing callback and for a keyed URL in a socket error.
- Commands run and their results.
- "Same-model review only; not an audit."
