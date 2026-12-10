# spec-evm-fee-disclosure: Spec: component-level fee disclosure for Base and BNB venues (unknown is never 0; F2, F5, B3, B5)

Repo: BLOOM · base: `main` · model: Opus 5.5 high · kind: docs PR
Commit subject: `docs(spec-evm-fee-disclosure): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Why

F5: an unreported venue fee shows as "unknown", never 0 bps. F2: venue, LP and network fees are disclosed, not zeroed. B5: Base and BNB trade through existing venues with their fees disclosed. Venues encode fees differently: Uniswap v4 hook and protocol fees (DV-05) and sentinels (DV-06), Clanker splits, Four.meme 1% trading fee and launch fee, PancakeSwap v2/Infinity, Aerodrome, Base L1 data fee. Sources: `/home/bark/code/bark-queue/reports/2026-12-09/res-base-venue-dossiers.md`, `/home/bark/code/bark-queue/reports/2026-12-09/res-bnb-venue-dossiers.md`, `/home/bark/code/bark-queue/reports/2026-12-09/res-fourmeme-authority-probe.md` §1.4, BLOOM `docs/bark/engineering/cost-disclosure/` on `main` (the Solana all-in cost spec): match its model.

## What to write

Per venue: each fee component, where it is read (contract, field, event), its unit (rate or amount), how unknown/unavailable/observed are shown, and which ones are disclosed before consent. Include network fees and the Base L1 data fee as amounts. No fee code and no Bark fee (C3: any Bark share is 0).

## Files you may change (exactly)

- `docs/bark/engineering/evm-fee-disclosure/README.md`

## Repository rules (BLOOM)

- BLOOM trunk is `main`. Until the bark-recon import lands, BLOOM only gets docs under `docs/bark/` (owner 8 Dec 11:27). Change only the files listed below.
- Read bark-recon with `git -C /home/bark/code/bark-recon show origin/frontier/round3b-2026-12:<path>`; never modify it.
- Plain, short English. Mark every unverified statement as unverified with its source and access date. Missing evidence never reads as safety; unknown is never shown as 0.
- Public sources only, fetched with `curl -sL` (no web-search tool), no sign-ups, no keys. Commit subject: `docs(<id>): <summary>`. Never amend or force-push.

## DONE when

The files above exist and answer every point, each fact cites its source with an access date, `git status --porcelain` is empty, and the PR text lists what stays unverified.
