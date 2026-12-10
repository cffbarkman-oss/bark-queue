# test-fees-01-consent-terminal-matrix: Fees: idempotency-key mutation matrix, quarantine and zero-net reservation

Repo: bark-recon · base: `frontier/round3b-2026-12` · model: hard (OpenCode) · review: Gemini Argon **plus** Opus 5.5 high (money path, owner 8 Dec 19:10)
Commit subject: `fix(review-test-fees-01-consent-terminal-matrix): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

Mutate every request field under a reused key, including cross-operation and post-restart pending conflicts; add first-attempt success and post-success quarantine cases; malformed-sheet rejection vectors; prove a positive-gross/zero-net review cannot reserve. **A 0% fee sheet must be accepted** (owner F1 B, F3); if today's code rejects it, add a labelled characterization and list it for `backend-01`. Keep all expected fee arithmetic unchanged.

Source: `/home/bark/code/bark-queue/reports/2026-12-08/research-01-test-gap-money-packages.md` (read the package section and the matching "Suggested next steps" entry first). Money oracles and checks are allowed as **test-only** (5 Dec N8); they are not qualification artefacts.

## Files you may change (exactly)

- `packages/frontier-fees/test/store-contract.synthetic.ts`
- `packages/frontier-fees/test/store.synthetic.test.ts`
- `packages/frontier-fees/test/waterfall.synthetic.test.ts`
- `packages/frontier-fees/test/fixtures.synthetic.ts`

Add checks inside existing top-level tests only.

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
node --test packages/<package>/dist/test/<the files you changed>.js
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
