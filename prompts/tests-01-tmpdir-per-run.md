# tests-01-tmpdir-per-run: test runs clean up their temporary folders

Repo: bark-recon · base: `frontier/round3b-2026-12` · model: Opus 5.5 high · risk: test tooling (not money)
Commit subject: `test(tests-01-tmpdir-per-run): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7–9 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, no keys, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split.

## Why

T3's server audit (9 Dec 2026) found about 220,000 leftover folders in the netcup server's RAM-backed `/tmp`, about 40,000 a day: `bark-market-*`, `bark-orders-*`, `bark-sched-*`, `bark-labels-*`, `bark-store-*`, `bark-runner-*` and others. 218 test files call `mkdtemp` and most never remove the folder. They used 5.8 GB of RAM. The server now cleans them daily, but the tests should not leave them.

## Files you may change (exactly)

- `package.json` (the `scripts` entries that run tests or gates only)
- `scripts/with-tmpdir.mjs` (new), `scripts/with-tmpdir.synthetic.test.mjs` (new)
- `docs/verification.md`, `docs/verification.json`, `docs/commands.md` only through their generators, if a gate requires it

## Steps

1. Add `scripts/with-tmpdir.mjs`: create one fresh folder under the system temp dir, run the given command with `TMPDIR`, `TMP` and `TEMP` pointing to it, pass through stdin, stdout, stderr, signals and the exit code exactly, then remove the folder (also on failure and on SIGINT/SIGTERM).
2. Wrap the scripts that run tests and gates (`test`, `test:system`, `check`, and any other `node --test` script) with it. Behaviour and exit codes must not change; `os.tmpdir()` in tests then lands in the per-run folder.
3. Synthetic test: the folder exists during the run, is gone afterwards on success, failure and signal; the exit code is passed through.
4. Run `npm run build`, `npm run typecheck`, `npm test`, `npm run check`, and confirm that the count of top-level entries in `/tmp` is the same before and after `npm test`.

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
