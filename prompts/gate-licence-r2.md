# gate-licence-r2: continuation of PR #56 for owner pick A4

Repo: bark-recon · branch `queue/gate-licence-combined-scope-2026-12-09` (PR #56) · model: Opus 5.5 high
Commit subject: `fix(review-gate-licence-r2): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

The runner skips the implement step on this continuation: a fresh review runs first and checks the requirement below, and fix rounds make the change. Never amend, rebase or force-push.

## Owner decision A4 (9 Dec), one-off like A6 (do not raise it again)

1. **Generator-only** update of exactly the two digest cells of `docs/privacy-data-map.md` for `scripts/licence-check.mjs` and `scripts/sbom.mjs` (run `node scripts/privacy-data-map.mjs`; the expected values are in the `ef9b5e92`/`fb891bc8` commit messages). Nothing else in that file may change.
2. **Generator-only** regeneration of exactly the three changed rows of `docs/review/attack-surface.md` (licence-check sinks, sbom sinks, licence-check parsers; `node scripts/review-surface.mjs --write`). Nothing else may change.
3. Update `docs/runbooks/licence-gate.md` and the gate-22 row of `docs/verification.md` to the new whole-tree, fail-closed gate: register entries in `docs/licences-retained.json`, `<file>.licences.json`, nested lock files and manifest copies, with one worked example each.

Source: `/home/bark/code/bark-queue/reviews/gate-licence-combined-scope.round2.r2.md` (D1-D3). The two "privacy data map" and "review attack surface" gates must turn green; everything else stays as reviewed.

## DONE when

`npm run build`, `node scripts/privacy-data-map.mjs --check`, `node scripts/review-surface.mjs --check`, the licence gate and `npm run check` pass on the branch head (except the known trunk line). Known pre-existing red gate on the trunk: protected-regions `whole:packages/execution/` (expected `36d18efa…`, got `49e2780e…`) until PR #52 merges. If `npm run check` fails only on that line, say so in the PR text and do not fix it here. Any other gate that is green on `origin/frontier/round3b-2026-12` and red on your branch is yours to fix, or an owner question if no change inside your files can clear it.

## Evidence for the commit message / PR text

- The finding IDs closed (and any left open, with why).
- What changed, file by file, and the commands above with their results.
- "Same-model review only; not an audit; nothing here is cleared for real funds."
