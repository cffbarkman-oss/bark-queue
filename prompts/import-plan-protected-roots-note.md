# import-plan-protected-roots-note: Import plan: no BLOOM paths under apps/, programs/, packages/ or docs/audit/ before the import

Repo: BLOOM · base: `main` · model: Opus 5.5 high · docs only
Commit subject: `docs(import-plan-protected-roots-note): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec sections, both 8 Dec sections and the "8 Dec 2026 evening" section first; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet transactions, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`. Do not change any fee amount, rate or split (7 Dec 17:22, F-all). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

`/home/bark/code/bark-queue/reports/2026-12-08/rev-46-gate-r1-second-review.md` (F8): the merge-aware history gate passes the BLOOM import only while BLOOM has no files under `apps/`, `programs/`, `packages/` or `docs/audit/`. A BLOOM file there would make the import fail by design.

## What to change

In `docs/bark/recon-import/IMPORT-PLAN.md` add a short, dated section: the rule, why (cite the report and the gate script `scripts/check-protected.mjs` in bark-recon by path), how to check it (`git ls-tree` command on BLOOM `main`), and that it ends when the import merges. Confirm with that command that BLOOM `main` has no such paths today and record the commit you checked.

## Constraints

- BLOOM gets docs only until the import (8 Dec 11:27). Change nothing outside the areas: `docs/bark/recon-import/IMPORT-PLAN.md`.
- Code that this spec implies is built later in bark-recon (or in BLOOM after the import); do not write code here.
- Run BLOOM's checks that apply to docs (`python3 scripts/check-static.py` if present, `git diff --check`).
- Plain English, short sentences. Every requirement says which owner decision it rests on, or is marked "new: needs Charlie" and listed at the end under "Questions for Charlie" with three options and a recommendation.

## Evidence for the commit message / PR text

- What changed, file by file, and the checks you ran with their results.
- Every claim about code cites `path:line` on the commit you read.
- Anything you could not verify is marked **unverified**.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

End your final message with the line `DONE import-plan-protected-roots-note`.
