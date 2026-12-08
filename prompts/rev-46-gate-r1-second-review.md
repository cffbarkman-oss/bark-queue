# rev-46-gate-r1-second-review: second, independent review of bark-recon PR #46 (merge-aware history gates 39 and 40)

Repo: bark-recon · kind: research (report only) · model: Opus 5.5 high · risk: CRITICAL gate change (owner picks I3, G10): two reviewers are required
Report: the path the runner gives you.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

PR #46 (`queue/gate-r1-merge-aware-provenance-2026-12-08` → `frontier/round3b-2026-12`) makes the protected-change gate (39) and the fixed-finding provenance gate (40) accept rows that arrive through merge commits. It guards every money and on-chain path, and the bark-recon → BLOOM import depends on it. It was implemented and reviewed by Fable. Critical work needs a second reviewer from a different model (6 Dec #17 B). You are that reviewer. Do not read the first review (`/home/bark/code/bark-queue/reviews/gate-r1-merge-aware-provenance.round0.md`) until your own findings are written down; then compare and note agreements and differences.

## Scope

The one commit of the PR: `git fetch -q origin queue/gate-r1-merge-aware-provenance-2026-12-08` then `git diff origin/frontier/round3b-2026-12...origin/queue/gate-r1-merge-aware-provenance-2026-12-08`. The item prompt is `/home/bark/code/bark-queue/prompts/gate-r1-merge-aware-provenance.md`.

## What to check

1. Soundness: construct, in throwaway clones outside the worktree, histories that should fail and confirm they do: an edit to a protected path with no row; a row added in a later commit than its edit; a merge commit that itself changes protected content without a row; a row whose digest matches no tree in history; a branch that copies an unrecorded edit from the trunk. List every shape that passes although an unrecorded change is in history.
2. Completeness: linear, squash, rebase-merge, two-parent merge, and the import shape (BLOOM `origin/main` as first parent, bark-recon as second, `--allow-unrelated-histories`) all pass when every row is honest.
3. The gate cannot be satisfied by rewriting or deleting existing rows, by editing `docs/audit/protected-regions.json`, or by an environment variable.
4. Tests: mutate each new rule and confirm a test fails; report vacuous tests.
5. Current trunk state: simulate merging the PR onto the trunk tip and run `node scripts/check-protected.mjs`. The first review reports exactly one remaining line (`whole:packages/execution/` digest `49e2780e…` unrecorded, because #21 and #39 both changed that path and were merged with merge commits). Confirm or correct that, and say whether "merge #46 as is; the next change to `packages/execution/` records the new digest in its own commit; no re-baseline" is safe.

## Research rules

- Read-only: change no tracked file, commit nothing, open no PR, post no PR comment. Your deliverable is the Markdown report at the path the runner gives you.
- Cite every claim with `path:line` (and branch or SHA). Mark anything you could not verify as **unverified**.
- Rate each defect: frequency 1-10 × severity 1-10; below 5 is "file-only" (owner rule 29 Oct).
- Same-model or cross-model AI review is not an independent or human audit; say so in the report.

## Report format

- Verdict line first: `SECOND-REVIEW gate-r1 blocking=<n> high=<n> agrees-with-first-review=<yes/no/partly>`.
- Findings table: `severity | file:line | issue | fix needed`.
- "Needs Charlie's decision" in its own section, each with a recommended option.
