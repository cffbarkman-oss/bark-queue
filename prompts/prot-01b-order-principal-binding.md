# prot-01b-order-principal-binding: an order can only be read by the key that created it

Repo: bark-recon · base: `frontier/round3b-2026-12` · model: Fable 5.2 high (two reviewers) · risk: CRITICAL (authorization, protected `packages/execution/`)
Commit subject: `fix(review-prot-01b-order-principal-binding): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7–9 Dec sections first, including "Owner decisions 9 Dec 2026 (night picks P1–P12)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Why

Finding CLAUDE-server-api-008 (rest of step 4 of prot-01, PR #52). Orders do not record the principal (API key) that created them, so any valid key can read any order by request id. Owner decision P11 (9 Dec 2026): merge #52 as is, and fix the binding in this separate protected item. server-api-008 stays open until this merges.

## Files you may change (exactly)

- `packages/execution/src/order-record.ts`, `packages/execution/src/order-store.ts`, `packages/execution/test/`
- `packages/server/src/server.ts`, `packages/server/test/server.test.ts`
- `docs/openapi.json` (only the order route responses), `docs/privacy-data-map.md` (through its generator), `docs/audit/protected-changes.md` (append rows only)

## Steps

1. Record the creating principal on `register` in `OrderRecord`; `orderRecordDefect` refuses a record without one. Records stored before this change (no principal) are readable by no key and are reported, never silently assigned.
2. Pass the authenticated principal into the order route. Any other principal gets exactly the same `not_found` 404 as an unknown id (no timing or body difference you can test for).
3. Tests: owner reads its order; another valid key gets the identical 404; legacy record without principal is unreadable; restart/reload keeps the binding. A mutation (drop the principal check) must fail a test.
4. Record the `whole:packages/execution/` digest and the new rows in `docs/audit/protected-changes.md` as the protected rules require.
5. Run `npm run build`, `npm run typecheck`, `npm test` and `npm run check`.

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
node --test scripts/ci-workflow-schema.synthetic.test.mjs
node scripts/ci-workflow-schema.mjs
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
