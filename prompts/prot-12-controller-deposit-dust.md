# prot-12-controller-deposit-dust: Liquidity controller: dust sent to the fee reserve between seal and deposit must not break or skew the deposit (rev12-w-004)

Repo: bark-recon · base: `frontier/round3b-2026-12` · model: Opus 5.5 high · risk: CRITICAL (on-chain program); two reviewers
Commit subject: `fix(review-prot-12-controller-deposit-dust): <summary>`
Depends on: prog-01-seal-deposit-cancel (merged first).

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Why

`/home/bark/code/bark-queue/reports/2026-12-08/rev-12b-astra-onchain-review.md` rev12-w-004 and `/home/bark/code/bark-queue/reports/2026-12-08/rev-12d-programs-web-review.md` w-003 test: anyone can send dust to the controller's reserve accounts after seal, which today makes the deposit's empty-vault check fail (griefing) or skews accounting. O3: the deposit's empty-vault check stays; prog-01 adds the creator-signed cancel first.

## What to do

1. A localnet test that dusts the fee reserve between seal and deposit, failing first.
2. The smallest program change that keeps O3's intent (no deposit into a vault that holds user funds) while dust cannot block or skew it; document the rule in the liquidity-controller doc.
3. Re-pin the ELF digests; record protected rows. Localnet only.

## Files you may change (exactly)

- `programs/bark-liquidity-controller/`
- `programs/bark-settlement/elf.localnet.sha256`
- `packages/frontier-liquidity/test/controller.localnet.mjs`
- `packages/frontier-liquidity/src/controller.synthetic.ts`
- `docs/frontier/liquidity-controller-and-lp-locks.md`
- `docs/audit/protected-changes.md`

## Protected-path rules (this item changes protected code)

- For each changed protected region or whole-path seal, add exactly one row to `docs/audit/protected-changes.md`: `| <region id> | <new sha256> | self | <reason naming the finding IDs> | frontier review: pending |`. Compute the digest the way `scripts/check-protected.mjs` does (`scripts/register-self-row.mjs` helps). The edit and its row arrive in the **same commit**.
- Never edit an existing row or `docs/audit/protected-regions.json`. `node scripts/check-protected.mjs` must show no line the trunk does not show (owner P12).
- The queue never runs two items on `docs/audit/protected-changes.md` at once (O1). Charlie's merge is the sign-off. Same-model review is not an audit.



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
