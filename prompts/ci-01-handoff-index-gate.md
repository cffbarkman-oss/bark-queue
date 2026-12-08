# ci-01-handoff-index-gate: make the `handoff index` gate pass on the bark-recon base branch

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: opus (Claude, high effort) · risk: CI/docs only (generated index)
Commit subject: `ci(ci-01-handoff-index-gate): <summary>`

## Goal and why

The CI jobs `gates (22)` and `gates (24)` fail on every PR into `frontier/round3b-2026-12`, and on the base branch itself, with:

```
FAIL handoff index (222ms)
docs/handoff/INDEX.md is stale; run node scripts/handoff-index.mjs --write
```

The gate is `node scripts/handoff-index.mjs --check`, wired in `scripts/check-all.mjs` (`["handoff index", ["node", "scripts/handoff-index.mjs", "--check"]]`). Because it is red everywhere, Charlie cannot use the checks to tell which queue PRs are safe to merge.

## Root cause (diagnosed 2026-12-08)

`docs/handoff/INDEX.md` still shows `pending runner commit` in the commit column of the `[wave4-131]` row. The generator writes that marker only while the commit that introduced a runner handoff is HEAD itself, because a commit cannot contain its own hash. wave4-131 was committed as `74c3c9a5`, and later commits (the merges of queue PRs #22, #23, #24 and #26) moved HEAD on. So the marker should have matured into `` `74c3c9a` ``, but nobody regenerated the index afterwards.

Regenerating the index on the base head (`node scripts/handoff-index.mjs --write`) changes exactly one line, the wave4-131 row:

```
-| [wave4-131](wave4-131-wave4-consolidation.md) | 2026-12-07 | pending runner commit | ...
+| [wave4-131](wave4-131-wave4-consolidation.md) | 2026-12-07 | `74c3c9a` | ...
```

After that, `--check` passes, and it still passes after the change is committed and after a further empty commit (tested in a scratch worktree).

## Files you may change (exactly)

- `docs/handoff/INDEX.md` (generated; regenerate it, do not hand-edit rows)
- `scripts/handoff-index.mjs` and `scripts/handoff-index.test.mjs` **only if** you find that the check itself is wrong (see step 3)

## Steps

1. On the current trunk head, run `node scripts/handoff-index.mjs --check` and record the output. Confirm the stale line(s) with `node scripts/handoff-index.mjs --write && git diff docs/handoff/INDEX.md`.
2. If the only change is the matured commit hash(es) described above, keep the regenerated `docs/handoff/INDEX.md` and commit it.
3. Only if the regenerated index is wrong (for example it drops rows, changes other rows, or `--check` fails again right after committing), investigate `scripts/handoff-index.mjs` (the `pending` / "head" logic in `updateIndex`, around lines 300-350). Fix the check only if the check is wrong, and add a regression case to `scripts/handoff-index.test.mjs` that reproduces it.
4. Commit, then run `node scripts/handoff-index.mjs --check` again on the committed tree to prove it stays green.

## Non-goals

- Do not skip, disable, delete or make non-blocking the `handoff index` gate, and do not change `.github/` workflows or `scripts/check-all.mjs`.
- Do not edit any handoff document other than the generated `INDEX.md`.
- Do not touch PRs #11/#12 or their branches.

## Repository constraints (bark-recon; read before editing)

1. **Package index and test counts.** No change to `docs/package-index.md`, `README.md` or the count lines in `docs/architecture.md`, `docs/research/bark-map.md` and `docs/state-of-the-project.md`. Add no new top-level `test(`, `test.todo(`, `test.skip(` or `test.only(` lines; add, rename or remove no exported name.
2. **Attack surface, frontier TODOs, privacy map.** Leave `docs/review/attack-surface.md`, `docs/frontier-todos.md` and `docs/privacy-data-map.md` unchanged.
3. **Protected regions.** No protected-region change (`node scripts/check-protected.mjs`). Do not edit `docs/audit/`, `docs/env.md`, root `package.json` or `.github/`. Exception for this item only: the generated `docs/handoff/INDEX.md` is the file this item fixes.

## DONE when

All of these pass in the worktree **after committing**, and `git status --porcelain` is empty afterwards:

```
node scripts/handoff-index.mjs --check
node --test --test-reporter=tap scripts/handoff-index.test.mjs
node scripts/index.mjs --check
node scripts/check-protected.mjs
npm run check
```

`npm run check` must not report `FAIL handoff index`.

## Evidence for the commit message / PR text

- The exact diff of `docs/handoff/INDEX.md` (which row changed, old and new commit cell).
- Whether the generator or the check was changed, and why (expected: no).
- `--check` result before, after regeneration, and after committing.
- "Same-model review only; not an audit; CI/docs fix, no funds move."
