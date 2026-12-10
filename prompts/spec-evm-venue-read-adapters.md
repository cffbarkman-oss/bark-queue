# spec-evm-venue-read-adapters: spec for chain-aware read adapters on Base and BNB

Repo: bark-recon · base: `frontier/round3b-2026-12` · model: Opus 5.5 high · risk: spec (docs only)
Commit subject: `docs(spec-evm-venue-read-adapters): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7–9 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, no keys, no mainnet sends, no real funds, never print or copy credentials. Do not change any fee amount, rate or split.

## Why

Owner picks B5–B8 (8 Dec evening) and P6–P9 (9 Dec): Base and BNB trade and read through existing venues with fees disclosed; code comes after the import, in a separate package with one pinned library (viem). This item writes the spec only, so that code can start right after the import. Inputs: `/home/bark/code/bark-queue/reports/2026-12-09/res-bnb-venue-dossiers.md`, `/home/bark/code/bark-queue/reports/2026-12-09/res-base-venue-dossiers.md`, `/home/bark/code/bark-queue/reports/2026-12-08/res-base-bnb-survey.md`.

## Files you may change (exactly)

- `docs/venues/evm-read-adapters.md` (new)

## Steps

1. Specify chain-discriminated read adapters for the primary venues (Clanker v5, Four.meme, Uniswap v4, PancakeSwap v2 and Infinity, Aerodrome): which calls (StateView, getTokenInfo, getReserves, extsload, events), units, finality, and observation timestamps.
2. Fee disclosure schema: venue, LP and network fees disclosed, never zeroed; an unreported fee is "unknown", never 0 (F5).
3. Net-receipt preview semantics (D2) and per-venue Permit2 pinning (D12); Four.meme stays read-only until P8's probe and CRITICAL review.
4. Interfaces only, as TypeScript type sketches inside the Markdown. No code files.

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
