# spec-66-apply-b1-b2: Order-contract spec (#66): apply owner picks B1 (no custody) and B2 (wallet never answers)

Repo: BLOOM · base: `main` · model: Opus 5.5 high · docs only
Commit subject: `docs(spec-66-apply-b1-b2): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec sections, both 8 Dec sections and the "8 Dec 2026 evening" section first; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet transactions, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`. Do not change any fee amount, rate or split (7 Dec 17:22, F-all). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

BLOOM PR #66 (branch `docs/spec-order-contract-venue-adapters`, file `docs/bark/engineering/order-contract/SPEC.md`) was written before Charlie's 8 Dec evening picks. It still asks a custody question and leaves the "wallet never answers" case open. Both are now decided:
- **B1:** Bark never uses a venue mode that takes custody of a user's funds (for example Jupiter Trigger V2). Bark's keeper watches the condition and alerts; the order waits as "triggered" until the user signs or it expires. Bark says plainly that a stop is not protection. Unattended execution without custody would need its own decision.
- **B2:** a wallet that never answers: prove the transaction can no longer land (validity window passed, checked at finality) and did not execute (no matching transaction on the user's address in that window); only then may the user close the attempt and place a new order, with fresh consent (6 Dec #7).

## What to change

You are on the PR's own branch. Edit only `docs/bark/engineering/order-contract/`:
1. Replace the custody "owner decision ask" with the B1 rule and its consequences for every order family in the spec (the "triggered, waiting for signature" state, expiry, the wording that a stop is not protection).
2. Replace the open "wallet never answers" paragraph with the B2 flow as states and transitions, with the two proofs, what counts as evidence, and the user-facing wording.
3. Mark both as "decided: owner pick B1/B2, 8 Dec 2026 23:10" and remove them from any open-question list. Keep everything else byte for byte.

## Constraints

- BLOOM gets docs only until the import (8 Dec 11:27). Change nothing outside the areas: `docs/bark/engineering/order-contract/`.
- Code that this spec implies is built later in bark-recon (or in BLOOM after the import); do not write code here.
- Run BLOOM's checks that apply to docs (`python3 scripts/check-static.py` if present, `git diff --check`).
- Plain English, short sentences. Every requirement says which owner decision it rests on, or is marked "new: needs Charlie" and listed at the end under "Questions for Charlie" with three options and a recommendation.

## Evidence for the commit message / PR text

- What changed, file by file, and the checks you ran with their results.
- Every claim about code cites `path:line` on the commit you read.
- Anything you could not verify is marked **unverified**.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

End your final message with the line `DONE spec-66-apply-b1-b2`.
