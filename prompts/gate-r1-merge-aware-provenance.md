# gate-r1-merge-aware-provenance: protected-change and audit-status provenance must survive merge commits

Repo: bark-recon · base: `frontier/round3b-2026-12` · model: Fable 5.2 high · risk: **CRITICAL** (gate 39 protects every money path)
Commit subject: `ci(gate-r1-merge-aware-provenance): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

Source: BLOOM `docs/bark/recon-import/GATE-INVENTORY.md` (read with `git -C /home/bark/code/BLOOM show origin/main:docs/bark/recon-import/GATE-INVENTORY.md`) (sections 6, 7, 8.2 and 9) and owner picks G1-G10, I3, I7 (DECISIONS.md, 8 Dec). The import plan is BLOOM `docs/bark/recon-import/IMPORT-PLAN.md`. G10: one gate family per PR, made in bark-recon before the import; gates 11 and 39 are CRITICAL (two fresh reviews and Charlie's sign-off). A green gate is never an approval.

Gate 39 (`scripts/check-protected.mjs`) finds the commit that introduced each `self` row by walking the **first-parent** history of `docs/audit/protected-changes.md` and rejects an introducing commit if *any* parent already has the row. A two-parent merge commit (GitHub's PR checkout, and the history-preserving BLOOM import, owner I2) therefore fails. Gate 40 (`scripts/audit-status.mjs`) has the same first-parent dependency. Owner I3 picked "make the two lookups merge-aware" over a ruleset bypass or a regenerated baseline. Until this lands, protected PRs merge with Rebase and merge (N4/I4).

## Required behaviour

1. The introducing commit of a row is the commit on the **first-parent chain** of the checked ref where the row first appears; when that commit is a merge, attribute the row to the commit **inside the merged side** that added it, and check the digest rules (recorded digest at that commit, different at every parent of *that* commit) there.
2. Nothing gets weaker: a row added later to cover an earlier edit still fails; a row whose edit and row arrive in different commits still fails; a re-baseline still fails; a merge commit that itself changes protected content without a row (an "evil merge") must fail.
3. Same treatment for gate 40's commit lookups.
4. Synthetic tests (temp git repos, no network) for: linear history (unchanged), squash, rebase, a two-parent PR merge, a merge of a long-lived branch with several row commits, an evil merge, a late row, and a row/edit split across commits.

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
node --test scripts/check-protected.synthetic.test.mjs scripts/audit-status.test.mjs
node scripts/audit-status.mjs --check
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
