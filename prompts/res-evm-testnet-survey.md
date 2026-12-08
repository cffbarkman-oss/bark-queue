# res-evm-testnet-survey: Base Sepolia and BSC testnet: which venues are deployed, faucets, limits, finality

Repo: BLOOM · base: `main` · model: Opus 5.5 high · research (report only, no PR)

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec sections, both 8 Dec sections and the "8 Dec 2026 evening" section first; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet transactions, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`. Do not change any fee amount, rate or split (7 Dec 17:22, F-all). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

8 Dec evening B5-B7: Base and BNB start with trades and reads through existing venues; data on free sources first. `/home/bark/code/bark-queue/reports/2026-12-08/res-base-bnb-survey.md` (F10) could not confirm which venues exist on the test networks, so no rehearsal plan can be written yet.

## What to do

For Clanker v5, Four.meme, Uniswap v4, PancakeSwap v2/Infinity and Aerodrome: is there an official testnet deployment (address, source, date), faucet caps, public RPC limits, finality parameters, and what a read-only and a capped test trade rehearsal would need. End with a feasibility table and what is unknown. Report path: `/home/bark/code/bark-queue/reports/<today>/res-evm-testnet-survey.md`.

## Report rules

- Write the report to the path given above. Start with a five-line summary, then findings rated frequency × severity (owner rule 29 Oct 2026: below 5 is file-only), then proposed follow-up queue items (id, repo, areas, model, why) and, separately, "Questions for Charlie" with three options and a recommendation each (only genuine decisions).
- Every claim about code cites `path:line` and the commit; every fact from the web cites the URL and the date you read it. Anything you could not verify is marked **unverified**.
- Read-only: change no repository file, open no PR, sign up for nothing, spend nothing, send no transaction. Public read-only HTTP reads are allowed (6 Dec #4); no API keys.

End your final message with the line `REPORT {id} <report path>`.
