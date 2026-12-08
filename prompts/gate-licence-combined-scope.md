# gate-licence-combined-scope: Licence gate covers the whole combined tree after the import, fail-closed, with a retained-not-shipped register (owner pick O7)

Repo: bark-recon · base: `frontier/round3b-2026-12` (trunk) · model: Opus 5.5 high · code/docs
Commit subject: `fix(review-gate-licence-combined-scope): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec sections, both 8 Dec sections and the "8 Dec 2026 evening" section first; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet transactions, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`. Do not change any fee amount, rate or split (7 Dec 17:22, F-all). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

Owner pick O7 (9 Dec 2026 00:16): after the import the licence gate covers the whole combined tree and fails closed; retained research excerpts are listed by path and licence in a "retained, not shipped" register that only Charlie's merge changes; anything unknown fails. G10: gate changes are made in bark-recon before the import, one gate family per PR. Evidence: `/home/bark/code/bark-queue/reports/2026-12-08/res-import-licence-inventory.md` (finding 6, score 48): the gate and SBOM cover only recon's root, not BLOOM's nested npm roots (`phase-a`, `ae-pilot`), its Python pins or its 18 retained third-party texts (MIT, Apache-2.0, GPL-3.0, AGPL-3.0, two Meteora non-commercial licences).

## What to change

1. `scripts/licence-check.mjs` and `scripts/sbom.mjs`: discover every package manifest and lock file in the tree (all nested npm roots, Python requirement files), not only the root; each dependency needs an allowed licence or fails.
2. `docs/licences-retained.json` (new): the register of retained, not-shipped third-party material: path, licence, source URL, reason. A file that carries a licence text or notice and is neither a shipped dependency nor in the register fails the gate. An entry whose path does not exist is reported (it will be filled with BLOOM's paths in the import; keep the list empty or recon-only now and say so).
3. Synthetic tests: a nested npm root with an allowed licence passes; with an unknown licence fails; a GPL text outside the register fails; the same text listed in the register passes; a Python pin with no licence data fails closed; the BLOOM import shape (BLOOM's layout copied into a temp tree) is covered.
4. Update `docs/licences.md` and `docs/sbom.md`. Do not touch any retained excerpt or licence text, and do not change the allowlist of licences without a note for Charlie.

## Constraints

- Change nothing outside the areas: `scripts/licence-check.mjs,scripts/licence-s128.synthetic.test.mjs,scripts/sbom.mjs,scripts/sbom.test.mjs,docs/licences.md,docs/sbom.md,docs/licences-retained.json`. Never weaken, skip or delete a gate or a required check; never re-baseline a register.
- Run `npm run check` plus the targeted tests you touched, and report the results.

## Evidence for the commit message / PR text

- What changed, file by file, and the checks you ran with their results.
- Every claim about code cites `path:line` on the commit you read.
- Anything you could not verify is marked **unverified**.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

End your final message with the line `DONE gate-licence-combined-scope`.
