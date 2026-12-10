# spec-alerts-first-party: Spec: first-party informational alerts (6 Dec #14) built on bark-recon's notify engine

Repo: BLOOM · base: `main` · model: Opus 5.5 high · docs only
Commit subject: `docs(spec-alerts-first-party): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec sections, both 8 Dec sections and the "8 Dec 2026 evening" section first; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet transactions, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`. Do not change any fee amount, rate or split (7 Dec 17:22, F-all). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

6 Dec #14 allows first-party informational alerts ("your transaction finalized", "your claim is available") and defers third-party wallet-following alerts, copy/sniper execution and perps. `/home/bark/code/bark-queue/reports/2026-12-08/res-launchpad-readiness-gaps.md` (gap G1/G9) found bark-recon's `packages/notify` engine (8 categories, in-app inbox, preferences, quiet hours, digest, dedupe) but no adapter from order state or claim availability into it.

## What to write

`docs/bark/engineering/alerts/SPEC.md`:
1. Scope: the exact list of first-party alert kinds for the launchpad (module A) and what is out of scope (6 Dec #14), with the reason for each.
2. Sources: which bark-recon state changes (order states incl. "Outcome unknown. Don't retry." from 6 Dec #7 and B2, claims, migration, support cases, moderation) produce which alert, citing `path:line` in bark-recon trunk `frontier/round3b-2026-12` (read it in `/home/bark/code/bark-recon`, read-only).
3. Honesty rules: an alert never claims finality it has not observed; unknown stays unknown; an alert grants no trading authority (VISION principles); B1: a triggered order alert says plainly that a stop is not protection and that the user must sign.
4. Delivery for the private alpha: in-app pull only unless Charlie decides otherwise; durability and dedupe requirements; quiet hours.
5. Testable acceptance criteria per alert kind, and the bark-recon files a later implementation item would touch (proposal only).

## Constraints

- BLOOM gets docs only until the import (8 Dec 11:27). Change nothing outside the areas: `docs/bark/engineering/alerts/`.
- Code that this spec implies is built later in bark-recon (or in BLOOM after the import); do not write code here.
- Run BLOOM's checks that apply to docs (`python3 scripts/check-static.py` if present, `git diff --check`).
- Plain English, short sentences. Every requirement says which owner decision it rests on, or is marked "new: needs Charlie" and listed at the end under "Questions for Charlie" with three options and a recommendation.

## Evidence for the commit message / PR text

- What changed, file by file, and the checks you ran with their results.
- Every claim about code cites `path:line` on the commit you read.
- Anything you could not verify is marked **unverified**.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

End your final message with the line `DONE spec-alerts-first-party`.
