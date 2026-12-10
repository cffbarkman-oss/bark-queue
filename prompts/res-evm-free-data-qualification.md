# res-evm-free-data-qualification: Base and BNB data on free sources first (pick B7): what free tiers cover and where they fall short

Repo: BLOOM · base: `main` · model: Opus 5.5 high · research (report only, no PR)

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec sections, both 8 Dec sections and the "8 Dec 2026 evening" section first; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet transactions, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`. Do not change any fee amount, rate or split (7 Dec 17:22, F-all). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

8 Dec evening B7: qualify Base and BNB data on free sources first; no spend. `/home/bark/code/bark-queue/reports/2026-12-08/res-base-bnb-survey.md` (F11) listed paid options without testing the free ones.

## What to do

For public RPC, GeckoTerminal (free), Etherscan V2 free tier, DexScreener and the venues' own public APIs: which fields Bark needs (price, pool reserves, holders, deployer, contract source/ABI, fees) each covers, rate limits, terms of use for a commercial product (quote the terms, URL, date), and where free coverage stops. Then, separately and only for reference, the public price of the cheapest tier that would close each gap (no sign-up). Report path: `/home/bark/code/bark-queue/reports/<today>/res-evm-free-data-qualification.md`.

## Report rules

- Write the report to the path given above. Start with a five-line summary, then findings rated frequency × severity (owner rule 29 Oct 2026: below 5 is file-only), then proposed follow-up queue items (id, repo, areas, model, why) and, separately, "Questions for Charlie" with three options and a recommendation each (only genuine decisions).
- Every claim about code cites `path:line` and the commit; every fact from the web cites the URL and the date you read it. Anything you could not verify is marked **unverified**.
- Read-only: change no repository file, open no PR, sign up for nothing, spend nothing, send no transaction. Public read-only HTTP reads are allowed (6 Dec #4); no API keys.

End your final message with the line `REPORT {id} <report path>`.
