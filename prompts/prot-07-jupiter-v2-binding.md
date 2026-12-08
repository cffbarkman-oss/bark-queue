# prot-07-jupiter-v2-binding: bind Jupiter v2 orders to the request, keep unknown fees unknown, close the test seam

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: fable · risk: order consent display (protected regions in `jupiter-swap-v2.ts`, `providers.test.ts`, `cli/src/providers.ts` `renderOrder`)
Commit subject: `fix(review-prot-07-jupiter-v2-binding): <summary>`
Depends on: `cli-01-display-units-sanitize`, `venues-01-quote-risk-decode`, `prot-05-auth-key-hardening` (protected follow-ups append to `docs/audit/protected-changes.md` one at a time)

**Released 8 Dec 2026.** Protected-path approval: Charlie's 8 Dec 2026 picks N4, N8 and G1 (released one at a time in the listed order; T3 releases the next item when the previous one merges; Charlie's merge of this PR is the sign-off). The queue enforces the order through `depends`.

## Goal and why

The Jupiter v2 order path shows users the terms they are about to consent to. Today it has four problems:

- **Unchecked response.** `parseOrder` never compares the response's mints, amount, swap mode and slippage with the request.
- **Missing fields become values.** Missing fields become `""`, `0n` or `ExactIn`, so an unknown fee renders as a real zero.
- **Assumed decimals.** The CLI's `renderOrder` prints route-hop amounts with assumed decimals.
- **Test seam reaches mainnet.** The `execute` test seam can reach the mainnet host.

Owner rule this item enforces: before consent, show the action, asset, costs and minimum receipt accurately. Unknown must stay unknown.

## Findings covered

- **CLAUDE-decoders-012, v2 half** (medium). The v1 half was done by `venues-01`.
- **CLAUDE-decoders-018** (low). Location: `jupiter-swap-v2.ts`, around lines 166 and 201–203.
- **CLAUDE-web-embed-cli-004** (medium). Location: `parseOrder` at around 227–268, and `cli/src/providers.ts` around 9–26.
- **CLAUDE-web-embed-cli-001, `providers.ts:38` part.** Route-hop decimals inside `renderOrder`.

Read the reports with `git show origin/review/claude-r3b-2026-12:docs/review/<file>`.

## Files you may change (exactly)

- `packages/venues/src/jupiter-swap-v2.ts`
- `packages/venues/test/providers.test.ts`. Its env line 22 is pinned, and the test "parses a live V2 order with fees and expiry" is a protected region.
- `packages/cli/src/providers.ts` (`renderOrder`)
- `packages/cli/test/order-display.synthetic.test.ts`
- `docs/audit/protected-changes.md` (new rows only)

## Steps

1. **Bind the order to the request.** After parsing, reject a v2 order whose input mint, output mint, amount, swap mode or slippage differ from the request. Use the adapter's existing typed error.
2. **Keep missing fields unknown.**
   - Required monetary fields that are missing stay nullable through parsing.
   - `renderOrder` prints `unknown` for them.
   - Any subtotal that has an unknown part is omitted or marked.
3. **Route-hop amounts.** `renderOrder` prints route-hop amounts with the hop asset's real decimals. Use the same denomination lookup `cli-01` used; where decimals are unknown, print base units and the mint.
4. **Test seam.** The `execute` test seam requires a non-routable or explicitly synthetic base URL, and can never reach the mainnet host.
5. **Protected-change rows and regression checks.**
   - Add the protected-change rows (rules below).
   - Add regression checks inside existing top-level tests. Do not alter the assertions of the protected test "parses a live V2 order with fees and expiry" beyond what the new nullable types require. Any change to that test needs its own row.

## Protected-path rules (this item changes protected code)

- For each protected region or whole-path seal that changes, add exactly one row to `docs/audit/protected-changes.md`: `| <region id> | <new sha256> | self | <reason naming the finding IDs> | frontier review: pending |`.
- Compute the digest the way `scripts/check-protected.mjs` does.
- Never edit existing rows or `docs/audit/protected-regions.json`.
- `node scripts/check-protected.mjs` must pass.

## Repository constraints (bark-recon)

Do not change these generated docs: `docs/package-index.md`, `README.md`, `docs/review/attack-surface.md`, `docs/frontier-todos.md`, `docs/privacy-data-map.md`. That means:

- no new top-level tests;
- no new exported names;
- no new parser-named declarations;
- no new primitive kinds;
- no moved `process.env` or frontier-TODO lines (`providers.test.ts` env@22);
- no new stored collections.

Also do not touch `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`.

If a generated doc would change, stop and report.

## DONE when

All of these pass, and `git status --porcelain` is empty afterwards:

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/venues/dist/test/providers.test.js packages/cli/dist/test/order-display.synthetic.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- Finding IDs, and the date of Charlie's approval.
- The rows added to `protected-changes.md`.
- Before and after for a v2 order with a missing fee, and for one with a mismatched mint.
- The commands run, with their results.
- "Same-model review only; not an audit; no order is executed."
