# spec-evm-authority-watch-r2: add the log-sources findings and the D1 re-baseline rule to the EVM authority-watch spec

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: Opus 5.5 high · kind: spec doc (docs only)
Commit subject: `ci(spec-evm-authority-watch-r2): <summary>` (gate 11 accepts `ci(<id>)` subjects for this repo)
Depends on: `spec-evm-venue-authority-watch` (bark-recon #61) being merged. Start from the current trunk, which then contains `docs/venues/evm-authority-watch.md`.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 9 Dec sections first: C1, K3, D1, D2, M8, M9 and the "Settled" row of 9 Dec night). Hard rules: draft PR only, Charlie merges, no push to the trunk, no keys, no sign-ups, no spend, no mainnet sends, never print or copy credentials. Do not change any fee amount, rate or split.

## Why

The research report `/home/bark/code/bark-queue/reports/2026-12-09/res-evm-free-log-sources.md` (read it whole, especially its §A, §B, §C and the findings table) found four things the merged spec does not cover yet. Owner decision D1 (9 Dec evening) and the 9 Dec night "Settled" row say they belong in this spec.

## What to add to `docs/venues/evm-authority-watch.md`

1. **L1, silent empty logs.** Several free endpoints answer `eth_getLogs` beyond their history window with an empty list instead of an error. The watcher must keep a per-endpoint verified window and a canary query; an empty answer outside the verified window is "unavailable", never "no event" (VISION: missing evidence is never safe). The watcher's primary signal is state reads at a finalized block; logs are secondary.
2. **L2, re-baseline after an upgrade (D1).** TokenManager V2 changes about twice a month. Write the bounded re-baseline procedure: new implementation bytecode hash, selector diff against the last baseline, re-simulated authority table, then a CRITICAL-reviewed baseline PR (two fresh reviewers). Per D1: read-only coverage resumes at once with the banner "upgraded at <time>, under review"; quotes and trading stay paused until the baseline PR merges; an authority change (owner, Safe owners or threshold, roles) pauses read-only coverage too.
3. **L5, second-tier authority.** EOA `0x5c23…5e2a` (take the full address from the report) holds the OPERATOR role on TokenManager V1 and V2; per the authority probe it can suspend tokens and set the launch fee. Add `hasRole(OPERATOR, <address>)` on both managers, and any change to the operator set, to the flag list, as an authority change under D1.
4. **L7, graduating state.** Four.meme graduation is two events in two transactions (`TradeStop`, then `LiquidityAdded` about 5 s later). Add a "graduating" state between them; route to the Pancake pair only after `LiquidityAdded` plus `getPair`; never read a missing curve pool in an aggregator as "no token".

Keep the spec venue-agnostic where it already is; put the Four.meme specifics in its Four.meme section. Cite the report path and section for each addition. Use only free, keyless sources (K8, M9: internal research only).

## Files you may change (exactly)

- `docs/venues/evm-authority-watch.md`

## DONE when

The four additions are in the spec with their sources, the repo's gates pass except the trunk's known red line, and one draft PR is open.
