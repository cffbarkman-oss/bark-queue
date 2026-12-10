# spec-conduct-enforcement: Spec: launch conduct enforcement with corroboration (6 Dec #18, B11)

Repo: BLOOM · base: `main` · model: Opus 5.5 high · docs only
Commit subject: `docs(spec-conduct-enforcement): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec sections, both 8 Dec sections and the "8 Dec 2026 evening" section first; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet transactions, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`. Do not change any fee amount, rate or split (7 Dec 17:22, F-all). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

6 Dec #18 publishes the conduct list; 8 Dec evening B11 sets the evidence threshold. `/home/bark/code/bark-queue/reports/2026-12-08/res-launchpad-readiness-gaps.md` (G5/G6) found that enforcement against token and launch targets is stuck at `policy-pending (Q04)` in bark-recon (`packages/community/src/moderation-workspace.ts`) and that some listed grounds have no taxonomy entry.

## What to write

`docs/bark/engineering/conduct/SPEC.md`:
1. Map every item of the published list (phishing/wallet-draining links; impersonation and fake official announcements; undisclosed paid promotion or fabricated performance claims; threats, doxxing, targeted harassment; spam, coordinated raids, appeals abuse) to a ground, the evidence that proves it and the effect.
2. Corroboration states (reported, reviewer-verified, independently corroborated) and B11's rule: one reviewer-verified item for a protective action; two independent items for a lasting penalty, always appealable.
3. The invariant "speed, wallet size or buying early alone never counts as misconduct", as a testable requirement.
4. What the enforcement effect on a token or launch page is (warning, hidden link, delisting) and what the user and the creator see.
5. The bark-recon files a later item would change (proposal only), and which parts touch auth paths so the review escalates.

## Constraints

- BLOOM gets docs only until the import (8 Dec 11:27). Change nothing outside the areas: `docs/bark/engineering/conduct/`.
- Code that this spec implies is built later in bark-recon (or in BLOOM after the import); do not write code here.
- Run BLOOM's checks that apply to docs (`python3 scripts/check-static.py` if present, `git diff --check`).
- Plain English, short sentences. Every requirement says which owner decision it rests on, or is marked "new: needs Charlie" and listed at the end under "Questions for Charlie" with three options and a recommendation.

## Evidence for the commit message / PR text

- What changed, file by file, and the checks you ran with their results.
- Every claim about code cites `path:line` on the commit you read.
- Anything you could not verify is marked **unverified**.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

End your final message with the line `DONE spec-conduct-enforcement`.
