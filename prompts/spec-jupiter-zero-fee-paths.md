# spec-jupiter-zero-fee-paths: Spec: Jupiter zero-Bark-fee routing and venue-fee disclosure (pick B3)

Repo: BLOOM · base: `main` · model: Opus 5.5 high · docs only
Commit subject: `docs(spec-jupiter-zero-fee-paths): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec sections, both 8 Dec sections and the "8 Dec 2026 evening" section first; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet transactions, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`. Do not change any fee amount, rate or split (7 Dec 17:22, F-all). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

8 Dec evening B3: default to Jupiter's route with no platform fee (Router build); offer the Meta-Aggregator route only when the user receives more after its fee, with the fee shown. `/home/bark/code/bark-queue/reports/2026-12-08/res-jupiter-v2-delta.md` (D4, D5) found that only Router `/build` with `platformFeeBps` 0 gives 0 Jupiter and 0 Bark fee, that the Meta-Aggregator charges a platform fee (50 bps for tokens under 24 hours old) even without a Bark referral, and that an uninitialised referral token account falls back to the default fee.

## What to write

`docs/bark/backend/jupiter-zero-fee-paths.md`:
1. The two paths, their fee components, and the comparison rule "net amount received after every fee" that picks between them; worked examples with made-up round numbers, labelled synthetic.
2. Disclosure inputs for the consent screen (all-in cost, 8 Dec F1-F5; see the queued `spec-all-in-cost-disclosure`): venue, LP and network fees disclosed, never zeroed; an unreported fee shows "unknown".
3. Failure cases: referral account missing, quote expired, `requestId` missing; what the user sees.
4. Rate limits within the free tier (B4): pooled quotes, caching, backoff; no spend.
5. A clear statement that implementing this changes fee code and needs Charlie's merge as sign-off (F-all); no amount, rate or split is changed by this spec.
Cite Jupiter docs by URL and read date (curl of public pages is allowed; no keys).

## Constraints

- BLOOM gets docs only until the import (8 Dec 11:27). Change nothing outside the areas: `docs/bark/backend/jupiter-zero-fee-paths.md`.
- Code that this spec implies is built later in bark-recon (or in BLOOM after the import); do not write code here.
- Run BLOOM's checks that apply to docs (`python3 scripts/check-static.py` if present, `git diff --check`).
- Plain English, short sentences. Every requirement says which owner decision it rests on, or is marked "new: needs Charlie" and listed at the end under "Questions for Charlie" with three options and a recommendation.

## Evidence for the commit message / PR text

- What changed, file by file, and the checks you ran with their results.
- Every claim about code cites `path:line` on the commit you read.
- Anything you could not verify is marked **unverified**.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

End your final message with the line `DONE spec-jupiter-zero-fee-paths`.
