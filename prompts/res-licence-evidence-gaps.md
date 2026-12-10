# res-licence-evidence-gaps: Licence evidence gaps for the import: verify upstream licences of retained excerpts and web docs

Repo: BLOOM · base: `main` · model: Opus 5.5 high · research (report only, no PR)

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec sections, both 8 Dec sections and the "8 Dec 2026 evening" section first; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet transactions, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`. Do not change any fee amount, rate or split (7 Dec 17:22, F-all). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

`/home/bark/code/bark-queue/reports/2026-12-08/res-import-licence-inventory.md` (findings 4/5) could not verify the upstream licences of raydium-idl, the raydium sdk-V2 demo, the pump public docs, 18 retained web docs and the pump.fun mirror versus its official source. These feed legal questions 8 and 9 (pick B9).

## What to do

For each item: the retained path in BLOOM, the upstream URL, the licence found there (with the URL and read date), whether the retained bytes match upstream (hash both where possible), and "unknown" where it cannot be verified. Report path: `/home/bark/code/bark-queue/reports/<today>/res-licence-evidence-gaps.md` (`<today>` = the date the runner gives you).

## Report rules

- Write the report to the path given above. Start with a five-line summary, then findings rated frequency × severity (owner rule 29 Oct 2026: below 5 is file-only), then proposed follow-up queue items (id, repo, areas, model, why) and, separately, "Questions for Charlie" with three options and a recommendation each (only genuine decisions).
- Every claim about code cites `path:line` and the commit; every fact from the web cites the URL and the date you read it. Anything you could not verify is marked **unverified**.
- Read-only: change no repository file, open no PR, sign up for nothing, spend nothing, send no transaction. Public read-only HTTP reads are allowed (6 Dec #4); no API keys.

End your final message with the line `REPORT {id} <report path>`.
