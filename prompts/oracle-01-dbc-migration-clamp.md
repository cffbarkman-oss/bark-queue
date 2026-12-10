# oracle-01-dbc-migration-clamp: Test oracle: clamp the synthetic DBC sqrt price at the migration boundary (R4-ORACLE-001)

Repo: bark-recon · base: `frontier/round3b-2026-12` · model: Opus 5.5 high · risk: CRITICAL (frontier-curve, protected); two reviewers
Commit subject: `fix(review-oracle-01-dbc-migration-clamp): <summary>`
Depends on: fold-11b-sol-trunk-merge (merged first).

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Why

`/home/bark/code/bark-queue/reports/2026-12-08/rev-11-sol-round4-review.md` rev11-006 / R4-ORACLE-001: the synthetic DBC model overshoots the migration boundary, producing a 40-row disagreement cohort that is an oracle bug, not an engine bug. Owner N8: test-only oracles are allowed; they are not qualification artefacts. P1b: the oracle follows the merged fail-closed refusal (money-curve-001).

## What to do

1. Clamp the synthetic sqrt price at the migration boundary as the venue does; show the cohort count drops to 0 and no other diff row changes.
2. Regenerate the two oracle JSON files with `scripts/oracle-diff-round4.mjs`; record the protected row for `packages/frontier-curve/`.
3. No engine (production) change.

## Files you may change (exactly)

- `packages/frontier-curve/src/model.synthetic.ts`
- `packages/frontier-curve/test/`
- `docs/oracles/f2-diffs.synthetic.json`
- `docs/oracles/round4-diff-index.synthetic.json`
- `scripts/oracle-diff-round4.mjs`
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
