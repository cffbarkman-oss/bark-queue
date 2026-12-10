# ci-04-check-all-keep-going: CI runs every gate even after a red one

Repo: bark-recon · base: `frontier/round3b-2026-12` · model: Opus 5.5 high (second reviewer: Fable, on Opus while the Fable limit lasts) · risk: CI gate runner, two reviewers (G10)
Commit subject: `ci(ci-04-check-all-keep-going): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec, 8 Dec and 9 Dec sections first; G2-G10, P12). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split.

## Why

`scripts/check-all.mjs` returns at the first failing gate. While the trunk is red on gate 39 (`protected-regions`, the `whole:packages/execution/` line, until #52 merges; P12), gates 40-80 never run in CI on any PR, so a PR can break `audit-regressions`, `privacy data map`, `review attack surface`, `OpenAPI contract`, `api-client-drift` or `commands doc` without CI showing it. Source: `/home/bark/code/bark-queue/reports/2026-12-09/rev-bq-03-runner-pr1-rereview.md` bq3-001 (score 56). The queue runner currently works around it by re-running the later gates locally.

## Files you may change (exactly)

- `scripts/check-all.mjs`, `scripts/ci-gate-summary.synthetic.test.mjs`
- `docs/ci.md` (one short paragraph on the new behaviour), `docs/verification.md`, `docs/verification.json` (only with their generator if the gate text changes; never by hand)

## Steps

1. Full runs (no `--from`) and `--from` runs keep going after a failing gate: every gate runs, each gets `pass` or `fail` in `dist/gate-summary.json` (never `not-run` in a finished run), the final status is `failed` if any gate failed, and the exit code is 1. Print one final line to stderr: `failed: <name>, <name>, ...` (all failed gates, in order, comma-separated; the queue runner parses this line).
2. Keep the existing output per gate (`ok   <name>` / `FAIL <name>` plus the last 25 lines) and keep the atomic summary writes. Do not change the gate list or its order.
3. Synthetic tests: a manifest with two failing gates runs every gate, lists both in the `failed:` line, exits 1 and records `pass`/`fail` for each; an all-pass manifest still prints `all N gates ok`; `--from` with an unknown gate still exits 2.
4. Do not touch `.github/workflows/ci.yml` or root `package.json`.

## Repository constraints (bark-recon; read before editing)

bark-recon's gates regenerate committed documents that open draft PRs #11/#12 also change. Unless this prompt lists one of them in "Files you may change", leave all of these byte-for-byte unchanged:

1. `docs/package-index.md`, `README.md` and the count lines in `docs/architecture.md`, `docs/research/bark-map.md`, `docs/state-of-the-project.md` (`node scripts/index.mjs --check`, `node scripts/counts.mjs --check`).
2. `docs/review/attack-surface.md` (`node scripts/review-surface.mjs --check`): it pins per-file lines of `process.env` reads, filesystem calls, network hosts and parse/decode/validate-style declarations. If your change to `check-all.mjs` moves such a pinned line, stop and ask (below).
3. `docs/frontier-todos.md` and `docs/test-todos.md`: do not shift a line carrying a frontier TODO marker or a `test.todo`.
4. `docs/privacy-data-map.md`: add no new stored collection.
5. Never edit `docs/handoff/`, `docs/env.md`, root `package.json`, `.github/` or `docs/audit/commit-scope.json`.

If the correct change genuinely needs one of these to change, do not restructure code to dodge an inventory. Stop, leave the worktree clean, and put it under "Needs Charlie's decision" in your final answer.

## DONE when

All of these pass in the worktree (except the known red gate `protected-regions`, which now must no longer hide the later gates), and `git status --porcelain` is empty afterwards (`dist/` and `node_modules/` stay untracked):

```
npm run build
npm run typecheck
node --test scripts/ci-gate-summary.synthetic.test.mjs
node scripts/review-surface.mjs --check
node scripts/index.mjs --check
npm run check        # must now report every failing gate, not only protected-regions
```

## Evidence for the commit message / PR text

- bq3-001 closed (or what stays open, with why).
- What changed, file by file, the commands above with their results, and the full `failed:` line `npm run check` prints on this branch.
- "Same-model review only; not an audit; nothing here is cleared for real funds."
