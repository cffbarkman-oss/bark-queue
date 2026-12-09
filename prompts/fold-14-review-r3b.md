# fold-14-review-r3b: bring PR #14 (Claude review of round3b) up to date so it can merge first

Repo: bark-recon · branch: `review/claude-r3b-2026-12` (PR #14, adopted) · model: Opus 5.5 high · risk: review findings and review tests (not money code)
Commit subject for any commit you add: `fix(fold-14-review-r3b): <summary>`; the merge commit keeps git's default subject.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7–9 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, no keys, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split.

## Why

I8 (8 Dec) and P2 (9 Dec): #14 merges before gate 11b (#50) and before the freeze. #14 holds the ten per-lane findings documents `docs/review/CLAUDE-<lane>.md` (none are on the trunk yet) plus review tests. Since then the rf-* and fix items brought newer versions of most of those review tests into the trunk, so #14 conflicts in about 20 files under `review-tests/`.

## Files you may change (exactly)

- `review-tests/` and `docs/review/` (including generated `docs/review/` files, through their generators only)

## Steps

1. Merge `origin/frontier/round3b-2026-12` into the branch with a real merge commit (no rebase, no force-push; history is kept, I2).
2. Conflicts under `review-tests/`: take the trunk's version. Those files were updated by reviewed, merged fix items and are the current truth. Record each resolved file in the merge commit message.
3. Review tests from #14 that are not on the trunk: run them. A test that asserts a bug the trunk has since fixed must not fail CI: update it to assert the fixed behaviour, citing the finding id and the merged PR, or remove it if the trunk already has an equivalent test (name it). Never weaken a test that still guards an open finding.
4. Keep all ten `docs/review/CLAUDE-<lane>.md` findings documents. Where a finding was fixed by a merged PR, add a one-line "fixed in bark-recon #N" note (G8: a merged PR may be cited as provenance); do not rewrite findings.
5. Run `npm run build`, `npm run typecheck`, `npm test`, `npm run check`. Report any red gate other than the trunk's known `whole:packages/execution/` protected-regions line.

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
