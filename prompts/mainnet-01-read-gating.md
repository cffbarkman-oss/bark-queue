# mainnet-01-read-gating: no mainnet reads by default in the library, the CLI or the research scripts

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: opus · risk: mainnet boundary (read-only)
Commit subject: `fix(review-mainnet-01-read-gating): <summary>`
Depends on: `rf-venue-quotes`, `rf-programs-wallet` (it also edits `docs/env.md`), `cli-01-display-units-sanitize`

**Released 8 Dec 2026.**
- Owner confirmation given: Q8 (a), 7 Dec 23:15 — the CLI defaults to devnet and mainnet reads need the explicit `BARK_MAINNET_READ` opt-in; this covers the CLI and the `scripts/sample-*` / `scripts/score-*` research scripts (6 Dec #4: public read-only data only).
- Protected-path approval: Charlie's 8 Dec 2026 picks N4, N8 and G1 (released one at a time in the listed order; T3 releases the next item when the previous one merges; Charlie's merge of this PR is the sign-off). The queue enforces the order through `depends`.
- Open PRs #11/#12 still change `docs/env.md`, `docs/review/attack-surface.md` and `README.md`; the queue holds this item until they are folded.

It changes the protected `PumpLaunchWatcher` constructor region, so it needs a protected-change row (see below).

## Goal and why

Mainnet reads are the silent default in three places:

- **Library.** `PumpLaunchWatcher` (`packages/pumpfun/src/watch.ts`) defaults to a mainnet endpoint.
- **CLI.** `cli/src/main.ts` (about line 254) picks a mainnet endpoint unless told otherwise. `cli/src/commands/watch.ts` does not pass the chosen WebSocket endpoint to the watcher.
- **Research scripts.** Eight scripts call mainnet without the shared guard: `sample-pump-launches`, `sample-launchlab`, `sample-launchpads`, `score-signals`, `score-holders`, `score-combined`, `score-authorities` and `score-owner-count`.

Owner rules this item enforces:
- **Devnet first.** Devnet/localnet is the default.
- **6 Dec #4.** Mainnet is allowed only for public read-only data, and every observation keeps slot, finality and observation date.

## Findings covered

| Finding | Severity | Report |
| --- | --- | --- |
| CLAUDE-decoders-013 | medium | `docs/review/CLAUDE-decoders.md` |
| CLAUDE-web-embed-cli-003 | medium; high if the flag rule covers the CLI | `docs/review/CLAUDE-web-embed-cli.md` |
| CLAUDE-gates-docs-004 | medium | `docs/review/CLAUDE-gates-docs.md` |

Read each report with `git show origin/review/claude-r3b-2026-12:<path>`.

## Files you may change (exactly)

- `packages/pumpfun/src/watch.ts`
- `packages/pumpfun/test/watch.test.ts`
- `packages/cli/src/main.ts` (the endpoint-default code only, not `runQuote` or the quote-dispatch region)
- `packages/cli/src/commands/watch.ts`
- `scripts/sample-pump-launches.mjs`, `scripts/sample-launchlab.mjs`, `scripts/sample-launchpads.mjs`
- `scripts/score-signals.mjs`, `scripts/score-holders.mjs`, `scripts/score-combined.mjs`, `scripts/score-authorities.mjs`, `scripts/score-owner-count.mjs`
- `docs/env.md`, `README.md`, `docs/review/attack-surface.md` (regenerated, not hand-edited)
- `docs/audit/protected-changes.md` (one new row)

## Steps

1. **Find the existing guard.** Look for the repository's mainnet opt-in, for example `BARK_MAINNET_READ` or a shared helper. Use `git grep -n "BARK_MAINNET_READ\|mainnet" -- packages scripts docs/env.md`. Use that guard; do not create a second mechanism.
2. **Library.** `PumpLaunchWatcher` requires an explicit endpoint; remove the default. Update its callers inside your files.
3. **CLI.** Default to devnet. A mainnet host needs the opt-in, and the CLI passes the chosen WebSocket endpoint to the watcher.
4. **Scripts.** Put the shared guard in front of every mainnet endpoint in the eight scripts. Each sample must record slot, commitment and observation time.
5. **Regenerate documents.** Update `docs/env.md` and the `README.md` mainnet line to match 6 Dec #4. Regenerate `docs/review/attack-surface.md` with its generator's write mode; read `scripts/review-surface.mjs` for the flag.
6. **Protected-change row.** Add the protected-change row (rules below).
7. **Regression checks.** Inside existing top-level tests, check that:
   - the watcher without an endpoint is refused;
   - the CLI without the opt-in never selects a mainnet host;
   - one script, run with no opt-in, exits before any fetch.

## Protected-path rules (this item changes a protected region)

- **One row per changed region.** For each protected region or whole-path seal whose digest changes, add exactly one row to `docs/audit/protected-changes.md` in the existing table format:
  `| <region id> | <new sha256> | self | <reason naming the finding IDs> | frontier review: pending |`
  Compute the digest the way `scripts/check-protected.mjs` does: read the script, and note that its failure output names the region.
- **No rewrites.** Never edit an existing row, or a baseline in `docs/audit/protected-regions.json`.
- **Gate check.** `node scripts/check-protected.mjs` must pass.

## Repository constraints (bark-recon)

Except for the files explicitly listed above:
- no change to `docs/package-index.md`, `docs/frontier-todos.md` or `docs/privacy-data-map.md`;
- no new top-level tests;
- no new exported names;
- no changes to `docs/handoff/`, root `package.json` or `.github/`.

If a generated file outside this list would change, stop and report.

## DONE when

These pass, and `git status --porcelain` is empty afterwards:

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/pumpfun/dist/test/*.test.js packages/cli/dist/test/*.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- Finding IDs.
- Charlie's confirmation (date and time) that the opt-in covers the CLI and scripts.
- The guard reused.
- The list of call sites now gated.
- The protected-change row added.
- Commands run and their results.
- "Devnet default; mainnet only for public reads with explicit opt-in; same-model review is not an audit."
