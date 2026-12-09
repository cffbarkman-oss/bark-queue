# res-evm-free-log-sources: Free, terms-clean event-log sources for Base and BSC, including Four.meme's upgrade and role history (P9, FM4)

Repo: BLOOM · kind: research (report only) · model: Opus 5.5 high
Report: the path the runner gives you.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Question

Owner P9: qualify free RPC endpoints plus DexScreener/GeckoTerminal free tiers for BNB event data in one measured item; a paid plan comes back to Charlie with a price only if free paths fail. Measure, with paced keyless calls, which free public endpoints serve `eth_getLogs` over useful ranges on Base and BSC mainnet (max block range, rate limit, archive depth, error shapes), and use the best one to collect `Upgraded`, `AdminChanged`, `OwnershipTransferred`, `RoleGranted`/`RoleRevoked` for Four.meme TM1/TM2/Helper3/TRADING_FEES and the factory since block 41,983,675 (FM4 in `/home/bark/code/bark-queue/reports/2026-12-09/res-fourmeme-authority-probe.md`). Also record Clanker v5 and Four.meme graduation events' availability. Read each endpoint's terms (commercial use, attribution, data redistribution) and quote the clauses. Start from `/home/bark/code/bark-queue/reports/2026-12-09/res-evm-free-data-qualification.md` and `/home/bark/code/bark-queue/reports/2026-12-09/res-evm-testnet-survey.md`.

## Research rules

- Read-only: change no tracked file, commit nothing, open no PR, post no PR comment. Your deliverable is the Markdown report at the path the runner gives you.
- Public sources only, fetched with `curl -sL` (no web-search tool); no sign-ups, no keys, no spend; paced keyless calls only (at most 1 request per second per host).
- Cite every claim with `path:line` (and branch or SHA) or a URL with its access date. Mark anything you could not verify as **unverified**.
- End with "Suggested next steps": proposed queue items (id, repo, areas, model tier, why). Proposals only; nothing is queued by you.
- Rate each defect: frequency 1-10 x severity 1-10; below 5 is "file-only" (owner rule 29 Oct).
