# rev-fable-fold-11b: continuation of `fold-11b-sol-trunk-merge`

This is the extra **Fable 5.2** review that owner decision P4 (9 Dec 2026) requires for money, wallet, on-chain and authority items that were reviewed Opus + Opus during the Fable fallback. The implementation is finished on PR #11; the runner skips the implement step and starts with your review.
Owner decisions already taken (do not raise them again as owner questions): P1 (9 Dec) allowed the one generator-only `docs/claims.md` commit `f19e4463`; A2–A8 and B11 (8 Dec evening). The one red trunk line `whole:packages/execution/` (digest 49e2780e…) is known and is cleared by #52; it is not blocking here unless this branch adds another protected-regions line (P12).

---

# ORIGINAL ITEM PROMPT (fold-11b-sol-trunk-merge)

# fold-11b-sol-trunk-merge: merge the trunk into bark-recon PR #11 (Sol round 4) and resolve the conflicts, so Charlie can merge it

Repo: bark-recon · branch: `frontier/round4-sol-2026-12` (the PR's own head; the runner checks it out) · model: Fable 5.2 high (Opus 5.5 high while the Fable limit lasts) · risk: **CRITICAL** (price and direction decoders conflict)
Commit subjects: the merge commit keeps git's default subject (`Merge remote-tracking branch 'origin/frontier/round3b-2026-12' into frontier/round4-sol-2026-12`); every other commit is `fix(review-fold-11b-sol-trunk-merge): <summary>`.
Depends on: `gate-r1-merge-aware-provenance` (PR #46 merged), so register rows that arrive through a merge commit are accepted.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec section, both 8 Dec sections and the "8 Dec 2026 evening" section first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

Owner picks A4 and A5 (8 Dec 23:10): #11 reaches the trunk by a fold item that merges the trunk into the branch, resolves the conflicts, records the merged digests and regenerates the registers. Charlie then merges with "Create a merge commit". History is kept: **no rebase, no force-push, no squash.** About fifteen queue items wait for this.

Read first: `/home/bark/code/bark-queue/reviews/fold-11-sol-round4.round0.md` (the high finding and "Needs Charlie's decision" item 1) and `/home/bark/code/bark-queue/reports/2026-12-08/rev-11-sol-round4-review.md`.

## Steps

1. `git fetch origin` and `git merge --no-ff origin/frontier/round3b-2026-12` on this branch. Resolve every conflict by hand. List the conflicted files in the PR text.
2. **PumpSwap direction (the hidden trap; partly outside the conflict hunks, so it auto-merges wrongly).** #11 turns the event's `layout` field into layout evidence (`"sell" | "buy" | "extended-unknown"`) and adds a separate `side` field. Trunk code still reads direction from `event.layout === "sell"`. After the merge, change **every** trunk read of `event.layout === "sell"` / `"buy"` in `packages/pumpswap/src/decode-transaction.ts` and `packages/pumpswap/src/markers.ts` (grep the whole package and `packages/indexer/`, `packages/projection/`) to `event.side`. Add synthetic tests for an `extended-unknown` **sell** on a SOL-base pool and on a token-base pool that check side and price amounts. Typecheck does not catch this.
3. `package.json`: keep both sides' script lists (the trunk's packages plus `docs/oracles/staged` and `scripts/oracle-diff.synthetic.test.mjs` from #11).
4. Protected paths: for each protected region or whole path whose merged content differs from both parents' recorded digests, add one `self` row to `docs/audit/protected-changes.md` **in the merge commit itself** (compute it with `scripts/register-self-row.mjs`; never edit existing rows; keep both sides' rows). `node scripts/check-protected.mjs` must report nothing beyond the trunk's known line.
5. Regenerate the generated documents **with their generators only** (A5 allows this here): `node scripts/index.mjs --write`, `node scripts/review-surface.mjs --write`, `node scripts/frontier-todos.mjs --write`, `node scripts/test-todos.mjs --write`, `node scripts/handoff-index.mjs --write`, `node scripts/counts.mjs --write`, `node scripts/privacy-data-map.mjs` (check `--help` for the write flag). Never hand-edit them.
6. Re-check rev11-002 (SOL-base orientation) against the merged head: trunk `5ba333e1` appears to address it. Say in the PR text whether it is closed.
7. In `docs/audit/R4-FINDINGS.json`, the 20 rows with `owner: "astra"` name a dropped lane. If the file's schema allows it without breaking a gate, rename the value to the lane name the file itself uses for Sol round 4; if a gate pins it, leave it and say so.
8. Run all gates one by one (`npm run check` stops at the first red one) and list every red gate with its first error line.
9. Push with a plain `git push` (the runner does it). Never force-push.

## Not in scope

- No fee amount, rate or split change. No new feature. rev11-004 (unknown layouts pause the venue) is the separate item `decoders-01-layout-drift-signal`.
- Findings that need an owner decision go under "Needs Charlie's decision" in your final answer, each with a recommended option.

## Reviewer note (for the fresh-session reviews of this item)

Review the merge commit's conflict resolution (`git show --remerge-diff <merge>` or `git diff <merge>^1 <merge>` against `git diff <merge>^2 <merge>`) and the commits after it. Check step 2 by grep on the merged tree, and by mutating one `event.side` read back to `event.layout` and confirming a test fails. Do not re-review #11's earlier content.

## DONE when

`npm run build`, `npm run typecheck`, `npm test` (unit), the PumpSwap and pump.fun tests, `node scripts/check-protected.mjs` and every gate pass on the branch head, except: Known red gate on the trunk: `protected-regions` reports one line (`whole:packages/execution/`, digest unrecorded) once #46 is merged, and 22 lines before. The execution-003 fix (`exec-01`) clears it. Compare with the trunk and list only differences; do not fix trunk reds here. `git status --porcelain` is empty, and GitHub shows the PR as mergeable (no conflicts).

## Evidence for the commit message / PR text

- The finding IDs closed (and any left open, with why).
- What changed, file by file, and the commands above with their results.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

End your final message with the line `DONE fold-11b-sol-trunk-merge`.
