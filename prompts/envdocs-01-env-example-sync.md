# envdocs-01-env-example-sync

Repo: bark-recon · base: `frontier/round3b-2026-12` · model: simple (MiniMax M4) · review: Gemini Argon
Commit subject: `fix(review-envdocs-01-env-example-sync): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

`/home/bark/code/bark-queue/reports/2026-12-08/research-08-secret-and-env-handling-audit.md` F6: `.env.example` lacks `BARK_FRONTIER_PROFILE`, `BARK_SYNTHETIC_CHECK`, `BARK_SYNTHETIC_BASE_URL`, `BARK_DEVNET_KEYPAIR`; `docs/venues/helius.md` names `HELIUS_API_KEY` that nothing reads (or wire it: say which); `docs/env.md` lists the profile twice and classes the keypair variable wrongly. Owner D8: an unset `BARK_FRONTIER_PROFILE` refuses (gates-01 implements that): document it that way. `BARK_MAINNET_READ` is the explicit mainnet-read opt-in (owner Q8).

## Steps

Empty placeholders only (never a value), one-line comment each. Fix the env doc rows. If `docs/env.md` is generated, regenerate it with its generator.

## DONE when

All of these pass in the worktree (except the known red gates named below), and `git status --porcelain` is empty afterwards (`dist/` and `node_modules/` stay untracked):

```
npm run build
npm run typecheck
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
