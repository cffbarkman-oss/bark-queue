# spec-support-trail-wiring: Spec: one support trail for funding, trades, migration and claims (module G)

Repo: BLOOM · base: `main` · model: Opus 5.5 high · docs only
Commit subject: `docs(spec-support-trail-wiring): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec sections, both 8 Dec sections and the "8 Dec 2026 evening" section first; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet transactions, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`. Do not change any fee amount, rate or split (7 Dec 17:22, F-all). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

VISION module G: one support trail for uncertain funding, trades, migration and claims. `/home/bark/code/bark-queue/reports/2026-12-08/res-launchpad-readiness-gaps.md` (G7) found bark-recon's `packages/support` (append-only case journal, 5 categories, 10 reference kinds, money-case resolution gate, routing/SLA/retention/export) but no end-to-end wiring from order, claim and reconciliation records into a case.

## What to write

`docs/bark/engineering/support/SPEC.md`:
1. The case lifecycle end to end: which record opens a case (an "Outcome unknown" attempt, a failed claim, a migration mismatch), which references it carries, how reconciliation evidence resolves it, who may close it.
2. Named-human coverage (6 Dec #9: no agent is the only backup; Charlie is the named human up to devnet, 7 Dec 16:44 #2). What an AI assistant may and may not do in a case (VISION: no key reconstruction, no impersonation, no mandate override).
3. B2 (8 Dec evening): the "wallet never answers" close flow as a support-visible state: proof it cannot land (validity window passed, checked at finality) and did not execute (no matching transaction in that window), then fresh consent.
4. Retention, export and deletion inputs the legal team must answer (6 Dec #10, Q05 open parts), listed as questions, not decided.
5. Dependency map to recovery-01 (held until the import, Q6/Q7) and acceptance criteria. No money-path design changes.

## Constraints

- BLOOM gets docs only until the import (8 Dec 11:27). Change nothing outside the areas: `docs/bark/engineering/support/`.
- Code that this spec implies is built later in bark-recon (or in BLOOM after the import); do not write code here.
- Run BLOOM's checks that apply to docs (`python3 scripts/check-static.py` if present, `git diff --check`).
- Plain English, short sentences. Every requirement says which owner decision it rests on, or is marked "new: needs Charlie" and listed at the end under "Questions for Charlie" with three options and a recommendation.

## Evidence for the commit message / PR text

- What changed, file by file, and the checks you ran with their results.
- Every claim about code cites `path:line` on the commit you read.
- Anything you could not verify is marked **unverified**.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

End your final message with the line `DONE spec-support-trail-wiring`.
