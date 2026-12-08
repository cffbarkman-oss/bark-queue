# gate-rows-append-only: Protected-changes register: rows may never be deleted or rewritten (append-only check)

Repo: bark-recon · base: `frontier/round3b-2026-12` (trunk) · model: Opus 5.5 high · code/docs
Commit subject: `fix(review-gate-rows-append-only): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec sections, both 8 Dec sections and the "8 Dec 2026 evening" section first; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet transactions, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`. Do not change any fee amount, rate or split (7 Dec 17:22, F-all). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

`/home/bark/code/bark-queue/reports/2026-12-08/rev-46-gate-r1-second-review.md` (F6): nothing stops a PR from deleting or editing an existing row in `docs/audit/protected-changes.md`, which would erase the provenance of a reviewed money-path change. CRITICAL gate work (G10: one gate family per PR). It runs after gate-39b, which changes the same script.

## What to change

1. In `scripts/check-protected.mjs`: compare the register on the PR head with the register at the merge base; every base row must still be present byte for byte and in the same order; only appended rows are allowed. Merge-aware like gates 39/40 (#46): a trunk update merge that brings in rows from the trunk is fine.
2. Synthetic tests: append ok; delete refused; edit refused; reorder refused; trunk-update merge ok; the BLOOM import shape (unrelated histories) ok.
3. No baseline reset, no exemption list.

## Constraints

- Change nothing outside the areas: `scripts/check-protected.mjs,scripts/check-protected.synthetic.test.mjs`. Never weaken, skip or delete a gate or a required check; never re-baseline a register.
- Run `npm run check` plus the targeted tests you touched, and report the results.

## Evidence for the commit message / PR text

- What changed, file by file, and the checks you ran with their results.
- Every claim about code cites `path:line` on the commit you read.
- Anything you could not verify is marked **unverified**.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

End your final message with the line `DONE gate-rows-append-only`.
