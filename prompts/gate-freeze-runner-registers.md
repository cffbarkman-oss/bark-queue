# gate-freeze-runner-registers: freeze docs/handoff and docs/frontier/STATUS.md

Repo: bark-recon · base: `frontier/round3b-2026-12` · model: Opus 5.5 high · risk: MEDIUM
Commit subject: `ci(gate-freeze-runner-registers): <summary>` · Depends on: ci-01 (#32) merged, ci-02, both folds.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

Source: BLOOM `docs/bark/recon-import/GATE-INVENTORY.md` (read with `git -C /home/bark/code/BLOOM show origin/main:docs/bark/recon-import/GATE-INVENTORY.md`) (sections 6, 7, 8.2 and 9) and owner picks G1-G10, I3, I7 (DECISIONS.md, 8 Dec). The import plan is BLOOM `docs/bark/recon-import/IMPORT-PLAN.md`. G10: one gate family per PR, made in bark-recon before the import; gates 11 and 39 are CRITICAL (two fresh reviews and Charlie's sign-off). A green gate is never an approval.

Owner G6: the runners that wrote `docs/handoff/INDEX.md` and `docs/frontier/STATUS.md` are retired. Stop running gates 34-37 (handoff index, frontier status and their selftests) and instead **pin both trees byte for byte** (sha256 per file plus the file list), the way BLOOM pins its history documents. Any change to a frozen file fails.

## Required behaviour

1. A small `scripts/history-pins.mjs --check` (or an extension of an existing pin script if one fits better; say which) with the pinned digests; wire it into `scripts/check-all.mjs` in place of gates 34-37; update `docs/verification.json`/`.md` with their generator and `docs/gates.md`.
2. Keep `handoff-index.mjs` and `frontier-status.mjs` in the tree (history) but out of the default check; record why in `docs/gates.md`.
3. Test: editing one byte of a frozen file fails; adding a file under `docs/handoff/` fails.
4. Adding/removing gates changes `docs/review/attack-surface.md` (script list): if it must change, put it under "Needs Charlie's decision" instead of editing it.

## DONE when

All of these pass in the worktree (except the known red gates named below), and `git status --porcelain` is empty afterwards (`dist/` and `node_modules/` stay untracked):

```
npm run build
npm run typecheck
node scripts/history-pins.mjs --check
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
