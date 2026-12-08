# docs-04-manual-script-register: Register of the scripts outside the gate graph (manual, devnet-only, localnet-only, gate candidate)

Repo: bark-recon · base: `frontier/round3b-2026-12` (trunk) · model: Opus 5.5 high · code/docs
Commit subject: `docs(docs-04-manual-script-register): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec sections, both 8 Dec sections and the "8 Dec 2026 evening" section first; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet transactions, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`. Do not change any fee amount, rate or split (7 Dec 17:22, F-all). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

`/home/bark/code/bark-queue/reports/2026-12-08/research-07-ci-gate-inventory.md` (finding 7): about 53 scripts under `scripts/` are referenced by no gate, so nobody can tell a manual tool from a forgotten check.

## What to write

`docs/manual-scripts.md` (new): one table row per script on trunk that no gate, workflow or `package.json` script references. Columns: path, what it does (one line), class (manual tool / devnet-only / localnet-only / gate candidate), network use (none / devnet / localnet / public read), and the evidence that no gate references it (the search you ran). Rebuild the list from the trunk you are on; do not copy the report's count. No code change.

## Constraints

- Change nothing outside the areas: `docs/manual-scripts.md`. Never weaken, skip or delete a gate or a required check; never re-baseline a register.
- Run `npm run check` plus the targeted tests you touched, and report the results.

## Evidence for the commit message / PR text

- What changed, file by file, and the checks you ran with their results.
- Every claim about code cites `path:line` on the commit you read.
- Anything you could not verify is marked **unverified**.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

End your final message with the line `DONE docs-04-manual-script-register`.
