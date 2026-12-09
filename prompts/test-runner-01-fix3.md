# test-runner-01-fix3: continuation of PR #65 (`test-runner-01-evidence-faults`)

Repo: bark-recon · branch `queue/test-runner-01-evidence-faults-2026-12-09` (PR #65) · model: Opus 5.5 high
Commit subject: `fix(review-test-runner-01-fix3): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials. Never amend, rebase or force-push. Only fix what the findings below name; do not widen the areas. If a finding cannot be fixed inside the declared areas, put it in a `## Needs Charlie's decision` section instead of editing outside them.

The runner skips the implement step on this continuation: a fresh review runs first, and fix rounds make the change.

## Why this item exists

PR #65 ran on Haiku and ended with 2 high findings after 2 fix rounds; this continuation runs on Opus 5.5. Nobody owned the remaining findings; this item does (owner 9 Dec 21:04, give every needs-attention PR an owner).

## Do (source: `/home/bark/code/bark-queue/reviews/test-runner-01-evidence-faults.round2.md`)

1. F8 is not covered: add a subtest in `packages/runner/test/runner.test.ts` (inside the top-level "the store appends..." test) that pins the one-shot `unknownFetchGap` (`scheduler.ts:239-242`): two evidence-less fetch failures write exactly one `{source, slot: null, reason: "fetch-unavailable"}` line, and a later successful fetch writes none (or the documented behaviour).
2. `loopFailed: true` is not pinned (mutation M5, `scheduler.ts:326`, dropping `loopFailed = true` passes everything): add a subtest whose failing loop must report `loopFailed: true`, and verify the mutant is now caught.
3. Tests only: change no source files; keep to the two declared test files.

## DONE when

Every finding above is fixed or listed under `## Needs Charlie's decision`; the repo's checks that ran before still pass on the branch head (the only allowed red line is the trunk's known protected-regions line). Evidence in the commit message: finding IDs closed, files changed, commands run with results. "Same-model review only; not an audit; nothing here is cleared for real funds."

---

# ORIGINAL ITEM PROMPT (test-runner-01-evidence-faults)

# test-runner-01-evidence-faults: Runner tests: evidence sanitisation, one-shot fetch gaps, failed loops and stop-with-failed-write

Repo: bark-recon · base: `frontier/round3b-2026-12` · model: Haiku 5.5 high · risk: normal
Commit subject: `fix(review-test-runner-01-evidence-faults): <summary>`


Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Why

`/home/bark/code/bark-queue/reports/2026-12-08/research-02-test-gap-execution-orders.md` F7-F10, F13 (proposal test-03): `fetchEvidence` sanitisation (including the `fetch-unresolved` downgrade), the one-shot unknown fetch gap and reset, `loopFailed: true`, stop with a failed evidence write, invalid last-trade price suppression, empty-mint graduation edge. `packages/runner/src/market.ts` is protected (F17): do not touch any source.

## What to do

Add the checks as subtests inside existing top-level tests of the two files listed (no new top-level tests, no new files). If a file listed does not exist, use only the one that does. Where today's code fails a guarantee, write a labelled characterization (`// characterization, not qualification: <finding>`) and list it in the PR text.

## Files you may change (exactly)

- `packages/runner/test/market.test.ts`
- `packages/runner/test/runner.test.ts`



## Test-only rules

- Change test files only (unless this prompt names a source file). No fee-rate, fee-sheet, amount, rate or split change, no weakening or deleting of an existing assertion.
- `node:test` + `node:assert/strict`; synthetic fixtures carry the repo's `synthetic` marking; temp files only under `os.tmpdir()`; no network unless this prompt allows public devnet reads.
- Every new assertion must be able to fail: for each new check, name in the PR text the source mutation that makes it fail.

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

