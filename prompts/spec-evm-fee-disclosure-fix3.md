# spec-evm-fee-disclosure-fix3: continuation of PR #94 (`spec-evm-fee-disclosure`)

Repo: BLOOM · branch `queue/spec-evm-fee-disclosure-2026-12-09` (PR #94) · model: Opus 5.5 high
Commit subject: `docs(spec-evm-fee-disclosure-fix3): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials. Never amend, rebase or force-push. Only fix what the findings below name; do not widen the areas. If a finding cannot be fixed inside the declared areas, put it in a `## Needs Charlie's decision` section instead of editing outside them.

The runner skips the implement step on this continuation: a fresh review runs first, and fix rounds make the change.

## Why this item exists

BLOOM PR #94 used its 2 fix rounds and still has 2 blocking findings (round 2). Nobody owned the remaining findings; this item does (owner 9 Dec 21:04, give every needs-attention PR an owner).

## Do (source: `/home/bark/code/bark-queue/reviews/spec-evm-fee-disclosure.round2.md`)

1. §3.5 (and PI2) of `docs/bark/engineering/evm-fee-disclosure/README.md` names `0x15F6...eB4c` (CL) and `0xDBA4...214d` (Bin) as the PancakeSwap Infinity protocol-fee controllers. Those are the values in Pancake's config repo, not the live controllers. Re-derive the live controllers read-only from chain data at a finalized block (the `CLPoolManager` / `BinPoolManager` protocolFeeController getters), cite block numbers and sources, and mark anything you cannot verify as "to be verified". Never invent an address.
2. §3.6 (AE1) covers only the Gauges V3 module `0x87D8...E8CB`. Add the two older Slipstream generations that the trunk's register still pins (each with its own `DynamicSwapFeeModule`, `0xF4Ec...2785` and `0x090b...803b`) and state that `getFee(pool)` does not check `factory.isPool(_pool)`, so the spec must require the isPool guard for older-generation pools. Take the full addresses from the trunk's register in bark-recon, not from memory.
3. Do not change any fee amount, rate or split (zero-fee rules F1-F10, 8 Dec). Docs only; public read-only data only; no keys, no sends.

## DONE when

Every finding above is fixed or listed under `## Needs Charlie's decision`; the repo's checks that ran before still pass on the branch head (the only allowed red line is the trunk's known protected-regions line). Evidence in the commit message: finding IDs closed, files changed, commands run with results. "Same-model review only; not an audit; nothing here is cleared for real funds."

---

# ORIGINAL ITEM PROMPT (spec-evm-fee-disclosure)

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

