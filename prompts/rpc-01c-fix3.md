# rpc-01c-fix3: continuation of PR #62 (`rpc-01c-rpc-private-endpoint`)

Repo: bark-recon · branch `queue/rpc-01c-rpc-private-endpoint-2026-12-09` (PR #62) · model: Fable 5.2 high
Commit subject: `fix(review-rpc-01c-fix3): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials. Never amend, rebase or force-push. Only fix what the findings below name; do not widen the areas. If a finding cannot be fixed inside the declared areas, put it in a `## Needs Charlie's decision` section instead of editing outside them.

The runner skips the implement step on this continuation: a fresh review runs first, and fix rounds make the change.

## Why this item exists

PR #62's review is clean (blocking=0) but CI fails beyond the trunk's known red line: the runner's later-gate check failed on `check-all --from audit-status: documentation selftests`, and the PR shows failing `gates (22)` and `gates (24)`. Nobody owned the remaining findings; this item does (owner 9 Dec 21:04, give every needs-attention PR an owner).

## Do (source: `/home/bark/code/bark-queue/state/rpc-01c-rpc-private-endpoint/later-gates-* and reviews/rpc-01c-rpc-private-endpoint.round0.md`)

1. Run `node scripts/check-all.mjs --from audit-status` at the branch head, find exactly which documentation selftest fails and why, and fix it inside the declared areas (typically a generated table or digest row that must be regenerated with its generator, or a doc line the selftest pins).
2. Compare against the trunk: a gate that passes on the trunk but fails here is blocking. The only known red line on the trunk is the protected-regions `whole:packages/execution/` digest until PR #52 merges.
3. If the failing selftest needs a file outside the declared areas, do not edit it: put it under `## Needs Charlie's decision` with the exact file and why.

## DONE when

Every finding above is fixed or listed under `## Needs Charlie's decision`; the repo's checks that ran before still pass on the branch head (the only allowed red line is the trunk's known protected-regions line). Evidence in the commit message: finding IDs closed, files changed, commands run with results. "Same-model review only; not an audit; nothing here is cleared for real funds."

---

# ORIGINAL ITEM PROMPT (rpc-01c-rpc-private-endpoint)

# rpc-01c-rpc-private-endpoint: `SolanaRpc` and `HeliusVenue` keep their keyed endpoint private (step 3 of rpc-01)

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: fable · risk: CRITICAL-adjacent (send path guard)
Commit subject: `fix(review-rpc-01c-rpc-private-endpoint): <summary>`


**HOLD.** Waits until PRs #11/#12 are folded (owner decision 7 Dec 23:15, Q2), because this fix must regenerate `docs/privacy-data-map.md` and `docs/review/attack-surface.md`, and must update `packages/venues/test/providers.test.ts:284`, which currently asserts the leak (`venue.rpc.endpoint.includes("api-key=test-key")`). When released, this item does **only step 3** (CLAUDE-decoders-016, SolanaRpc and Helius parts) plus its `JSON.stringify` / error-text regression check; steps 2 and 4 were done by `rpc-01b-rpc-allowlist-strict`. Its areas include those three files, and the generated-document constraints below are lifted for exactly those two generated files (regenerate them with their scripts; no hand edits).

## Goal and why

`@bark/solana`'s `SolanaRpc` is documented as read-only but enforces nothing: `call()` is public, accepts any JSON-RPC method and retries transport failures. A caller holding a signed transaction could submit it through this client, including to mainnet, with automatic resubmission after an ambiguous outcome. That contradicts owner decision 6 Dec #7 ("Outcome unknown. Don't retry.") and the devnet-only rule. The same client exposes its full endpoint (which can carry `?api-key=`) as a public enumerable field, and turns malformed RPC replies into empty observations ("no holders") instead of errors, which breaks "missing evidence never implies safety".

## Findings covered

Source: Claude review on bark-recon #14, report `docs/review/CLAUDE-decoders.md` (read it with `git show origin/review/claude-r3b-2026-12:docs/review/CLAUDE-decoders.md`). The review was at `74c3c9a5`; the trunk has moved, so re-locate every line before editing.

- CLAUDE-decoders-014 (medium): `packages/solana/src/rpc.ts` `call()` / `callOnce()` send and retry any method, including writes.
- CLAUDE-decoders-016 (low), SolanaRpc and Helius parts only: `SolanaRpc.endpoint` is public and enumerable; `HeliusVenue.endpoint` (`packages/venues/src/helius.ts`) is private only to TypeScript, so `JSON.stringify` of either object prints the API key.
- CLAUDE-decoders-017 (low): `SolanaRpc` does not validate the JSON-RPC envelope or result shape; several helpers default a missing `value` to `[]` or `null` (e.g. `{"result":{}}` makes `getTokenLargestAccounts` return `[]`).

## Files you may change (exactly)

- `packages/solana/src/rpc.ts`
- `packages/solana/test/rpc.test.ts`
- `packages/venues/src/helius.ts`
- `packages/venues/test/helius-read.synthetic.test.ts`

## Steps

1. Read `packages/solana/src/rpc.ts` in full. List every JSON-RPC method name its own helper methods send. Then find every external caller: `git grep -n "SolanaRpc\|\.call(" -- packages apps scripts` and record which methods they pass to `call()` (at review time only `packages/cli/src/main.ts` and `packages/cli/src/commands/alerts.ts` construct it).
2. Add a module-private allow-list of read methods (exactly the set found in step 1; all must be reads). In `call()`, before throttling or any fetch, refuse any other method with a clear error and no retry. `sendTransaction`, `sendRawTransaction`, `requestAirdrop` and any other state-changing method must be refused. If an existing caller needs `simulateTransaction`, stop and report rather than allowing it silently. Replace the class comment that says retries are safe "because every method used by this repository is read-only" with one that states the enforced rule.
3. Make the endpoint non-enumerable and private at runtime in `SolanaRpc` (an ECMAScript `#private` field) and expose only what callers need for diagnostics (the host, without path, query or credentials; reuse an existing helper such as `safeEndpointHost` if the package already has one). Errors already built from the endpoint must not carry the query string. Apply the same to `HeliusVenue.endpoint` in `packages/venues/src/helius.ts`. Fix any compile error this causes inside your four files only; if a file outside them reads `.endpoint`, stop and report.
4. For the helpers the review cites (`rpc.ts` around the old lines 201, 241, 317, 334), a reply whose `result` or `value` is missing or the wrong shape must throw the client's existing typed error, not default to `[]`/`null`. A genuinely empty array from the node stays an empty array. Reuse an existing envelope reader (for example `readJsonRpcResult`, if the workspace already exports one) instead of writing a new parser.
5. Regression checks, added inside existing relevant tests in the two test files (see constraint 1): a write method is refused and the injected `fetch` is never called; an allowed read method is still retried on a transport failure; `JSON.stringify(client)` and a thrown error do not contain a synthetic `api-key=` value; `{"result":{}}` for `getTokenLargestAccounts` throws instead of returning `[]`.

## Non-goals

- `packages/solana/src/ws.ts` (protected regions; tracked by held item `prot-08-ws-robustness`).
- A write-capable client, devnet send support, or any cluster policy change.
- `@bark/rpc`, `@bark/venues` HTTP client (`JsonHttpClient` is a protected region), CLI defaults (held item `mainnet-01-read-gating`).

## Repository constraints (bark-recon; read before editing)

bark-recon's gates regenerate committed documents that open draft PRs #11/#12 also change, and some paths are protected. This item must leave all of them byte-for-byte unchanged:

1. No change to `docs/package-index.md`, `README.md` or the count lines in `docs/architecture.md`, `docs/research/bark-map.md`, `docs/state-of-the-project.md`. `scripts/index.mjs` counts top-level `test(`, `test.todo(`, `test.skip(`, `test.only(` lines in `packages/*/test/*.test.ts` and lists every exported name. So add regression checks inside an existing, relevant top-level test (extra assertions, or `await t.test("...", ...)` subtests), not as new top-level tests; and add, rename or remove no exported name of any package entrypoint (new helpers stay module-private).
2. No change to `docs/review/attack-surface.md` (`node scripts/review-surface.mjs --check`). Per file it pins the line of every `process.env` read, every filesystem call, every literal network host, every declared function named `parse*`, `decode*`, `validate*`, `sanitize*`, `normalize*`, `encode*`, `scan*`, `readJson*`, `readBody*`, `assertValid*` or `matchRoute*`, and which primitive kinds a file uses (`JSON.parse`, `JSON.stringify`, `BigInt`, `URL`, `Buffer.from`, `Number.parseInt`, `TextDecoder`, `.json()`, `.text()` and similar). None of your four files has a pinned `process.env` line.
3. No change to `docs/frontier-todos.md` (`node scripts/frontier-todos.mjs --check`): do not shift a line carrying a frontier TODO marker.
4. No change to `docs/privacy-data-map.md` (`node scripts/privacy-data-map.mjs`): add no new stored collection (Map/Set/array fields or variables named like stores, caches, state, journals, records).
5. No protected-region change (`node scripts/check-protected.mjs`; regions in `docs/audit/protected-regions.json`). Do not edit `docs/audit/`, `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`.

If the correct fix genuinely needs one of these to change, do not rename or restructure code just to dodge an inventory. Stop, leave the worktree clean, and say in your final answer which generated file would change and why; the item then waits until #11/#12 are folded.

## DONE when

All of these pass in the worktree, and `git status --porcelain` is empty afterwards (`dist/` and `node_modules/` stay untracked):

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/solana/dist/test/rpc.test.js packages/venues/dist/test/helius-read.synthetic.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- Finding IDs closed (decoders-014, -016 SolanaRpc/Helius parts, -017) and the ws.ts part left to `prot-08-ws-robustness`.
- The exact allow-list, how it was derived (callers found in step 1), and the error a refused method raises.
- Names of the tests extended and the commands above with their result.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

