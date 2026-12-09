# rev-fable-fold-14: continuation of `fold-14-r3b-waivers`

This is the extra **Fable 5.2** review that owner decision M10 (9 Dec 2026 night) requires: every PR that changes money, wallet, on-chain or authority code, **or the tests and review tests for them**, gets one Fable review, whatever its routing. bark-recon #14 was reviewed on Opus only. The work is finished on bark-recon #14; the runner skips the implement step and starts with your review.

Review the whole PR diff against the trunk with fresh eyes, in particular every assertion that guards a money, wallet, on-chain or authority behaviour: a wrong test that passes reads as safety (owner F4). Do not reopen questions the owner already decided. The one-off waivers on #14 are owner-approved (A2, A3 of 9 Dec morning); review them only for being exactly what A3 allows.

---

# ORIGINAL ITEM PROMPT (fold-14-review-r3b)

# fold-14-review-r3b: bring PR #14 (Claude review of round3b) up to date so it can merge first

Repo: bark-recon · branch: `review/claude-r3b-2026-12` (PR #14, adopted) · model: Opus 5.5 high · risk: review findings and review tests (not money code)
Commit subject for any commit you add: `fix(fold-14-review-r3b): <summary>`; the merge commit keeps git's default subject.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7–9 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, no keys, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split.

## Why

I8 (8 Dec) and P2 (9 Dec): #14 merges before gate 11b (#50) and before the freeze. #14 holds the ten per-lane findings documents `docs/review/CLAUDE-<lane>.md` (none are on the trunk yet) plus review tests. Since then the rf-* and fix items brought newer versions of most of those review tests into the trunk, so #14 conflicts in about 20 files under `review-tests/`.

## Files you may change (exactly)

- `review-tests/` and `docs/review/` (including generated `docs/review/` files, through their generators only)

## Steps

1. Merge `origin/frontier/round3b-2026-12` into the branch with a real merge commit (no rebase, no force-push; history is kept, I2).
2. Conflicts under `review-tests/`: take the trunk's version. Those files were updated by reviewed, merged fix items and are the current truth. Record each resolved file in the merge commit message.
3. Review tests from #14 that are not on the trunk: run them. A test that asserts a bug the trunk has since fixed must not fail CI: update it to assert the fixed behaviour, citing the finding id and the merged PR, or remove it if the trunk already has an equivalent test (name it). Never weaken a test that still guards an open finding.
4. Keep all ten `docs/review/CLAUDE-<lane>.md` findings documents. Where a finding was fixed by a merged PR, add a one-line "fixed in bark-recon #N" note (G8: a merged PR may be cited as provenance); do not rewrite findings.
5. Run `npm run build`, `npm run typecheck`, `npm test`, `npm run check`. Report any red gate other than the trunk's known `whole:packages/execution/` protected-regions line.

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

---

# ORIGINAL ITEM PROMPT (fold-14-r3b-waivers)

# fold-14-r3b-waivers: continuation of PR #14 for owner pick A3

Repo: bark-recon · branch `review/claude-r3b-2026-12` (PR #14) · model: Opus 5.5 high
Commit subject: `fix(review-fold-14-r3b-waivers): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

The runner skips the implement step on this continuation: a fresh review runs first and checks the requirement below, and fix rounds make the change. Never amend, rebase or force-push.

## Owner decisions already made (do not raise them again)

- **A2 (9 Dec):** T3 re-created the two fold commits as `fix(review-fold-14-review-r3b): …` with identical trees (old head archived as `refs/tags/archive/pr14-before-a2-33aab05a`). Gate 11 must now pass on every commit of #14.
- **A3 (9 Dec), one-off waiver like N2/A6:** add exactly two entries to `config/secret-scan-allowlist.json` and exactly four to `docs/url-allowlist.json`, each with a reason naming "owner 9 Dec A3 (bark-recon #14)":
  - secret scan: the public Ed25519 small-order point in `review-tests/wallet-authority/CLAUDE-wallet-authority-006.review.test.mjs:18` (tree and history), and the 12-word test title in history commit `025a3ba1` (`review-tests/decoders/CLAUDE-decoders-003.review.test.mjs:20`). Use the digests the fold recorded in its last commit message (`git log -1 --format=%B origin/review/claude-r3b-2026-12`).
  - urls: `evil.example`, ``api.jup.ag` `` (with the trailing backtick), ``api.mainnet-beta.solana.com` `` (with the trailing backtick) and `127.0.0.1:`, exactly as `scripts/urls-check.mjs` reports them today. A later item (`ci-urls-host-parse`) fixes the parser and removes the three quirk entries.
- Do not reword any finding text (G8). Do not touch `review-tests/` or `docs/review/`.

Source: `/home/bark/code/bark-queue/reviews/fold-14-review-r3b.round0.r2.md` ("Needs Charlie's decision" items 2 and 3).

## DONE when

On the branch head: `npm run build`, then `node scripts/secret-scan.mjs --check` (or the secret-scan gate in `npm run check`), the urls gate, the selftest gate and gate 11 (commit scope) pass; `npm run check` shows only the known trunk line. Known pre-existing red gate on the trunk: protected-regions `whole:packages/execution/` (expected `36d18efa…`, got `49e2780e…`) until PR #52 merges. If `npm run check` fails only on that line, say so in the PR text and do not fix it here. Any other gate that is green on `origin/frontier/round3b-2026-12` and red on your branch is yours to fix, or an owner question if no change inside your files can clear it.

## Evidence for the commit message / PR text

- The finding IDs closed (and any left open, with why).
- What changed, file by file, and the commands above with their results.
- "Same-model review only; not an audit; nothing here is cleared for real funds."
