# exec-01-keeper-market-mint: bind every keeper market input to the order's mint (execution-003)

Repo: bark-recon · base: `frontier/round3b-2026-12` · model: Fable 5.2 high · risk: **CRITICAL** money path (protected `packages/orders/src/keeper.ts`, `packages/runner/src/market.ts` (F17), `orders.ts`)
Commit subject: `fix(review-exec-01-keeper-market-mint): <summary>` · Depends on: `rf-execution` (PR #21) merged.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why (owner picks N3, N5, 8 Dec)

execution-003 (high): the keeper can fire one token's conditional order on **another token's** price, because the market input it evaluates is not bound to the order's mint. #21 could not fix it because the protected files were outside its areas. N5: queue it now, release after #21 merges, CRITICAL on Fable, one at a time, two fresh reviewers and Charlie's merge. Never record execution-003 as closed until this PR merges.

Read: `docs/review/` finding execution-003 on the trunk (search `execution-003`), the #21 review comments (`gh pr view 21 -R cffbarkman-oss/bark-recon --comments`), and `/home/bark/code/bark-queue/reports/2026-12-08/research-02-test-gap-execution-orders.md` (keeper and market sections, F4).

## Also fix (low, same files)

- `tick` fails open on an invalid trailing distance (a non-finite, zero or negative trailing distance must refuse the order, not evaluate it).

## Steps

1. Make the market input carry its mint (and venue/quote where the type has them) and make the keeper refuse (not fire, not mark fired) any order whose mint differs from the input's mint. Prefer a type-level binding plus a runtime check.
2. Keep F17 (4 Dec, DECISIONS): keep the audit's keeper market-input change in `market.ts`; extend it, do not revert it.
3. Regression tests inside existing top-level tests: order for mint A + price for mint B → no fire, no state change; same mint → unchanged behaviour; invalid trailing distance → refused. Add the scenario in `packages/integration/src/scenario.ts` only if an existing scenario covers the keeper loop.
4. Protected rows as below.

## Protected-path rules (this item changes protected code)

- For each changed protected region or whole-path seal, add exactly one row to `docs/audit/protected-changes.md`: `| <region id> | <new sha256> | self | <reason naming the finding IDs> | frontier review: pending |`. Compute the digest the way `scripts/check-protected.mjs` does (`scripts/register-self-row.mjs` helps). The edit and its row arrive in the **same commit**.
- Never edit an existing row or `docs/audit/protected-regions.json`. `node scripts/check-protected.mjs` must pass.
- Charlie's merge (Rebase and merge, owner pick N4) is the sign-off. Same-model review is not an audit.

## Repository constraints (bark-recon; read before editing)

bark-recon's gates regenerate committed documents that open draft PRs #11/#12 also change. Unless this prompt lists one of them in "Files you may change", leave all of these byte-for-byte unchanged:

1. `docs/package-index.md`, `README.md` and the count lines in `docs/architecture.md`, `docs/research/bark-map.md`, `docs/state-of-the-project.md` (`node scripts/index.mjs --check`, `node scripts/counts.mjs --check`). `scripts/index.mjs` counts top-level `test(`, `test.todo(`, `test.skip(`, `test.only(` lines in `packages/*/test/*.test.ts` and lists every exported name. So add new checks **inside an existing, relevant top-level test** (extra assertions or `await t.test("...", ...)` subtests), not as new top-level tests, and add, rename or remove no exported name. A brand-new test file adds tests to the index: only create one where this prompt says so.
2. `docs/review/attack-surface.md` (`node scripts/review-surface.mjs --check`): it pins per-file lines of `process.env` reads, filesystem calls, network hosts, `parse*`/`decode*`/`validate*`-style function declarations and primitive kinds.
3. `docs/frontier-todos.md` and `docs/test-todos.md` (`node scripts/frontier-todos.mjs --check`, `node scripts/test-todos.mjs --check`): do not shift a line carrying a frontier TODO marker or a `test.todo`.
4. `docs/privacy-data-map.md` (`node scripts/privacy-data-map.mjs`): add no new stored collection.
5. Never edit `docs/handoff/`, `docs/env.md`, root `package.json`, `.github/` or `docs/audit/commit-scope.json` unless listed below.

If the correct change genuinely needs one of these to change, do not restructure code to dodge an inventory. Stop, leave the worktree clean, and put it under "Needs Charlie's decision" in your final answer (the item then waits until #11/#12 are folded).

## DONE when

All of these pass in the worktree (except the known red gates named below), and `git status --porcelain` is empty afterwards (`dist/` and `node_modules/` stay untracked):

```
npm run build
npm run typecheck
node --test packages/orders/dist/test/*.test.js packages/runner/dist/test/market.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/check-protected.mjs
npm run check
```

Known pre-existing red gates on the trunk: the CI-schema runner pin (`scripts/ci-workflow-schema.mjs` expects `ubuntu-latest`; fixed by `ci-02`) and the handoff index (fixed by `ci-01`, PR #32). If `npm run check` fails only on those, say so in the PR text; do not fix them here.

## Evidence for the commit message / PR text

- The finding IDs closed (and any left open, with why).
- What changed, file by file, and the commands above with their results.
- "Same-model review only; not an audit; nothing here is cleared for real funds."
