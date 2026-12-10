# test-exec-01-order-state-resolution: Execution: unknown→landed/failed/pending after evidence and restart; markRejected; expiry immunity

Repo: bark-recon · base: `frontier/round3b-2026-12` · model: standard (OpenCode) · review: Gemini Argon plus Opus 5.5 high (execution is money path)
Commit subject: `fix(review-test-exec-01-order-state-resolution): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

Closes F1/F2/F3/F11: drive unknown→landed/failed/pending after evidence arrives and after restart; pin the pre-submission chain-status contract (or assert the guard if rf-execution/prot-01 added one); markRejected success paths; submitted-order expiry immunity; restart continuation to terminal. AUD-006 boundary (6 Dec #7: prove it cannot still land and did not already execute; expiry alone is not enough).

Source: `/home/bark/code/bark-queue/reports/2026-12-08/research-02-test-gap-execution-orders.md` (read the findings and the matching "Suggested next steps" entry).

## Files you may change (exactly)

- `packages/execution/test/order-state.test.ts`
- `packages/execution/test/order-store.test.ts`

## Test-only rules

- Change **test files only** (the files listed below). No production source change, no fee-rate, fee-sheet, amount, rate or split change, no weakening or deleting of an existing assertion.
- `node:test` + `node:assert/strict`; synthetic fixtures carry the repo's `synthetic` marking and `.synthetic.test.ts` naming where the package uses it; temp files only under `os.tmpdir()`; no network.
- Where today's code cannot meet a guarantee, add a clearly labelled **non-qualifying characterization** (assert today's behaviour, comment `// characterization, not qualification: <finding id>`) or a `test.todo` **only if** this prompt allows touching `docs/test-todos.md`; never change production code to make a test pass, and never claim qualification.
- Every new assertion must be able to fail: for each new check, say in the PR text which mutation of the source would make it fail.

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
node --test <the dist/test files you changed>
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
