# decoders-01-layout-drift-signal: an unknown pump.fun or PumpSwap layout is counted everywhere and pauses the venue on real data

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: Opus 5.5 high · risk: price and index integrity (read-only data path; no signing, no funds)
Commit subject: `fix(review-decoders-01-layout-drift-signal): <summary>`
Depends on: `fold-11b-sol-trunk-merge` (#11 merged: it adds the `extended-unknown` layout evidence this item uses).

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec section, both 8 Dec sections and the "8 Dec 2026 evening" section first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

Owner pick A8 (8 Dec 23:10) and 6 Dec #4 ("a detected program change pauses that integration"). Finding rev11-004 (`/home/bark/code/bark-queue/reports/2026-12-08/rev-11-sol-round4-review.md`): an event or account longer than the decoder knows (`extended-unknown`) means the venue's program has probably changed. Today such trades are priced and indexed silently, with no counter. Missing evidence must never read as safe.

## Required behaviour

1. Count every `extended-unknown` event and account per venue (pump.fun curve, PumpSwap) in the indexer's stats, on every network and in tests.
2. On the mainnet-read path (the one behind `BARK_MAINNET_READ`), an `extended-unknown` layout puts that venue into a paused state: it is not priced, not indexed as a trade and not used for quotes; consumers get the typed state "unavailable: venue program changed", distinct from "unknown" and from "observed". Nothing is defaulted to 0.
3. The pause is per venue, lasts for the process lifetime and is never cleared automatically; a reviewed decoder update (a code change) is what lifts it. Say so in `docs/pumpfun-layouts.md` or the nearest existing runbook.
4. On devnet, localnet and in synthetic tests: count and flag, keep decoding the known prefix.
5. Tests: an `extended-unknown` sell and buy on each venue; the paused venue refuses a quote; a known layout on the other venue keeps working; the counter increments; the state is never rendered as safe or as 0.

## Files you may change

`packages/pumpfun/`, `packages/pumpswap/`, `packages/indexer/`, and the one doc named in step 3. New checks go inside existing top-level tests where possible (new top-level tests change `docs/package-index.md`; regenerate it with `node scripts/index.mjs --write` only if the folds have merged and pick A5 has ended Q2, and say so).

## Repository constraints (bark-recon)

- Protected regions in these packages need one `self` row each in `docs/audit/protected-changes.md`, in the same commit (`scripts/register-self-row.mjs`). Never edit existing rows.
- No `process.env` read may be added; use the existing mainnet-read switch.
- Nothing here may contact devnet or mainnet.

## DONE when

`npm run build`, `npm run typecheck`, the pumpfun, pumpswap and indexer tests, `node scripts/check-protected.mjs`, `node scripts/review-surface.mjs --check`, `node scripts/index.mjs --check` and `npm run check` pass, except: Known red gate on the trunk: `protected-regions` reports one line (`whole:packages/execution/`, digest unrecorded) once #46 is merged, and 22 lines before. The execution-003 fix (`exec-01`) clears it. Compare with the trunk and list only differences; do not fix trunk reds here. `git status --porcelain` is empty.

## Evidence for the commit message / PR text

- The finding IDs closed (and any left open, with why).
- What changed, file by file, and the commands above with their results.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

End your final message with the line `DONE decoders-01-layout-drift-signal`.
