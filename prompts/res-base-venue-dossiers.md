# res-base-venue-dossiers: venue dossiers for Base (research report, docs only)

Repo: BLOOM · kind: research (report only) · model: Qwen4 Max
Report: the path the runner gives you.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec section, both 8 Dec sections and the "8 Dec 2026 evening" section first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

Owner picks B5, B6, B7 and B8 (8 Dec 23:10): Bark first trades and reads on Base and BNB through existing venues with their fees disclosed; dossiers are written for the confirmed set, on free data sources only, no spend, no sign-ups, no code. Start from `/home/bark/code/bark-queue/reports/2026-12-08/res-base-bnb-survey.md` and do not repeat it: go one level deeper per venue.

## Venues

Clanker v5, Uniswap v4, Aerodrome; secondary Zora (read only: its licence blocks copying), Flaunch, Virtuals.

## For each venue write

1. Contract addresses on this chain with the source of each (official docs or a verified explorer page, URL and access date), the version, and whether the source is verified.
2. Licence of contracts, SDK and ABIs, with the exact file and commit or package version. State plainly what Bark may do: invoke as deployed, use the ABI, use the SDK, copy code. Unknown stays "unknown" (6 Dec #6, #11).
3. The fee model in full: every fee a trader or creator pays, who receives it, whether an integrator can set it to zero, and what Bark would have to **disclose** (picks F2, F5: venue fees are disclosed, never zeroed; an unreported fee is "unknown", never 0).
4. The read path: which events and view calls give price, reserves, liquidity, graduation or migration state; finality and reorg depth to respect; what a free public RPC and the free data sources can and cannot serve (rate limits with their source).
5. The trade path for an external wallet: the call a user signs, approvals needed, slippage and deadline parameters, how a minimum receipt is guaranteed, failure and partial-fill modes.
6. Testnet availability (which network, which version, verified or not) and what a rehearsal could prove there.
7. Risks specific to the venue: upgradeable proxies and who holds the keys, pausable functions, taxes or hooks that change the received amount, known incidents.

## Research rules

- Read-only: change no tracked file, commit nothing, open no PR, post no PR comment. Your deliverable is the Markdown report at the path the runner gives you.
- Cite every claim with `path:line` (and branch or SHA) or a URL with its access date. Mark anything you could not verify as **unverified**.
- Rate each defect: frequency 1-10 × severity 1-10; below 5 is "file-only" (owner rule 29 Oct).
- Same-model or cross-model AI review is not an independent or human audit; say so in the report.

## Report format

One section per venue with the seven points, then a comparison table (venue × licence, integrator fee floor, testnet, read path on free data, upgrade authority), then "Open questions for Charlie" (genuine decisions only, each with three options and a recommendation), then "Suggested next steps" (proposals only).
