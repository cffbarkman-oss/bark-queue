# prog-01-seal-deposit-cancel: Liquidity controller: creator-signed cancel while unfunded, closing the seal-to-deposit window (owner pick O3; CRITICAL)

Repo: bark-recon · base: `frontier/round3b-2026-12` (trunk) · model: Fable 5.2 high (falls back to Opus 5.5 high while Fable is out) · code/docs
Commit subject: `fix(review-prog-01-seal-deposit-cancel): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec sections, both 8 Dec sections and the "8 Dec 2026 evening" section first; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet transactions, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`. Do not change any fee amount, rate or split (7 Dec 17:22, F-all). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

Owner pick O3 (9 Dec 2026 00:16), finding rev12d-w-003 in `/home/bark/code/bark-queue/reports/2026-12-08/rev-12d-programs-web-review.md`: after a launch is sealed, anyone holding one unit of the fee mint can send it to the fee reserve (or the position vault); the deposit then refuses with error 7 for good, and in the SEALED state claim, replace, refresh and re-seal refuse with 5, with no cancel or close path. Principal stays in the source. O3: keep the deposit's empty-vault check and add a cancel signed by the creator (the state signer) while the launch is unfunded. Required before any devnet use. CRITICAL: on-chain program and authority work; two reviewers; Charlie's merge is the sign-off.

## What to change

1. In `programs/bark-liquidity-controller/`: a cancel instruction allowed only in the SEALED-and-unfunded state, only with the creator's signature, that returns the state to a terminal CANCELLED (or back to an editable) state and lets the creator recover any dust the state signer owns. Every account check of the existing instructions applies (owner, writable, size, program and ProgramData links, pinned token program, no duplicate accounts). Nobody else can cancel; a funded launch cannot be cancelled.
2. Tests (localnet, pinned toolchain only, `~/.cache/bark-agave/`, `docs/frontier/LOCALNET.md`): dust the fee reserve and the position vault between seal and deposit, then the deposit refuses and the creator's cancel succeeds; cancel by anyone else refuses; cancel after funding refuses; a replayed cancel refuses. Separately written test-only checks for the amounts (owner N8).
3. Rebuild and re-pin the program ELFs with the pinned toolchain only; never hand-edit a pin. Add the `self` row(s) to `docs/audit/protected-changes.md` in the commit that changes each protected region.
4. Update `docs/frontier/liquidity-controller-and-lp-locks.md`: the cancel path, and that the one-transaction rule for seal plus deposit is no longer needed for liveness (keep recommending it).
5. Do not change the 11/89 split, the 25-hour delay, the rounding or the fee cap (O4, O5), and change no fee amount, rate or split.

## Constraints

- Change nothing outside the areas: `programs/bark-liquidity-controller/,programs/bark-settlement/elf.localnet.sha256,packages/frontier-liquidity/,docs/frontier/liquidity-controller-and-lp-locks.md,docs/audit/protected-changes.md`. Never weaken, skip or delete a gate or a required check; never re-baseline a register.
- Run `npm run check` plus the targeted tests you touched, and report the results.

## Evidence for the commit message / PR text

- What changed, file by file, and the checks you ran with their results.
- Every claim about code cites `path:line` on the commit you read.
- Anything you could not verify is marked **unverified**.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

End your final message with the line `DONE prog-01-seal-deposit-cancel`.
