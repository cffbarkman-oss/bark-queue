# spec-risk-flag-state-mapping: Spec: per-flag observed / unknown / unavailable states for token safety data

Repo: BLOOM · base: `main` · model: Opus 5.5 high · docs only
Commit subject: `docs(spec-risk-flag-state-mapping): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec sections, both 8 Dec sections and the "8 Dec 2026 evening" section first; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet transactions, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`. Do not change any fee amount, rate or split (7 Dec 17:22, F-all). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

`/home/bark/code/bark-queue/reports/2026-12-08/res-safety-data-coverage.md` maps GoPlus, RugCheck, Jupiter and RPC safety fields and finds that several numbers are not comparable or have no published method (F5 LP locks, F6 sell-path simulation, F7 dev history, F8 paid boosts, F9 holder concentration, F11). Owner rules: N9 (an unattributed simulation verdict stays high severity, never safe), F4 B (missing protection never reads as safety), F5 (an unreported venue fee shows "unknown", never 0 bps).

## What to write

`docs/bark/engineering/risk-states/SPEC.md`:
1. The general state rule (observed-true, observed-false, unknown, unavailable) with triggers, and that "unknown" never counts toward a coverage score.
2. One row per flag: source(s), basis and scope (e.g. top-10 token accounts incl. or excl. pools), freshness, what is shown when sources disagree, what is shown when nothing is known.
3. LP lock: "unknown" unless a named locker or a burn is observed; concentrated pools and pre-graduation curves have no LP token.
4. Paid boosts and ads never feed safety or organic ranking.
5. Requirements for bark-recon's token page model (an unknown slot per risk factor), citing the current types by `path:line`, as a proposal for a later code item.
Extend BLOOM's `docs/TOKEN_PAGE_SPEC.md` by reference only; do not edit delivered docs.

## Constraints

- BLOOM gets docs only until the import (8 Dec 11:27). Change nothing outside the areas: `docs/bark/engineering/risk-states/`.
- Code that this spec implies is built later in bark-recon (or in BLOOM after the import); do not write code here.
- Run BLOOM's checks that apply to docs (`python3 scripts/check-static.py` if present, `git diff --check`).
- Plain English, short sentences. Every requirement says which owner decision it rests on, or is marked "new: needs Charlie" and listed at the end under "Questions for Charlie" with three options and a recommendation.

## Evidence for the commit message / PR text

- What changed, file by file, and the checks you ran with their results.
- Every claim about code cites `path:line` on the commit you read.
- Anything you could not verify is marked **unverified**.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

End your final message with the line `DONE spec-risk-flag-state-mapping`.
