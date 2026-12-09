# res-evm-address-pin: Pinned contract addresses for the Base and BNB venues and their testnets, each with source and verification

Repo: BLOOM · base: `main` · model: Opus 5.5 high · kind: docs PR
Commit subject: `docs(res-evm-address-pin): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Why

B6/P6: dossiers name venues but several addresses conflict or are unpinned (DV-01 Quoter conflict, DV-08 generation labels, DV-12 hook, DV-21 testnet). Sources: `/home/bark/code/bark-queue/reports/2026-12-09/res-base-venue-dossiers.md`, `/home/bark/code/bark-queue/reports/2026-12-09/res-bnb-venue-dossiers.md`, `/home/bark/code/bark-queue/reports/2026-12-09/res-evm-testnet-survey.md` §1, `/home/bark/code/bark-queue/reports/2026-12-09/res-bnb-licence-artefacts.md`.

## What to write

`addresses.json`: one record per contract `{chainId, venue, role, address, source URL, accessedAt, verifiedAt (Sourcify match id or "unverified"), deployer, codeHash, proxy: implementation slot value or null}`, for Base (8453), Base Sepolia (84532), BSC (56) and BSC testnet (97). Check each address yourself with keyless `eth_getCode` / `eth_getStorageAt` at a recorded block. `README.md`: how the file was built, the conflicts resolved (with evidence) and the ones left open.

## Files you may change (exactly)

- `docs/bark/knowledge/evm-addresses/README.md`
- `docs/bark/knowledge/evm-addresses/addresses.json`

## Repository rules (BLOOM)

- BLOOM trunk is `main`. Until the bark-recon import lands, BLOOM only gets docs under `docs/bark/` (owner 8 Dec 11:27). Change only the files listed below.
- Read bark-recon with `git -C /home/bark/code/bark-recon show origin/frontier/round3b-2026-12:<path>`; never modify it.
- Plain, short English. Mark every unverified statement as unverified with its source and access date. Missing evidence never reads as safety; unknown is never shown as 0.
- Public sources only, fetched with `curl -sL` (no web-search tool), no sign-ups, no keys. Commit subject: `docs(<id>): <summary>`. Never amend or force-push.

## DONE when

The files above exist and answer every point, each fact cites its source with an access date, `git status --porcelain` is empty, and the PR text lists what stays unverified.
