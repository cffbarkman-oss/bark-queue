# dep-02-toolchain-hash-inventory

Repo: bark-recon · base: `frontier/round3b-2026-12` · model: standard (Qwen4 Max) · review: Gemini Argon
Commit subject: `fix(review-dep-02-toolchain-hash-inventory): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

`/home/bark/code/bark-queue/reports/2026-12-08/research-04-dependency-security-audit.md` F3: the operator-installed Solana CLI and Agave validator binaries used by the localnet/devnet lanes have no recorded digests, unlike the platform-tools pin.

## Steps

1. Locate the installed binaries on this server (`command -v solana solana-test-validator cargo-build-sbf`, `solana --version`); compute `sha256sum` of each binary. Do not download or install anything.
2. Add a "Toolchain binaries" section to `docs/frontier/DEPENDENCIES.md` mirroring the platform-tools pin pattern (version, path pattern, sha256, observed date, host "netcup"), and a short pointer in `docs/supply-chain.md`.
3. If a binary is not installed, write "not installed on netcup (observed <date>)", never a guessed hash.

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
