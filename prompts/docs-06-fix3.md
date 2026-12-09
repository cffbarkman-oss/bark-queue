# docs-06-fix3: continuation of PR #66 (`docs-06-base-ref-recipes`)

Repo: bark-recon · branch `queue/docs-06-base-ref-recipes-2026-12-09` (PR #66) · model: Opus 5.5 high
Commit subject: `ci(docs-06-fix3): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials. Never amend, rebase or force-push. Only fix what the findings below name; do not widen the areas. If a finding cannot be fixed inside the declared areas, put it in a `## Needs Charlie's decision` section instead of editing outside them.

The runner skips the implement step on this continuation: a fresh review runs first, and fix rounds make the change.

## Why this item exists

PR #66 ran on Haiku and still has 1 blocking finding after 2 fix rounds. Nobody owned the remaining findings; this item does (owner 9 Dec 21:04, give every needs-attention PR an owner).

## Do (source: `/home/bark/code/bark-queue/reviews/docs-06-base-ref-recipes.round2.md and reviews/docs-06-base-ref-recipes.round2.r2.md`)

1. BLOCKING: `docs/runbooks/base-ref.md` (lines ~109-112, 120-123, 142-148) is out of date with the trunk's gate 11: the trunk's gate 11c pins `AREAS_TRUNK_BOUNDARY = 4965d034` (`scripts/check-commit-scope.mjs`), and commits reachable from it skip the areas check. Update the gate-11 rules to match the trunk as it is now (read the script, do not guess).
2. Low: "Two queue items never run on the same files at once" is false (fold items skip the running-overlap wait via `overlap_ignore_running`; only `docs/audit/protected-changes.md` is never shared): say what is true.
3. Low: Prepare tells readers to `git fetch`, but `docs/runbooks/secret-scan.md` and research-13 §4 say not to fetch in a read-only worktree (the runner refreshes the base); restore the `git rev-parse --verify 'refs/remotes/origin/main^{commit}'` step.
4. Low: `The review, fix and ci forms are checked for paths only` / `The first three also check the commit's changed paths` read as unconditional: they are checked against the item's areas only when `BARK_COMMIT_SCOPE_AREAS_FILE` is set; say so.
5. Low: no commit names the source findings this closes (research-13 F4, F5, F6 and P2; research-07 finding 2) and one commit body contradicts itself about `npm run check`: put the corrected statement in the new commit message.

## DONE when

Every finding above is fixed or listed under `## Needs Charlie's decision`; the repo's checks that ran before still pass on the branch head (the only allowed red line is the trunk's known protected-regions line). Evidence in the commit message: finding IDs closed, files changed, commands run with results. "Same-model review only; not an audit; nothing here is cleared for real funds."

---

# ORIGINAL ITEM PROMPT (docs-06-base-ref-recipes)

# docs-06-base-ref-recipes: Docs: origin/main is not the trunk's ancestor before the import; local gate recipes with BARK_COMMIT_SCOPE_BASE

Repo: bark-recon · base: `frontier/round3b-2026-12` · model: Haiku 5.5 high · risk: normal
Commit subject: `ci(docs-06-base-ref-recipes): <summary>`


Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Why

`/home/bark/code/bark-queue/reports/2026-12-09/research-13-base-ref-trunk-alignment.md` F4-F6 and P2: several local recipes assume `origin/main`, which is not an ancestor of the trunk until the import, so local runs of history gates give false reds. `/home/bark/code/bark-queue/reports/2026-12-08/research-07-ci-gate-inventory.md` finding 2: the docs never say which commit forms gate 11 classifies (`review(...)`, `fix(review-<id>)`, `ci(<id>)`, merge commits).

## What to do

1. New `docs/runbooks/base-ref.md`: the trunk is `frontier/round3b-2026-12`; exact local commands with `BARK_COMMIT_SCOPE_BASE=origin/frontier/round3b-2026-12`, `BARK_BASE_REF`, and the openapi trunk check; the changelog recipe from research-13 §4; the commit subjects gate 11 accepts and how the queue's areas file is used.
2. One short pointer paragraph in `docs/frontier-boundary.md`.
Docs only. Do not touch `docs/ci.md` (PR #53) or the secret-scan runbook (PR #44).

## Files you may change (exactly)

- `docs/frontier-boundary.md`
- `docs/runbooks/base-ref.md`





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

