# gate-registers-symbol-pin: registers keyed by file + enclosing symbol

Repo: bark-recon · base: `frontier/round3b-2026-12` · model: Opus 5.5 high · risk: MEDIUM (review aids for authority/compliance boundaries)
Commit subject: `ci(gate-registers-symbol-pin): <summary>` · Depends on: both #11/#12 folds (they change these documents).

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

Source: BLOOM `docs/bark/recon-import/GATE-INVENTORY.md` (read with `git -C /home/bark/code/BLOOM show origin/main:docs/bark/recon-import/GATE-INVENTORY.md`) (sections 6, 7, 8.2 and 9) and owner picks G1-G10, I3, I7 (DECISIONS.md, 8 Dec). The import plan is BLOOM `docs/bark/recon-import/IMPORT-PLAN.md`. G10: one gate family per PR, made in bark-recon before the import; gates 11 and 39 are CRITICAL (two fresh reviews and Charlie's sign-off). A green gate is never an approval.

Owner G3 (design B, BLOOM `docs/bark/recon-import/GATE-INVENTORY.md` (read with `git -C /home/bark/code/BLOOM show origin/main:docs/bark/recon-import/GATE-INVENTORY.md`) §5.2): keep the four committed registers (gates 7 recon-fence-sites, 9 compliance-sites, 31 frontier TODOs, 32 test TODOs) but key each row by **file + enclosing symbol** (function, class member or test title, with an ordinal when one symbol holds several entries; a documented fallback key for top-level entries), drop `file:line`, `#L` links and grand totals. Unrelated line shifts must no longer change them.

## Required behaviour

1. Same coverage as today: every site/marker still appears exactly once; a new site still fails `--check` until the document is regenerated.
2. Regenerate the four documents with the generators. Update the JSON schema for frontier TODOs if the shape changes.
3. Tests: inserting lines above a site leaves the document unchanged; adding a site changes it; moving a site to another function changes it; two sites in one function get ordinals.

## DONE when

All of these pass in the worktree (except the known red gates named below), and `git status --porcelain` is empty afterwards (`dist/` and `node_modules/` stay untracked):

```
npm run build
npm run typecheck
node --test scripts/recon-fence-sites.synthetic.test.mjs scripts/compliance-sites.synthetic.test.mjs scripts/test-todos.synthetic.test.mjs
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
