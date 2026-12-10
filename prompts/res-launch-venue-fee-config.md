# res-launch-venue-fee-config: Launch venues under zero Bark fees: can partner and creator shares be 0 on Meteora DBC and Raydium LaunchLab? (C3, C7, R3/R7/Q8)

Repo: BLOOM · kind: research (report only) · model: Opus 5.5 high
Report: the path the runner gives you.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Question

Owner picks C3 and C7 (9 Dec): any Bark share of a venue fee is a Bark fee (0 by default). From the public IDLs and docs (no fee code, no sends), answer for Meteora DBC and Raydium LaunchLab: the allowed range of `creator_trading_fee_percentage` and what happens with partner = 0; whether DBC's 0.25% minimum base fee forces a non-protocol share to partner or creator (and the options: creator 100%, a venue/config where 0 is possible); LaunchLab `platform_fee_bps` = 0 behaviour, its protocol fee, and whether the 0.1% referral is added on top; post-migration Fee Key versus burn options and who receives LP fees. Give, per venue, the exact config that yields 0 Bark share and the fees the user still pays (disclosed, not zeroed: F2). Start from `/home/bark/code/bark-queue/reports/2026-12-09/res-revenue-model-options.md` §2.5, §6 Q8 and BLOOM `docs/bark/backend/ZERO-FEE-CONFIG-INVENTORY.md`.

## Research rules

- Read-only: change no tracked file, commit nothing, open no PR, post no PR comment. Your deliverable is the Markdown report at the path the runner gives you.
- Public sources only, fetched with `curl -sL` (no web-search tool); no sign-ups, no keys, no spend; paced keyless calls only (at most 1 request per second per host).
- Cite every claim with `path:line` (and branch or SHA) or a URL with its access date. Mark anything you could not verify as **unverified**.
- End with "Suggested next steps": proposed queue items (id, repo, areas, model tier, why). Proposals only; nothing is queued by you.
- Rate each defect: frequency 1-10 x severity 1-10; below 5 is "file-only" (owner rule 29 Oct).
