# gates-03-review-policy-wording: Frontier gates: replace the dropped cross-family reviewer wording (7 Dec 16:14, pick C) without closing any gate

Repo: bark-recon · base: `frontier/round3b-2026-12` (trunk) · model: Opus 5.5 high · code/docs
Commit subject: `docs(gates-03-review-policy-wording): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec sections, both 8 Dec sections and the "8 Dec 2026 evening" section first; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet transactions, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`. Do not change any fee amount, rate or split (7 Dec 17:22, F-all). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

7 Dec 16:14 dropped the cross-family reviewer requirement; 8 Dec evening section C replaces the wording with "two reviewers from different Claude models for critical work". `/home/bark/code/bark-queue/reports/2026-12-08/rev-12c-astra-docs-scripts-review.md` (finding 308) found the old wording in the frontier gate files that #12 brings to the trunk. This item runs after fold-12b merges #12.

## What to change

Replace every requirement text that asks for a cross-family (non-Claude) reviewer with the section C wording, in the files listed in the areas (and any `docs/frontier/*QUALIFICATION.json` that carries it: list those in the PR text and stop for a T3 note if they are outside the areas). Do not close, weaken or re-score any gate: review gates G1-G11 stay open (G7 of 8 Dec). Regenerate generated files only with their generators and show the `--check` results.

## Constraints

- Change nothing outside the areas: `scripts/frontier-gates.mjs,docs/frontier/gates.json,docs/frontier/GATES.md,docs/frontier/EMBEDDED-WALLET-PORT.md`. Never weaken, skip or delete a gate or a required check; never re-baseline a register.
- Run `npm run check` plus the targeted tests you touched, and report the results.

## Evidence for the commit message / PR text

- What changed, file by file, and the checks you ran with their results.
- Every claim about code cites `path:line` on the commit you read.
- Anything you could not verify is marked **unverified**.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

End your final message with the line `DONE gates-03-review-policy-wording`.
