# res-base-licence-register: Per-file licence register for the Base venues, including the Clanker v5 MIT-versus-BUSL reconciliation (6 Dec #6, P7)

Repo: BLOOM · base: `main` · model: Opus 5.5 high · kind: docs PR
Commit subject: `docs(res-base-licence-register): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Why

6 Dec #6: programme-specific licence clearance, licence and artefact hash recorded before any use. P7: invoke only for GPL venues. The Base dossier left DV-04 (Clanker bundle), Uniswap BUSL files, Aerodrome gauges, Zora and Flaunch open, and the testnet survey left T9 (Clanker v5: MIT only, or mixed BUSL/UNLICENSED?). Sources: `/home/bark/code/bark-queue/reports/2026-12-09/res-base-venue-dossiers.md`, `/home/bark/code/bark-queue/reports/2026-12-09/res-evm-testnet-survey.md` (T9), `/home/bark/code/bark-queue/reports/2026-12-09/res-licence-evidence-gaps.md` (method).

## What to write

Per venue and contract: Sourcify match id (or verified-source URL), per-file SPDX counts, the licence text's URL and hash, bundle hash, and a status (clear to invoke / clear to read / blocked / unknown). Resolve T9 file by file on both chains. Questions for legal go to a short final list (they will join the legal pack).

## Files you may change (exactly)

- `docs/bark/knowledge/licences/base-venues.md`

## Repository rules (BLOOM)

- BLOOM trunk is `main`. Until the bark-recon import lands, BLOOM only gets docs under `docs/bark/` (owner 8 Dec 11:27). Change only the files listed below.
- Read bark-recon with `git -C /home/bark/code/bark-recon show origin/frontier/round3b-2026-12:<path>`; never modify it.
- Plain, short English. Mark every unverified statement as unverified with its source and access date. Missing evidence never reads as safety; unknown is never shown as 0.
- Public sources only, fetched with `curl -sL` (no web-search tool), no sign-ups, no keys. Commit subject: `docs(<id>): <summary>`. Never amend or force-push.

## DONE when

The files above exist and answer every point, each fact cites its source with an access date, `git status --porcelain` is empty, and the PR text lists what stays unverified.
