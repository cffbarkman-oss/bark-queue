# docs-protected-merge-rule: Document the protected-merge rule of owner pick O1 (no parallel PRs on one protected folder; folds record the combined digest)

Repo: bark-recon · base: `frontier/round3b-2026-12` (trunk) · model: Opus 5.5 high · code/docs
Commit subject: `docs(docs-protected-merge-rule): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec sections, both 8 Dec sections and the "8 Dec 2026 evening" section first; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet transactions, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`. Do not change any fee amount, rate or split (7 Dec 17:22, F-all). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

Owner pick O1 (9 Dec 2026 00:16): the queue never runs two items on the same protected folder at once (`docs/audit/protected-changes.md` stays in every protected item's areas), fold items record the combined digest in their own merge commit, and by-hand protected PRs follow the same rule. No GitHub "require up to date" setting for now. Background: `/home/bark/code/bark-queue/reports/2026-12-08/rev-46-gate-r1-second-review.md` (F1, F2, D2).

## What to write

A short dated section in `docs/gates.md` (and a pointer from `docs/audit/README.md` if that file exists; if it does not, put the pointer in `docs/gates.md` only): what an unrecorded combined digest is, why two protected PRs merged in parallel cause it, the rule above, how a fold or update merge records the combined digest (`scripts/register-self-row.mjs`), and what to do if a red line appears anyway (the next change to that folder records the digest in its own commit, pick A1; never a baseline reset). Documentation only.

## Constraints

- Change nothing outside the areas: `docs/audit/README.md,docs/gates.md`. Never weaken, skip or delete a gate or a required check; never re-baseline a register.
- Run `npm run check` plus the targeted tests you touched, and report the results.

## Evidence for the commit message / PR text

- What changed, file by file, and the checks you ran with their results.
- Every claim about code cites `path:line` on the commit you read.
- Anything you could not verify is marked **unverified**.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

End your final message with the line `DONE docs-protected-merge-rule`.
