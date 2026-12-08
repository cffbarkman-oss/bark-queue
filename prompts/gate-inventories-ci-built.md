# gate-inventories-ci-built: large inventories become CI artefacts

Repo: bark-recon · base: `frontier/round3b-2026-12` · model: Opus 5.5 high · risk: MEDIUM-HIGH (attack-surface inventory feeds the outside audit)
Commit subject: `ci(gate-inventories-ci-built): <summary>` · Depends on: both folds, ci-02, gate-registers-symbol-pin.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

Source: BLOOM `docs/bark/recon-import/GATE-INVENTORY.md` (read with `git -C /home/bark/code/BLOOM show origin/main:docs/bark/recon-import/GATE-INVENTORY.md`) (sections 6, 7, 8.2 and 9) and owner picks G1-G10, I3, I7 (DECISIONS.md, 8 Dec). The import plan is BLOOM `docs/bark/recon-import/IMPORT-PLAN.md`. G10: one gate family per PR, made in bark-recon before the import; gates 11 and 39 are CRITICAL (two fresh reviews and Charlie's sign-off). A green gate is never an approval.

Owner G4 (design A): the package index and the attack-surface inventory (gates 26, 62, and the related gates 67, 68: identify them from `docs/verification.json`) are the main collision source. Build them in the CI `gates` job as uploaded artefacts; commit only a short, sorted acknowledgement list keyed by stable names (route path, environment variable name, script name, package export). CI fails on any entry the list does not explain.

## Required behaviour

1. The generators gain an artefact mode; `--check` compares the generated names with the committed `.ack` lists. New, unacknowledged names fail; removed names fail until removed from the list.
2. CI uploads the full documents as artefacts. Artefact retention: raise to 90 days for these artefacts (outside-audit need) and record that in `docs/ci.md`. The workflow schema (gate 78) must still pass: update `scripts/ci-workflow-schema.mjs` only if the step shape requires it, and then add it to this item's PR text as a Needs-Charlie note because it is outside these areas.
3. Remove the committed full documents only after the ack lists exist and pass; keep a one-paragraph stub at the old path saying where the artefact is.
4. Tests in the existing synthetic tests.

## DONE when

All of these pass in the worktree (except the known red gates named below), and `git status --porcelain` is empty afterwards (`dist/` and `node_modules/` stay untracked):

```
npm run build
npm run typecheck
node --test scripts/review-surface.synthetic.test.mjs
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
