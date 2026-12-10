# rev-fable-prot-01: continuation of `prot-01-execution-state-lows`

This is the extra **Fable 5.2** review that owner decision P4 (9 Dec 2026) requires for money, wallet, on-chain and authority items that were reviewed Opus + Opus during the Fable fallback. The implementation is finished on PR #52; the runner skips the implement step and starts with your review.
Owner decision P11 (9 Dec) already settled the open question: #52 merges as the closed-DTO part, and binding orders to the creating key is a separate protected follow-up (prot-01b). Do not raise it again as an owner question; server-api-008 stays open.

---

# ORIGINAL ITEM PROMPT (prot-01-execution-state-lows)

# prot-01-execution-state-lows: close the small execution-state gaps and bind order reads to their owner

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: fable · risk: money path (protected `packages/execution/`)
Commit subject: `fix(review-prot-01-execution-state-lows): <summary>`
Depends on: `rf-execution`, `rf-messaging-gates`, `rf-ledger-curve`, `rf-programs-wallet`, `pnl-01-quote-denomination`, `server-01-ratelimit-history-routes`, `mainnet-01-read-gating`. The `mainnet-01-read-gating` dependency exists only because all protected follow-ups append to `docs/audit/protected-changes.md` one at a time.

**HOLD.** This item changes the protected `packages/execution/` package. It needs Charlie's approval for a protected-path change, given after the rf batches have merged. Do not start it until that approval exists.

## Goal and why

The review found four low-severity gaps in order state and settlement checks. On their own they are not exploitable, but they weaken the guarantees the recovery and consent rules rely on (owner decision 6 Dec #7: "Outcome unknown. Don't retry."):

- **execution-010.** `order-state.ts` accepts chain status for orders that have no signature.
- **execution-012.** `settlement.ts` has no explicit anomaly status for wrong-sign balance deltas, and accepts `minOut <= 0`.
- **execution-013.** `policy.ts` does not cap slippage at 10,000 bps, warns on high slippage only in some modes, leaves fees unbounded, and uses non-integer lamports.
- **server-api-008, order part.** Any valid key can read any order by request ID. The stored record, including upstream error objects, is returned as is.

## Findings covered

- CLAUDE-execution-010, -012 and -013 (low), in `docs/review/CLAUDE-execution.md`.
- CLAUDE-server-api-008 (low), the principal-binding and closed-DTO part, in `docs/review/CLAUDE-server-api.md`. The `no-store` header was already done by `server-01`.

Read each report with `git show origin/review/claude-r3b-2026-12:<path>`. The review was at `74c3c9a5`, so re-locate lines before editing.

## Files you may change (exactly)

- `packages/execution/src/order-state.ts`
- `packages/execution/src/settlement.ts`
- `packages/execution/src/policy.ts`
- `packages/execution/test/` (existing test files only)
- `packages/server/src/server.ts` (the orders read route only)
- `packages/server/test/server.test.ts` (append below its pinned `process.env` lines 27–32)
- `docs/audit/protected-changes.md` (new rows only)

## Steps

1. **execution-010.** Refuse a chain-status transition for an order with no signature, using the module's existing error style.
2. **execution-012.** Add an explicit anomaly status for wrong-sign deltas, and reject `minOut <= 0`. Before adding the status, check every consumer of the settlement status union with `git grep`. If a consumer outside your files would need a change, stop and report.
3. **execution-013.**
   - Cap slippage at 10,000 bps everywhere, including `parsePolicy` (owner pick N7, 8 Dec 2026: today it admits 100,000 bps).
   - Warn on high slippage in every mode, using the existing threshold.
   - Bound fees using existing constants, and do not invent fee numbers. Owner rule: do not change fee logic or amounts; only reject values outside the declared range.
   - Use integer lamports.
4. **server-api-008, order part.**
   - Bind each order to the principal that created it, using whatever the store already records. If nothing records the principal, stop and report: that needs a store change.
   - Return a closed DTO with a bounded error code instead of the raw record.
   - A different principal gets the same answer as an unknown order.
5. **Protected-change rows.** Add one row per changed protected region or seal (rules below).
6. **Regression checks.** Add them inside existing top-level tests. Cover:
   - each refusal above;
   - that the existing valid paths are unchanged.

## Protected-path rules (this item changes protected code)

- For each protected region or whole-path seal whose digest changes, add exactly one row to `docs/audit/protected-changes.md`, in the existing format:
  `| <region id> | <new sha256> | self | <reason naming the finding IDs> | frontier review: pending |`
- Compute the digest the way `scripts/check-protected.mjs` does.
- Never edit existing rows, and never edit `docs/audit/protected-regions.json`.
- `node scripts/check-protected.mjs` must pass.
- Fable reviews this item. Charlie is the named human reviewer up to devnet.

## Repository constraints (bark-recon)

- Make no change to these generated documents: `docs/package-index.md`, `README.md`, `docs/review/attack-surface.md`, `docs/frontier-todos.md`, `docs/privacy-data-map.md`.
- That rules out:
  - new top-level tests;
  - new exported names;
  - new parser-named declarations (`parse*`, `decode*`, `validate*`, `sanitize*`, `normalize*`, `encode*`, `scan*`, `readJson*`, `readBody*`, `assertValid*`, `matchRoute*`);
  - new primitive kinds in a file;
  - moved `process.env` or frontier-TODO lines;
  - new stored collections.
- Do not touch `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`.
- If the correct fix needs a generated document to change, stop and report which one.

## DONE when

All of these pass, and `git status --porcelain` is empty afterwards:

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/execution/dist/test/*.test.js packages/server/dist/test/server.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- The finding IDs, and Charlie's protected-path approval (date and time).
- The rows added to `protected-changes.md`.
- Before and after for each refusal.
- The commands run and their results.
- "Same-model review only; not an audit; not cleared for real funds."
