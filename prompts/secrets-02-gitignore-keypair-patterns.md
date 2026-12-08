# secrets-02-gitignore-keypair-patterns

Repo: bark-recon · base: `frontier/round3b-2026-12` · model: simple (MiniMax M4) · review: Gemini Argon plus Opus 5.5 high (key handling)
Commit subject: `ci(secrets-02-gitignore-keypair-patterns): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

`/home/bark/code/bark-queue/reports/2026-12-08/research-08-secret-and-env-handling-audit.md` F3: standard keypair and certificate files are not ignored.

## Steps

1. Add `*.env` (keep `.env.example` tracked with a `!` rule), `.env.*` except `.env.example`, `*.pem`, `*.key`, `id.json`, `keypair*.json`, `*-keypair.json`.
2. Confirm with `git check-ignore -v` that no tracked file becomes ignored (`git ls-files -ci --exclude-standard` must print nothing) and that test fixtures that must stay tracked still are.

## DONE when

All of these pass in the worktree (except the known red gates named below), and `git status --porcelain` is empty afterwards (`dist/` and `node_modules/` stay untracked):

```
npm run build
npm run typecheck
git ls-files -ci --exclude-standard
node scripts/secret-scan.mjs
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
