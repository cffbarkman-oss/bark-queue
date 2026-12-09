# gate-39b-r2-merge-tree: continuation of `gate-39b-merge-resolution-drop`

Continuation of PR #51 after two fix rounds ended with one blocking finding: clean single-base merges after a rebase-merge (stacked PR flow) are still flagged as permanent drops. Run the `git merge-tree` check for every two-parent merge, not only criss-cross ones, and add a synthetic test for that shape. The runner skips the implement step; a fresh review runs first and fix rounds follow.
Owner decision P12 (9 Dec 2026) settled question C1: gate 39 stays fail-closed (no acknowledgement row, no baseline move). Do not raise it again as an owner question.

---

# ORIGINAL ITEM PROMPT (gate-39b-merge-resolution-drop)

# gate-39b-merge-resolution-drop: a merge whose conflict resolution throws away a recorded protected change must fail gate 39

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: Fable 5.2 high (Opus 5.5 high while the Fable limit lasts) · risk: **CRITICAL** (gate 39 guards every money and on-chain path)
Commit subject: `ci(gate-39b-merge-resolution-drop): <summary>`
Depends on: `gate-r1-merge-aware-provenance` (#46 merged).

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec section, both 8 Dec sections and the "8 Dec 2026 evening" section first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

The second review of #46 (`/home/bark/code/bark-queue/reports/2026-12-08/rev-46-gate-r1-second-review.md`, findings F3 and F4, decision D3) found one shape that the merge-aware gate now passes: a merge commit whose conflict resolution silently drops the merged branch's recorded protected change (the row stays, the content is gone or replaced by the other side's). Before #46 it failed only because every merge failed. The bark-recon → BLOOM import makes merge commits the normal path (owner picks I1–I3), so this must fail before the import (G10: one gate family per PR).

## Required behaviour

1. Reproduce F3 as a failing synthetic test first (throwaway repos, as the existing `scripts/check-protected.synthetic.test.mjs` cases do).
2. Fix the gate so that at a merge commit, every protected region or whole path has a digest that is recorded for that merge: either equal to a recorded parent digest the merge keeps, or recorded by a `self` row the merge commit itself adds. A merge that ends with content matching neither is an unrecorded change and fails with the path and both parents' digests.
3. Add the missing test for F4 (collecting `mergedOnto` at nested merge levels; mutant M14 in the report survives today).
4. Keep every existing test and every currently passing honest shape passing: linear, squash, rebase-merge, two-parent merge, a long-lived branch that records its own update merge, and the import shape with unrelated histories. Run the real history: all current `self` rows on the trunk must still resolve.
5. One sentence in the prose of `docs/audit/protected-changes.md` is out of date ("reachable first-parent history"). Do **not** edit that file here (it is protected and other items append to it); list it under "Left open".

## Files you may change (exactly)

- `scripts/check-protected.mjs`
- `scripts/register-self-row.mjs`
- `scripts/check-protected.synthetic.test.mjs`

## Repository constraints (bark-recon)

- Make no change to generated docs (`docs/package-index.md`, `README.md`, `docs/review/attack-surface.md`, `docs/frontier-todos.md`, `docs/privacy-data-map.md`), `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`. Do not add a `process.env` read or move a pinned line; if an inventory gate fails because of this change, stop and report it under "Needs Charlie's decision".
- No re-baseline, no bypass switch, no environment variable that weakens the gate.

## DONE when

```
npm run build
npm run typecheck
node --test scripts/check-protected.synthetic.test.mjs scripts/audit-status.test.mjs
node scripts/check-protected.mjs
node scripts/review-surface.mjs --check
node scripts/index.mjs --check
node scripts/privacy-data-map.mjs
```

pass, except: Known red gate on the trunk: `protected-regions` reports one line (`whole:packages/execution/`, digest unrecorded) once #46 is merged, and 22 lines before. The execution-003 fix (`exec-01`) clears it. Compare with the trunk and list only differences; do not fix trunk reds here. `git status --porcelain` is empty.

## Evidence for the commit message / PR text

- The finding IDs closed (and any left open, with why).
- What changed, file by file, and the commands above with their results.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

End your final message with the line `DONE gate-39b-merge-resolution-drop`.
