# legal-01-mit-root-brief: Legal brief for the import: MIT at the root next to retained research excerpts (picks I6, B9)

Repo: BLOOM · base: `main` · model: Opus 5.5 high · docs only
Commit subject: `docs(legal-01-mit-root-brief): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec sections, both 8 Dec sections and the "8 Dec 2026 evening" section first; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet transactions, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`. Do not change any fee amount, rate or split (7 Dec 17:22, F-all). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

8 Dec I6: take bark-recon's root README.md, package.json and MIT LICENSE unchanged and ask the existing legal team now whether MIT at the root is fine next to BLOOM's retained research excerpts. B9: Charlie sends the twelve legal questions. `/home/bark/code/bark-queue/reports/2026-12-08/res-import-licence-inventory.md` lists 18 retained third-party texts (MIT, Apache-2.0, GPL-3.0, AGPL-3.0, two Meteora non-commercial licences) and the twelve questions in its section 6.

## What to write

1. `docs/bark/recon-import/LEGAL-BRIEF.md`: a brief Charlie can forward as is. One page of context (what Bark is, what is imported, what is retained and why, that nothing is public yet), then the twelve questions, each with the files and licences it concerns and what Bark proposes. Plain English; no legal conclusions of our own.
2. `docs/bark/recon-import/NOTICE-DRAFT.md`: proposed root `NOTICE` wording that lists retained third-party material and its licences. Draft only: do not create a root `NOTICE`, do not touch any licence text or excerpt.

## Constraints

- BLOOM gets docs only until the import (8 Dec 11:27). Change nothing outside the areas: `docs/bark/recon-import/LEGAL-BRIEF.md,docs/bark/recon-import/NOTICE-DRAFT.md`.
- Code that this spec implies is built later in bark-recon (or in BLOOM after the import); do not write code here.
- Run BLOOM's checks that apply to docs (`python3 scripts/check-static.py` if present, `git diff --check`).
- Plain English, short sentences. Every requirement says which owner decision it rests on, or is marked "new: needs Charlie" and listed at the end under "Questions for Charlie" with three options and a recommendation.

## Evidence for the commit message / PR text

- What changed, file by file, and the checks you ran with their results.
- Every claim about code cites `path:line` on the commit you read.
- Anything you could not verify is marked **unverified**.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

End your final message with the line `DONE legal-01-mit-root-brief`.
