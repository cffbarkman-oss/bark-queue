# f2-02-evidence-resolution: F2 inventory: resolve and hash evidence files before a native case can count as admitted

Repo: bark-recon · base: `frontier/round3b-2026-12` (trunk) · model: Opus 5.5 high · code/docs
Commit subject: `fix(review-f2-02-evidence-resolution): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec sections, both 8 Dec sections and the "8 Dec 2026 evening" section first; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet transactions, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`. Do not change any fee amount, rate or split (7 Dec 17:22, F-all). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

`/home/bark/code/bark-queue/reports/2026-12-08/rev-12c-astra-docs-scripts-review.md` (finding 310, medium): in `scripts/frontier/f2-inventory.recorded.mjs` a native case counts as "admitted" when a hand-written register entry has five strings shaped like SHA-256. No evidence file is resolved or hashed, and no test reaches the admit path. The register is empty today, so this must land before the first entry. The file arrives with #12; this item runs after fold-12b.

## What to change

1. Resolve each evidence path in a register entry inside the repository, refuse paths that leave it, hash the file and compare with the recorded digest; a missing or different file refuses admission with a clear reason.
2. Tests: one admit with real fixture files, and refusals for a missing file, a wrong digest, a path outside the repo and a malformed entry.
3. Keep the register empty; change no gate threshold.

## Constraints

- Change nothing outside the areas: `scripts/frontier/f2-inventory.recorded.mjs,scripts/frontier/corpus-lane.recorded.test.mjs`. Never weaken, skip or delete a gate or a required check; never re-baseline a register.
- Run `npm run check` plus the targeted tests you touched, and report the results.

## Evidence for the commit message / PR text

- What changed, file by file, and the checks you ran with their results.
- Every claim about code cites `path:line` on the commit you read.
- Anything you could not verify is marked **unverified**.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

End your final message with the line `DONE f2-02-evidence-resolution`.
