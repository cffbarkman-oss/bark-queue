# gates-04-mutation-suite-cadence: Gate mutation suite: documented cadence and a dispatch-only lane (adds coverage, required checks unchanged)

Repo: bark-recon · base: `frontier/round3b-2026-12` (trunk) · model: Opus 5.5 high · code/docs
Commit subject: `ci(gates-04-mutation-suite-cadence): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec sections, both 8 Dec sections and the "8 Dec 2026 evening" section first; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet transactions, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`. Do not change any fee amount, rate or split (7 Dec 17:22, F-all). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

`/home/bark/code/bark-queue/reports/2026-12-08/research-07-ci-gate-inventory.md` (finding 3): `BARK_GATE_MUTATIONS=1 node scripts/gate-mutations.mjs` proves the gates catch what they claim, but nothing runs it on a schedule.

## What to do

1. Add a manually dispatched job (or a step in the existing optional workflow) that runs the mutation suite on the self-hosted runner. It must not become a required check: that is an owner decision.
2. Document the cadence (before every gate-changing merge, and weekly) in `docs/gates.md` and how to run it locally in `docs/verification-local.md`.
3. If the suite itself has gaps you can see (a gate with no mutation), list them in `docs/gates.md` as open items; do not add mutations to gates other items are changing (gate 11, 39, 40).

## Constraints

- Change nothing outside the areas: `docs/gates.md,docs/verification-local.md,scripts/gate-mutations.mjs,.github/workflows/ci-optional.yml`. Never weaken, skip or delete a gate or a required check; never re-baseline a register.
- Run `npm run check` plus the targeted tests you touched, and report the results.

## Evidence for the commit message / PR text

- What changed, file by file, and the checks you ran with their results.
- Every claim about code cites `path:line` on the commit you read.
- Anything you could not verify is marked **unverified**.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

End your final message with the line `DONE gates-04-mutation-suite-cadence`.
