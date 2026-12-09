# spec-evm-finality-outcome: Spec: per-chain finality labels and the unknown-outcome flow on Base and BNB (6 Dec #7, B2)

Repo: BLOOM · base: `main` · model: Opus 5.5 high · kind: docs PR
Commit subject: `docs(spec-evm-finality-outcome): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Why

6 Dec #7 and B2: "Outcome unknown. Don't retry." Bark may let the user close an attempt only after proving the transaction can no longer land and did not execute. EVM chains differ from Solana: nonces, replacement transactions, reorg depth, `safe`/`finalized` tags on Base (OP stack, L1 data) and BSC (fast finality). Sources: `/home/bark/code/bark-queue/reports/2026-12-09/res-evm-testnet-survey.md`, `/home/bark/code/bark-queue/reports/2026-12-09/res-base-venue-dossiers.md` (DV-16), BLOOM `docs/bark/engineering/order-contract/` on `main` (B1/B2 order contract).

## What to write

Per chain: finality stages and their user wording, the evidence that a transaction can no longer land (nonce consumed by another tx at finality, deadline passed at a finalized block), how "did not execute" is proven, replacement/cancel handling, and timing bounds. Map to the order contract's states. Acceptance cases a later implementation must pass.

## Files you may change (exactly)

- `docs/bark/engineering/evm-finality/README.md`

## Repository rules (BLOOM)

- BLOOM trunk is `main`. Until the bark-recon import lands, BLOOM only gets docs under `docs/bark/` (owner 8 Dec 11:27). Change only the files listed below.
- Read bark-recon with `git -C /home/bark/code/bark-recon show origin/frontier/round3b-2026-12:<path>`; never modify it.
- Plain, short English. Mark every unverified statement as unverified with its source and access date. Missing evidence never reads as safety; unknown is never shown as 0.
- Public sources only, fetched with `curl -sL` (no web-search tool), no sign-ups, no keys. Commit subject: `docs(<id>): <summary>`. Never amend or force-push.

## DONE when

The files above exist and answer every point, each fact cites its source with an access date, `git status --porcelain` is empty, and the PR text lists what stays unverified.
