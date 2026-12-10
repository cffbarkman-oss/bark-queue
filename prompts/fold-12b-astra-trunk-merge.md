# fold-12b-astra-trunk-merge: merge the trunk into bark-recon PR #12 (Astra round 4), keep the trunk fee rule live, re-pin the programs, so Charlie can merge it

Repo: bark-recon · branch: `frontier/round4-astra-2026-12` (the PR's own head; the runner checks it out) · model: Fable 5.2 high (Opus 5.5 high while the Fable limit lasts) · risk: **CRITICAL** (fee path, ledger, on-chain programs)
Commit subjects: the merge commit keeps git's default subject; every other commit is `fix(review-fold-12b-astra-trunk-merge): <summary>`.
Depends on: `gate-r1-merge-aware-provenance` (#46 merged), `fold-11b-sol-trunk-merge` (#11 merged first, so this merge is the last one) and `gate-11b-commit-scope-areas` (the nine accepted commits, pick A3).

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec section, both 8 Dec sections and the "8 Dec 2026 evening" section first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

Owner picks A2, A4 and A5 (8 Dec 23:10). **No rebase, no force-push, no squash.** Read first:

- `/home/bark/code/bark-queue/reviews/fold-12-astra-round4.round0.md` (the nine conflicted files, "Needs Charlie's decision")
- `/home/bark/code/bark-queue/reports/2026-12-08/rev-12a-astra-money-review.md`, `rev-12b-…`, `rev-12c-…` and `rev-12d-programs-web-review.md`

## Steps

1. `git fetch origin` and `git merge --no-ff origin/frontier/round3b-2026-12`. Resolve every conflict by hand; the fold-12 review lists nine files (more may have appeared since #11 merged). List them in the PR text.
2. **Fee rounding (pick A2, money path): the trunk rule stays live.** Wherever the merge or #12 itself makes A66's notional rule (`notionalWaterfall`, round each part down, leftover to Bark's service row) the rule that prices a trade (`priceTerms` and `packages/launch/src/fees.ts#splitFee`), restore the trunk's rule as the live one. A66's rule stays in the code only as a non-default candidate that nothing selects, labelled in code and in `docs/frontier/` as "candidate rule, not approved (owner pick A2, 8 Dec 2026)". Prove it with a differential test: for a wide sample of inputs, every fee amount and every split on the merged head equals the trunk's (`origin/frontier/round3b-2026-12`) to the atomic unit. The 0% behaviour fixed by fold-12 (a 0% Bark rate is valid and charges no residual) must stay; if "equal to the trunk" and "0% is valid" conflict for any input, stop and put it under "Needs Charlie's decision".
3. **Programs (rev-12d):** rebuild and re-pin both paired settlement ELFs (`programs/bark-settlement/elf.localnet.sha256` and its pair): neither the PR's pins nor the trunk's match the merged source. Use the pinned toolchain only (`~/.cache/bark-agave/`, `docs/frontier/LOCALNET.md`); never hand-edit a pin. Add the missing tests of rev12d-w-001 (deposit bound to the sealed rights: each of the seven launch accounts substituted, a changed source balance, a non-empty position and fee reserve; refresh with a wrong position, wrong mint, balance under the floor; one localnet case). Test-only; change no program source for it. rev12d-w-003 (the seal-to-deposit window): document it in the controller's handoff and in `docs/frontier/` as an open limit; do not change the program.
3b. **Liquidity controller docs (owner picks O3-O5, 9 Dec 2026 00:16):** in `docs/frontier/liquidity-controller-and-lp-locks.md` (and the client docs it points to) state plainly: seal and deposit must be sent in one transaction until the creator-signed cancel lands (O3; queue item `prog-01-seal-deposit-cancel` follows this fold); the 25-hour delay and floor rounding are confirmed for the localnet fixture only, parameter versus constant is decided with the venue-exact qualification (O4); the lifetime fee cap is fixture-only and the requirement "no earned fee may be stranded" applies to any real use (O5). Documentation only; change no program code here.
4. Protected paths: for each protected region or whole path whose merged content differs from both parents' recorded digests, add one `self` row to `docs/audit/protected-changes.md` in the commit that produces that content (the merge commit for merge results; `scripts/register-self-row.mjs`). Never edit existing rows; keep both sides' rows.
5. Regenerate the generated documents and the two registers that pin this branch's commit hashes (`docs/frontier/STATUS.md`, `docs/handoff/INDEX.md`) **with their generators only** (A5): `index.mjs`, `review-surface.mjs`, `frontier-todos.mjs`, `test-todos.mjs`, `handoff-index.mjs`, `counts.mjs`, `privacy-data-map.mjs`, `frontier-status.mjs` (check `--help` for the write flag).
6. Drop the duplicate `requireAssumption("DECISION-Q03-EARNED-CLAIMS")` call in `packages/frontier-fees/src/guard.ts` only if `gates-01` has not already done it. Leave Q03's status in the owner register to `gates-01` (pick D3).
7. Run all gates one by one and list every red gate with its first error line. The commit-scope gate must be green for the nine accepted commits (pick A3) and for this item's own subjects.
8. Plain `git push` only (the runner does it).

## Not in scope

- No fee amount, rate or split may differ from the trunk (step 2). No program source change. No new feature.
- Anything that needs an owner decision goes under "Needs Charlie's decision" in your final answer, each with a recommended option.

## Reviewer note (for the two fresh-session reviews of this item)

Review the merge commit's conflict resolution and the commits after it, not #12's earlier content. Re-run the step 2 differential yourself with your own sample and your own copy of the trunk rule; mutate the live rule to A66's and confirm a test fails. Rebuild one ELF and compare its hash with the new pin.

## DONE when

`npm run build`, `npm run typecheck`, `npm test`, the fee, launch, ledger, wallet and liquidity suites, the localnet program tests (`npm run test:localnet`, pinned validator), `node scripts/check-protected.mjs` and every gate pass on the branch head, except: Known red gate on the trunk: `protected-regions` reports one line (`whole:packages/execution/`, digest unrecorded) once #46 is merged, and 22 lines before. The execution-003 fix (`exec-01`) clears it. Compare with the trunk and list only differences; do not fix trunk reds here. `git status --porcelain` is empty, and GitHub shows the PR as mergeable.

## Evidence for the commit message / PR text

- The finding IDs closed (and any left open, with why).
- What changed, file by file, and the commands above with their results.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

End your final message with the line `DONE fold-12b-astra-trunk-merge`.
