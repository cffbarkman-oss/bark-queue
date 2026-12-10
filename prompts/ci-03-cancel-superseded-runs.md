# ci-03-cancel-superseded-runs: cancel a PR's older CI runs when a newer commit arrives

Repo: bark-recon · base: `frontier/round3b-2026-12` · model: Opus 5.5 high · risk: CI gate (not money)
Commit subject: `ci(ci-03-cancel-superseded-runs): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7–9 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

On 9 Dec 02:20 T3 measured the netcup CI queue: since 8 Dec 18:00 the median bark-recon job waited 65 minutes to start (max 330) but ran for 3.5 minutes. 14 of 18 queued runs were for commits already replaced by newer commits on the same PR (12 were PR #10, whose head is the trunk, re-run on every trunk merge). T3 cancelled them by hand. Each run is 8 jobs (4 jobs × node 22/24) on 2 runners, so superseded runs starve the queue's real PRs.

## Files you may change (exactly)

- `.github/workflows/ci.yml`
- `scripts/ci-workflow-schema.mjs`, `scripts/ci-workflow-schema.synthetic.test.mjs`
- `docs/ci.md`, and `docs/verification.md` / `docs/verification.json` only through their generator if the gate text changes

## Steps

1. Add a workflow-level `concurrency` block: group `ci-${{ github.event.pull_request.number || github.ref }}`, `cancel-in-progress: ${{ github.event_name == 'pull_request' }}`. A push to `main` is never cancelled; only an older run of the same PR is.
2. Change nothing else in the workflow: same jobs, matrix, runner labels, checkout steps, permissions and required check names.
3. Make the CI-schema gate require exactly this block (any other group or an unconditional `cancel-in-progress: true` fails), and extend the synthetic test: the exact block passes; missing block, unconditional cancel, and a different group fail.
4. Record the measurement and the rule in `docs/ci.md` (two or three sentences).
5. Run `npm run build`, `npm run typecheck`, `node --test scripts/ci-workflow-schema.synthetic.test.mjs` and `npm run check`; report any red gate that is not the trunk's known protected-regions line.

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
