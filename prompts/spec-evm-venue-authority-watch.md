# spec-evm-venue-authority-watch: Spec: venue-agnostic EVM authority watcher (proxy slots, code hashes, Safe config, wiring) that pauses a venue on change

Repo: bark-recon · base: `frontier/round3b-2026-12` · model: Opus 5.5 high · risk: CRITICAL spec (authority); two reviewers
Commit subject: `ci(spec-evm-venue-authority-watch): <summary>`


Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Why

Owner picks C1 and A8/N6: a detected venue program or authority change pauses that venue and shows "unavailable: venue program changed" until a reviewed update. Four.meme showed a no-delay 3-of-7 Safe that can upgrade and withdraw curve reserves (`/home/bark/code/bark-queue/reports/2026-12-09/res-fourmeme-authority-probe.md` §1, §4). Clanker, PancakeSwap and Uniswap have admin surfaces too. B8: EVM code later lives in one viem package after the import, so this is a spec only.

## What to do

Write `docs/venues/evm-authority-watch.md`:
1. What is watched per venue contract: EIP-1967 implementation/admin/beacon slots, runtime code hash, `owner()`, Safe threshold/owners/modules/guard, role holders, router/manager wiring; how each is read keylessly (`eth_getStorageAt`, `eth_getCode`, `eth_call`) at a finalized block.
2. Baseline pinning (who approves a new baseline: a reviewed PR, never automatic), staleness bound, and the exact user-facing states (observed / unknown / unavailable; never "safe").
3. The pinned authority disclosure text for Four.meme curve tokens from C1, and the same template for other venues.
4. Interfaces only (TypeScript type sketches), matching the chain-aware read adapters spec `docs/venues/evm-read-adapters.md` on PR #60 (`git show origin/queue/spec-evm-venue-read-adapters-2026-12-09b:docs/venues/evm-read-adapters.md`).
5. Acceptance tests a later implementation must pass, including a simulated upgrade and a Safe threshold change.

## Files you may change (exactly)

- `docs/venues/evm-authority-watch.md`





## Repository constraints (bark-recon; read before editing)

bark-recon's gates regenerate committed documents that open draft PRs #11/#12 also change. Unless this prompt lists one of them in "Files you may change", leave all of these byte-for-byte unchanged:

1. `docs/package-index.md`, `README.md` and the count lines in `docs/architecture.md`, `docs/research/bark-map.md`, `docs/state-of-the-project.md` (`node scripts/index.mjs --check`, `node scripts/counts.mjs --check`). `scripts/index.mjs` counts top-level `test(`, `test.todo(`, `test.skip(`, `test.only(` lines in `packages/*/test/*.test.ts` and lists every exported name. So add new checks **inside an existing, relevant top-level test** (extra assertions or `await t.test("...", ...)` subtests), not as new top-level tests, and add, rename or remove no exported name. A brand-new test file adds tests to the index: only create one where this prompt says so.
2. `docs/review/attack-surface.md` (`node scripts/review-surface.mjs --check`): it pins per-file lines of `process.env` reads, filesystem calls, network hosts, `parse*`/`decode*`/`validate*`-style function declarations and primitive kinds.
3. `docs/frontier-todos.md` and `docs/test-todos.md`: do not shift a line carrying a frontier TODO marker or a `test.todo`.
4. `docs/privacy-data-map.md`: add no new stored collection.
5. Never edit `docs/handoff/`, `docs/env.md`, root `package.json`, `.github/` or `docs/audit/commit-scope.json` unless listed below.
6. A new URL host in any doc must already be in `docs/url-allowlist.json` (the urls gate); otherwise leave the URL out or raise it under "Needs Charlie's decision".

If the correct change genuinely needs one of these to change, do not restructure code to dodge an inventory. Stop, leave the worktree clean, and put it under "Needs Charlie's decision" in your final answer.

Never amend, rebase, squash or force-push; always add new commits.

## DONE when

All of these pass in the worktree (except the known red line below), and `git status --porcelain` is empty afterwards:

```
npm run build
npm run typecheck
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/check-protected.mjs
npm run check
```

Known pre-existing red gate on the trunk: protected-regions `whole:packages/execution/` (expected `36d18efa…`, got `49e2780e…`) until PR #52 merges. If `npm run check` fails only on that line, say so in the PR text and do not fix it here. Any other gate that is green on `origin/frontier/round3b-2026-12` and red on your branch is yours to fix, or an owner question if no change inside your files can clear it.

## Evidence for the commit message / PR text

- The finding IDs closed (and any left open, with why).
- What changed, file by file, and the commands above with their results.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

## Owner update, 9 Dec 2026 about 14:00 (K3, K4): binding on review and fix rounds

- **K4: the Four.meme disclosure text is replaced.** Use exactly: "Venue admin: a 3-of-7 multisig can upgrade this contract and withdraw the BNB and tokens held by the curve, with no delay." Any spec section, template or table that quotes the earlier C1 wording ("withdraw the BNB in the curve") must use the K4 text.
- **K3: OpenFour (Four.meme's newer product) gets the same gates as C1.** Read-only now. Trading only with a pinned authority disclosure on each token, the pause-on-change watcher and the P8 net-receipt preview, after CRITICAL review. The spec must cover OpenFour's contracts in the watch set (marked "addresses to be verified" where unknown; never invented).
- Source: `~/bark-context/DECISIONS.md`, "Owner decisions 9 Dec 2026 (afternoon picks K1–K10)".
