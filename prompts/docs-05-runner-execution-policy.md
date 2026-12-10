# docs-05-runner-execution-policy: CI docs: PR code runs on the netcup self-hosted runner; fork policy; no persisted credentials

Repo: bark-recon · base: `frontier/round3b-2026-12` (trunk) · model: Opus 5.5 high · code/docs
Commit subject: `docs(docs-05-runner-execution-policy): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec sections, both 8 Dec sections and the "8 Dec 2026 evening" section first; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet transactions, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`. Do not change any fee amount, rate or split (7 Dec 17:22, F-all). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

`/home/bark/code/bark-queue/reports/2026-12-08/research-07-ci-gate-inventory.md` (finding 9): `docs/ci.md` does not say that PR code (build, tests, in-place `selftest` mutations) runs on the self-hosted runner on netcup, what the fork-PR policy is, or that credentials are not persisted.

## What to write

A dated section in `docs/ci.md`: which jobs run on the self-hosted runner (read `.github/workflows/*.yml`), what PR code can reach there, the fork-PR setting as far as the repository files show it (mark the GitHub setting itself **unverified** if you cannot read it), and how credentials are handled (no secrets in the workflow env unless the workflow says so). Documentation only; change no workflow.

## Constraints

- Change nothing outside the areas: `docs/ci.md`. Never weaken, skip or delete a gate or a required check; never re-baseline a register.
- Run `npm run check` plus the targeted tests you touched, and report the results.

## Evidence for the commit message / PR text

- What changed, file by file, and the checks you ran with their results.
- Every claim about code cites `path:line` on the commit you read.
- Anything you could not verify is marked **unverified**.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

End your final message with the line `DONE docs-05-runner-execution-policy`.
