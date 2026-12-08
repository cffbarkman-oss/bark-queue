# fold-12-astra-round4: fix the must-fix review findings on bark-recon PR #12 so Charlie can fold it

Repo: bark-recon · branch: `frontier/round4-astra-2026-12` (the PR's own head; the runner checks it out) · model: Fable 5.2 high · risk: CRITICAL
Commit subject: `fix(review-fold-12-astra-round4): <summary>` (one commit per finding group).

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

Owner pick I8: fold #11/#12. The fresh reviews (`rev-12a-astra-money-review`, `rev-12b-astra-onchain-review`, `rev-12c-astra-docs-scripts-review`) list the findings. Their reports are at `/home/bark/code/bark-queue/reports/<date>/<review id>.md` (find them with `ls /home/bark/code/bark-queue/reports/*/rev-1*`).

## Steps

1. Read the review reports. Make a list of every row marked "must fix before fold: yes" plus every red gate on the PR head.
2. Fix them on this branch, smallest correct change each. Add or strengthen tests for each fix. Stay inside the packages and docs #12 already changes; anything else is a Needs-Charlie item.
3. Protected paths: each changed protected region/whole path gets a new `self` row in `docs/audit/protected-changes.md` in the same commit (`scripts/register-self-row.mjs`). Never edit existing rows.
4. Regenerate generated documents **with their generators only** (`node scripts/index.mjs --write`, `node scripts/review-surface.mjs --write`, `node scripts/frontier-todos.mjs --write`, `node scripts/test-todos.mjs --write`, `node scripts/handoff-index.mjs --write`, `node scripts/counts.mjs --write` where they exist; check `--help`). Never hand-edit them.
5. Do **not** rebase, merge the trunk in, force-push or rewrite history: only add commits. If the branch conflicts with the trunk, say so in the PR text; Charlie decides the fold order.
6. Findings you cannot fix inside this PR's scope, or that need an owner decision, go under "Needs Charlie's decision" in your final answer, not into code.

## Reviewer note (for the fresh-session review of this item)

The PR's earlier content was already reviewed by rev-12a-astra-money-review, rev-12b-astra-onchain-review, rev-12c-astra-docs-scripts-review. Review **only the commits this item added** (`git log --oneline origin/frontier/round3b-2026-12..HEAD` and compare to the PR head before this item: `git rev-parse frontier/round4-astra-2026-12@{1}` or the reports' SHA) and check that every must-fix row is resolved or correctly escalated. Do not re-review the whole PR.

## DONE when

`npm run build`, `npm run typecheck`, the targeted tests for each fix, `node scripts/check-protected.mjs` and `npm run check` pass on the branch head (except the known red gates: Known pre-existing red gates on the trunk: the CI-schema runner pin (`scripts/ci-workflow-schema.mjs` expects `ubuntu-latest`; fixed by `ci-02`) and the handoff index (fixed by `ci-01`, PR #32). If `npm run check` fails only on those, say so in the PR text; do not fix them here.), and `git status --porcelain` is empty.

## Evidence for the commit message / PR text

- The finding IDs closed (and any left open, with why).
- What changed, file by file, and the commands above with their results.
- "Same-model review only; not an audit; nothing here is cleared for real funds."
