# res-evm-data-costs: Price sheet for Base/BNB data and RPC providers, for Charlie (no sign-ups)

Repo: BLOOM · kind: research (report only) · model: Haiku 5.5 high
Report: the path the runner gives you.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Question

Owner B7/P9: free sources first; a paid plan only comes back with a price. Build the price sheet now so the comparison is ready: Etherscan v2 tiers (note B3: Charlie will create one free key), Birdeye, GeckoTerminal Pro, DexScreener, QuickNode, Alchemy, Ankr, Chainstack and dRPC for Base and BSC: price per month, request/compute limits, archive and `eth_getLogs` limits, websocket support, terms on commercial use and redistribution. Public pricing pages only, with access dates; unknown stays unknown.

## Research rules

- Read-only: change no tracked file, commit nothing, open no PR, post no PR comment. Your deliverable is the Markdown report at the path the runner gives you.
- Public sources only, fetched with `curl -sL` (no web-search tool); no sign-ups, no keys, no spend; paced keyless calls only (at most 1 request per second per host).
- Cite every claim with `path:line` (and branch or SHA) or a URL with its access date. Mark anything you could not verify as **unverified**.
- End with "Suggested next steps": proposed queue items (id, repo, areas, model tier, why). Proposals only; nothing is queued by you.
- Rate each defect: frequency 1-10 x severity 1-10; below 5 is "file-only" (owner rule 29 Oct).
