# research-13-base-ref-trunk-alignment: Scripts that default to origin/main while the trunk is far ahead: measure the effect, write the fix recipe

Repo: bark-recon · base: `frontier/round3b-2026-12` (trunk) · model: Opus 5.5 high · research (report only, no PR)

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec sections, both 8 Dec sections and the "8 Dec 2026 evening" section first; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet transactions, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`. Do not change any fee amount, rate or split (7 Dec 17:22, F-all). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

`/home/bark/code/bark-queue/reports/2026-12-08/research-07-ci-gate-inventory.md` (finding 4): `scripts/base-ref.mjs`, `scripts/secret-scan.mjs` and `scripts/gen-api-changelog.mjs` default to `origin/main` while the trunk `frontier/round3b-2026-12` is hundreds of commits ahead, so diffs, scans and the API changelog may cover the wrong range.

## What to do

Read-only: for each script, what range it uses today in CI and locally, what it misses or double-counts, and a concrete fix proposal (which default, which env variable) that a later item can implement; any change of the default base needs Charlie's decision, so list it as a question. Include the exact regeneration recipe for `docs/api-changelog.md`. Report path: `/home/bark/code/bark-queue/reports/<today>/research-13-base-ref-trunk-alignment.md`.

## Report rules

- Write the report to the path given above. Start with a five-line summary, then findings rated frequency × severity (owner rule 29 Oct 2026: below 5 is file-only), then proposed follow-up queue items (id, repo, areas, model, why) and, separately, "Questions for Charlie" with three options and a recommendation each (only genuine decisions).
- Every claim about code cites `path:line` and the commit; every fact from the web cites the URL and the date you read it. Anything you could not verify is marked **unverified**.
- Read-only: change no repository file, open no PR, sign up for nothing, spend nothing, send no transaction. Public read-only HTTP reads are allowed (6 Dec #4); no API keys.

End your final message with the line `REPORT {id} <report path>`.
