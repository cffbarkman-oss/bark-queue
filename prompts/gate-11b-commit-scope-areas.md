# gate-11b-commit-scope-areas: commit scope from the item's declared areas, and the nine accepted round-4 commits

Repo: bark-recon · base: `frontier/round3b-2026-12` · model: Fable 5.2 high · risk: **CRITICAL** (gate 11)
Commit subject: `ci(gate-11b-commit-scope-areas): <summary>` (two commits: one for part A, one for part B)

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec section, both 8 Dec sections and the "8 Dec 2026 evening" section first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Owner picks of 8 Dec 23:10 that changed this item (they override the text below where they differ)

The first run of this item (`gate-11-commit-scope-by-areas`) stopped without a commit; its findings are in `/home/bark/code/bark-queue/logs/gate-11-commit-scope-by-areas/implement.json` (read the `result` field first: it lists the exact lines each generated document needs).

- **A6 (one-off exception to Q2, like N2):** you MAY change `docs/env.md`, `docs/review/attack-surface.md` and `docs/privacy-data-map.md`, but only the lines this item's new input forces, and the two generated ones only by running their generators (`node scripts/review-surface.mjs --write`, `node scripts/privacy-data-map.mjs --write` or the flag `--help` shows). Open PRs #11/#12 change the same documents; keep your diff to those lines so the folds can regenerate cleanly.
- **A7:** the areas come from a file the queue runner writes on this server: `/home/bark/code/bark-queue/state/commit-scope-areas.tsv` (two tab-separated columns, `id` and `areas`; it exists now). `BARK_COMMIT_SCOPE_AREAS_FILE` overrides the path. In CI (the netcup self-hosted runner) a missing or unreadable file **fails** the gate; it never falls back to "not checked". Outside CI, with no file, keep today's behaviour plus the one notice line. Detect CI with an environment read the script already has if there is one; otherwise one more `docs/env.md` row is covered by A6. Do not touch `.github/`.
- **A3 (part B of this PR, its own commit):** nine round-4 Astra commits on `origin/frontier/round4-astra-2026-12` (lanes A65, A66 and A68) edit money-path files outside their lane's folders, and the gate reports "prospective scope exception lacks independent runner authorization" for them. Find the nine with `git fetch -q origin frontier/round4-astra-2026-12`, a detached checkout of that head in a throwaway clone, and `node scripts/check-commit-scope.mjs` there (base = the trunk). Record exactly those nine, by full hash, as accepted, in the form the script already uses for accepted commits (`ACCEPTED_SCOPE_COMMITS`, near `scripts/check-commit-scope.mjs:26`), each with lane, subject and the reason "owner pick A3, 8 Dec 2026 23:10: reviewed by rev-12a/b/c and fold-12; accepted by hash". No pattern, no range, no tenth commit. Add a test that a tenth out-of-scope commit still fails.
- The three design points from the first run are confirmed: a subject with no item id fails when the areas file is given; every `fix(review-…)` and `ci(…)` commit in `base..HEAD` must name a listed item (the caller passes the PR base); the remaining gap (a commit can name another item) is written into `docs/audit/commit-scope-areas.md` as open.
- This item is CRITICAL: two fresh reviews (the runner adds the second) and Charlie's merge as sign-off. A green gate is never an approval.

## Why

Source: BLOOM `docs/bark/recon-import/GATE-INVENTORY.md` (read with `git -C /home/bark/code/BLOOM show origin/main:docs/bark/recon-import/GATE-INVENTORY.md`) (sections 6, 7, 8.2 and 9) and owner picks G1-G10, I3, I7 (DECISIONS.md, 8 Dec). The import plan is BLOOM `docs/bark/recon-import/IMPORT-PLAN.md`. G10: one gate family per PR, made in bark-recon before the import; gates 11 and 39 are CRITICAL (two fresh reviews and Charlie's sign-off). A green gate is never an approval.

Today gate 11 classifies commits by retired lane grammar (`wave4-NN`, `astra-ANN`, `r3-runner`) and does **not check** `review(`, `fix(review-`, `ci(` subjects or merge commits at all (BLOOM `docs/bark/recon-import/GATE-INVENTORY.md` (read with `git -C /home/bark/code/BLOOM show origin/main:docs/bark/recon-import/GATE-INVENTORY.md`) §7). Owner I7: check each PR against its queue item's declared areas. The areas must come from a source the PR cannot edit (today's rule: an authorisation file outside the worktree).

## Required behaviour

1. New input: `BARK_COMMIT_SCOPE_AREAS_FILE` (must resolve **outside** the worktree, same rule as `BARK_COMMIT_SCOPE_AUTHORIZATION_FILE`): a TSV/JSON listing `item id → areas` (the queue's `queue.tsv` format: columns `id` and `areas`, comma-separated paths, trailing `/` = directory).
2. For `fix(review-<id>): ` and `ci(<id>): ` commits, read `<id>` from the subject; when the areas file is given, every path the commit changes must be inside that item's areas, else fail with the path and item. Unknown id → fail.
3. When the areas file is **not** given, keep today's behaviour exactly and print one notice line that areas were not checked. Removing the blanket exemption when CI has no areas file is an owner step: list it under "Needs Charlie's decision" (how CI on the netcup runner should receive the file).
4. Do not duplicate gate 39 ("protected edit arrives with its row" stays there). Keep the lane grammar for historical commits; freeze `docs/audit/commit-scope.json` (no edit).
5. Write `docs/audit/commit-scope-areas.md`: what is checked, the input, and the remaining gap, in plain English.
6. Synthetic tests: inside areas passes; one path outside fails; id missing from file fails; areas file inside the worktree is refused; no file → old behaviour plus notice; merge commits unchanged.

## Repository constraints (bark-recon; read before editing)

bark-recon's gates regenerate committed documents that open draft PRs #11/#12 also change. Unless this prompt lists one of them in "Files you may change", leave all of these byte-for-byte unchanged:

1. `docs/package-index.md`, `README.md` and the count lines in `docs/architecture.md`, `docs/research/bark-map.md`, `docs/state-of-the-project.md` (`node scripts/index.mjs --check`, `node scripts/counts.mjs --check`). `scripts/index.mjs` counts top-level `test(`, `test.todo(`, `test.skip(`, `test.only(` lines in `packages/*/test/*.test.ts` and lists every exported name. So add new checks **inside an existing, relevant top-level test** (extra assertions or `await t.test("...", ...)` subtests), not as new top-level tests, and add, rename or remove no exported name. A brand-new test file adds tests to the index: only create one where this prompt says so.
2. `docs/review/attack-surface.md` (`node scripts/review-surface.mjs --check`): it pins per-file lines of `process.env` reads, filesystem calls, network hosts, `parse*`/`decode*`/`validate*`-style function declarations and primitive kinds.
3. `docs/frontier-todos.md` and `docs/test-todos.md` (`node scripts/frontier-todos.mjs --check`, `node scripts/test-todos.mjs --check`): do not shift a line carrying a frontier TODO marker or a `test.todo`.
4. `docs/privacy-data-map.md` (`node scripts/privacy-data-map.mjs`): add no new stored collection.
5. Never edit `docs/handoff/`, root `package.json`, `.github/` or `docs/audit/commit-scope.json`. `docs/env.md` only as A6 allows.

If the correct change genuinely needs one of these to change, do not restructure code to dodge an inventory. Stop, leave the worktree clean, and put it under "Needs Charlie's decision" in your final answer (the item then waits until #11/#12 are folded).

## DONE when

All of these pass in the worktree (except the known red gates named below), and `git status --porcelain` is empty afterwards (`dist/` and `node_modules/` stay untracked):

```
npm run build
npm run typecheck
node --test scripts/check-commit-scope.synthetic.test.mjs
node scripts/privacy-data-map.mjs
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/check-protected.mjs
npm run check
```

Known red gate on the trunk: `protected-regions` reports one line (`whole:packages/execution/`, digest unrecorded) once #46 is merged, and 22 lines before. The execution-003 fix (`exec-01`) clears it. Compare with the trunk and list only differences; do not fix trunk reds here.

## Evidence for the commit message / PR text

- The finding IDs closed (and any left open, with why).
- What changed, file by file, and the commands above with their results.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

End your final message with the line `DONE gate-11b-commit-scope-areas`.
