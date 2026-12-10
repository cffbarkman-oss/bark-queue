# res-bsc-testnet-read-path: BSC testnet: can a block scan on the official RPC replace eth_getLogs for rehearsal reads? (P6)

Repo: BLOOM · kind: research (report only) · model: Haiku 5.5 high
Report: the path the runner gives you.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Question

P6: BNB rehearsals run on local BSC forks and BSC testnet (PancakeSwap v2 and Infinity), no spend. Measure whether a block scan (`eth_getBlockByNumber` with full transactions plus receipts) on the official BSC testnet RPC keeps up with the chain within free rate limits, versus `eth_getLogs`. Record rates, error shapes and the block lag reached. Source context: `/home/bark/code/bark-queue/reports/2026-12-09/res-evm-testnet-survey.md`.

## Research rules

- Read-only: change no tracked file, commit nothing, open no PR, post no PR comment. Your deliverable is the Markdown report at the path the runner gives you.
- Public sources only, fetched with `curl -sL` (no web-search tool); no sign-ups, no keys, no spend; paced keyless calls only (at most 1 request per second per host).
- Cite every claim with `path:line` (and branch or SHA) or a URL with its access date. Mark anything you could not verify as **unverified**.
- End with "Suggested next steps": proposed queue items (id, repo, areas, model tier, why). Proposals only; nothing is queued by you.
- Rate each defect: frequency 1-10 x severity 1-10; below 5 is "file-only" (owner rule 29 Oct).
