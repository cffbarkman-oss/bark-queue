# webhooks-01-delivery-retention: finished webhook deliveries must not fill the queue, and each attempt is signed at its own time

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: opus · risk: notification availability (no funds)
Commit subject: `fix(review-webhooks-01-delivery-retention): <summary>`

## Goal and why

`@bark/webhooks` (`packages/webhooks/src/service.ts`) has two problems.

1. **Finished deliveries count toward the global cap forever.** Delivered, dead-lettered and cancelled deliveries stay in the delivery map, and every one of them counts against the global delivery cap (default 1,000). After about 1,000 ordinary deliveries, `enqueue` refuses work for every owner until a restart. That shuts off the first-party informational alerts the owner approved (6 Dec #14: "your transaction finalized", "your claim is available").
2. **Every attempt is signed with the tick's start time.** All attempts in a batch get `x-bark-timestamp` from the start of the tick, and retry times are computed from it. Attempts run one after another, so a batch stuck behind slow endpoints can exceed the receiver's 300-second replay window. Valid deliveries are then rejected, and one owner's slow endpoint delays everyone else's.

## Findings covered

From `docs/review/CLAUDE-server-api.md`. Read it with `git show origin/review/claude-r3b-2026-12:docs/review/CLAUDE-server-api.md`. The review was at `74c3c9a5`, so re-locate lines before editing.

- CLAUDE-server-api-011 (low): `service.ts` around old lines 135 and 247.
- CLAUDE-server-api-012 (low): `service.ts` around old lines 278–321.

## Files you may change (exactly)

- `packages/webhooks/src/service.ts`
- `packages/webhooks/test/service.synthetic.test.ts`

## Steps

1. **Count only pending deliveries.** The capacity check must count pending deliveries only.
2. **Evict finished deliveries.** Evict finished ones (delivered, dead-lettered, cancelled) by count, by age, or both, using an injected clock:
   - Keep a bounded number of recent finished deliveries per subscription, so the existing inspection APIs keep working.
   - Pick defaults that preserve today's observable behaviour in the existing tests.
   - State the defaults in a doc comment.
   - If an existing API promises to return all past deliveries, stop and report instead.
3. **Per-owner fairness.** Add a per-owner cap for pending deliveries and subscriptions, as an optional constructor option with a default equal to today's global cap, so no current caller changes behaviour. This stops one owner from exhausting capacity for everyone.
4. **Per-attempt time.** Take the clock per attempt: sign each attempt with the time it is sent, and compute `due` for a retry from that attempt's own time.
5. **Limit head-of-line blocking.** If the module processes attempts strictly in sequence, process at most N attempts per owner per tick (an option with a default that keeps existing tests valid). Do not add real concurrency or timers.
6. **Regression checks**, inside existing top-level tests in `service.synthetic.test.ts` (see constraint 1):
   - 1,500 ordinary deliveries do not block `enqueue`;
   - one owner at their cap does not block another owner;
   - two attempts in one tick with a clock that advances between them carry different timestamps;
   - a retry's `due` is measured from its own attempt.

## Non-goals

- Transport, signing algorithm or the receiver replay window.
- Market-alert sources (`market-alert` and `sources` files).

## Repository constraints (bark-recon; read before editing)

bark-recon's gates regenerate committed documents that open draft PRs #11/#12 also change, and some paths are protected. This item must leave all of these byte-for-byte unchanged:

1. **Package index and test counts.** No change to `docs/package-index.md`, `README.md` or the count lines in `docs/architecture.md`, `docs/research/bark-map.md` and `docs/state-of-the-project.md`. `scripts/index.mjs` counts top-level `test(`, `test.todo(`, `test.skip(` and `test.only(` lines in `packages/*/test/*.test.ts`, and lists every exported name. So:
   - add regression checks inside an existing, relevant top-level test (extra assertions, or `await t.test("...", ...)` subtests), not as new top-level tests;
   - add, rename or remove no exported name of any package entrypoint. New constructor options are fields of an existing options type, which is fine.
2. **Attack surface.** No change to `docs/review/attack-surface.md` (`node scripts/review-surface.mjs --check`). Per file, it pins:
   - the line of every `process.env` read, every filesystem call and every literal network host;
   - every declared function named `parse*`, `decode*`, `validate*`, `sanitize*`, `normalize*`, `encode*`, `scan*`, `readJson*`, `readBody*`, `assertValid*` or `matchRoute*`;
   - which primitive kinds a file uses.

   `test/service.synthetic.test.ts` has pinned `process.env` lines 168–187, so add test code only after line 187.
3. **Frontier TODOs.** No change to `docs/frontier-todos.md` (`node scripts/frontier-todos.mjs --check`). `service.ts` has a frontier TODO at about line 67; make all edits below it, or keep the lines above it unchanged in count. `test/service.synthetic.test.ts` has one at about line 259; extend a test located after it, or keep the line count above it unchanged.
4. **Privacy data map.** No change to `docs/privacy-data-map.md` (`node scripts/privacy-data-map.mjs`). Add no new stored collection: no Map/Set/array fields or variables named like stores, caches, state, journals or records. Implement per-owner counts by computing them from the existing delivery and subscription maps, not with a new map. If that is impossible, stop and report.
5. **Protected regions.** No protected-region change (`node scripts/check-protected.mjs`). Do not edit `docs/audit/`, `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`.

If the correct fix genuinely needs one of these to change, do not rename or restructure code just to dodge an inventory. Stop, leave the worktree clean, and say in your final answer which generated file would change and why.

## DONE when

All of these pass in the worktree, and `git status --porcelain` is empty afterwards (`dist/` and `node_modules/` stay untracked):

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/webhooks/dist/test/*.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- The finding IDs (server-api-011, -012).
- The retention, per-owner and per-tick defaults, and why they keep current behaviour.
- Before/after for the 1,500-delivery scenario.
- The tests you extended, and the commands you ran with their results.
- "Same-model review only; not an audit."
