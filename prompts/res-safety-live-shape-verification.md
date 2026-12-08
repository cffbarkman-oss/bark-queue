# res-safety-live-shape-verification: Safety providers: record the real response shapes (GoPlus, RugCheck, Jupiter audit) once, read-only

Repo: bark-recon · base: `frontier/round3b-2026-12` (trunk) · model: Opus 5.5 high · research (report only, no PR)

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec sections, both 8 Dec sections and the "8 Dec 2026 evening" section first; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet transactions, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`. Do not change any fee amount, rate or split (7 Dec 17:22, F-all). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

`/home/bark/code/bark-queue/reports/2026-12-08/res-safety-data-coverage.md` (F1, F2, F10, F12): the providers' docs contradict each other on field names, units and presence, so decoders in bark-recon guess.

## What to do

One dated, read-only observation pass with public, keyless HTTP requests (6 Dec #4): GoPlus Solana token security for three mints (one plain SPL, one Token-2022 with a transfer fee, one pump.fun token), RugCheck `/report`, Jupiter's public token/audit fields. Record the exact payload shapes (field names, types, units, nulls), current rate limits and auth requirements; redact nothing because no keys are used, but never include a key if one appears. Compare against bark-recon's decoders (`packages/venues/src/` on trunk, `path:line`) and list every mismatch. Report path: `/home/bark/code/bark-queue/reports/<today>/res-safety-live-shape-verification.md`.

## Report rules

- Write the report to the path given above. Start with a five-line summary, then findings rated frequency × severity (owner rule 29 Oct 2026: below 5 is file-only), then proposed follow-up queue items (id, repo, areas, model, why) and, separately, "Questions for Charlie" with three options and a recommendation each (only genuine decisions).
- Every claim about code cites `path:line` and the commit; every fact from the web cites the URL and the date you read it. Anything you could not verify is marked **unverified**.
- Read-only: change no repository file, open no PR, sign up for nothing, spend nothing, send no transaction. Public read-only HTTP reads are allowed (6 Dec #4); no API keys.

End your final message with the line `REPORT {id} <report path>`.
