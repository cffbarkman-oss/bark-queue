# spec-appeals-operations: Spec: appeal and correction operations (6 Dec #12): reviewer roster, routes, audit

Repo: BLOOM · base: `main` · model: Opus 5.5 high · docs only
Commit subject: `docs(spec-appeals-operations): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec sections, both 8 Dec sections and the "8 Dec 2026 evening" section first; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet transactions, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`. Do not change any fee amount, rate or split (7 Dec 17:22, F-all). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

6 Dec #12: listing moderation gets one free independent appeal plus material-error correction. `/home/bark/code/bark-queue/reports/2026-12-08/res-launchpad-readiness-gaps.md` (G2/G3) found the domain logic in bark-recon (`packages/market/src/listing-workflow.ts`, community appeals) but no reviewer roster or assignment port, no correction HTTP route and no abuse-hold adjudication path.

## What to write

`docs/bark/engineering/appeals/SPEC.md`:
1. Reviewer roster and assignment: named humans, conflict checks (a reviewer never reviews their own decision), what happens when no independent reviewer is available (the appeal waits and the user is told; it is never auto-denied).
2. The correction route, its grant model and its audit record; how a superseded record stays visible.
3. Abuse holds: who adjudicates, the time limits, the user-facing wording.
4. B11 (8 Dec evening): one reviewer-verified item allows a protective action (hide a link, add a warning); a lasting penalty needs two independent items and stays appealable. Show how the appeal path applies to each.
5. The one-free-appeal invariants written as testable requirements, citing the bark-recon code they map to.

## Constraints

- BLOOM gets docs only until the import (8 Dec 11:27). Change nothing outside the areas: `docs/bark/engineering/appeals/`.
- Code that this spec implies is built later in bark-recon (or in BLOOM after the import); do not write code here.
- Run BLOOM's checks that apply to docs (`python3 scripts/check-static.py` if present, `git diff --check`).
- Plain English, short sentences. Every requirement says which owner decision it rests on, or is marked "new: needs Charlie" and listed at the end under "Questions for Charlie" with three options and a recommendation.

## Evidence for the commit message / PR text

- What changed, file by file, and the checks you ran with their results.
- Every claim about code cites `path:line` on the commit you read.
- Anything you could not verify is marked **unverified**.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

End your final message with the line `DONE spec-appeals-operations`.
