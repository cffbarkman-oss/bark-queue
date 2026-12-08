# spec-order-contract-venue-adapters: one order contract, several venue adapters

Repo: BLOOM · base: `main` · model: Opus 5.5 high · risk: HIGH (order/execution design; spec only)
Commit subject: `docs(spec-order-contract-venue-adapters): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

`/home/bark/code/bark-queue/reports/2026-12-08/research-11-competitor-api-docs-survey.md` F2/F3: Jupiter Swap/Trigger V2 changed (fees, custody, USD-only triggers), and Bark's order types are not written down as one contract. VISION: before consent show action, asset, recipient, total potential debit, costs, minimum receipt, expiry, cancellation/recovery; the user keeps control and an independent exit.

## Deliverable: `docs/bark/engineering/order-contract/SPEC.md`

1. The typed order contract (market, limit, conditional/trigger, migration-wait), its states (align with bark-recon `packages/execution/src/order-state.ts` and AUD-006 "Outcome unknown. Don't retry."), and invariants (mint binding: see execution-003; slippage cap 10,000 bps, owner N7).
2. Mapping tables to Jupiter V2 swap/trigger and pump.fun / PumpSwap instructions: what each venue can and cannot express; supply-basis rule for market-cap triggers.
3. Custody: any venue mode that takes custody of user funds conflicts with VISION; write it as an exact owner decision ask with options; adopt nothing.
4. 0% Bark fee everywhere (F1 B); venue fees disclosed (F2, F5).
5. Proposed queue items to implement it in bark-recon (areas, Fable for money paths).

## Repository rules (BLOOM)

- BLOOM trunk is `main`. Until the bark-recon import lands, BLOOM only gets import-planning and docs under `docs/bark/` (owner 8 Dec 11:27). Change only the files listed below.
- Do not modify bark-recon; read it with `git -C /home/bark/code/bark-recon show origin/frontier/round3b-2026-12:<path>` (or the branch named in this prompt).
- Plain, short English. Mark every unverified statement as unverified with its source and date. Missing evidence never reads as safety.
- Commit subject: `docs(<id>): <summary>`. One commit is fine.

## DONE when

The spec cites bark-recon paths and research-11 sections for every claim, marks unverified venue facts with their date, and `git status --porcelain` is empty.
