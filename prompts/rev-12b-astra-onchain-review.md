# rev-12b-astra-onchain-review: fresh review of bark-recon PR #12 (Astra round 4): on-chain, wallet and gate packages

Repo: bark-recon · kind: research (report only) · model: Fable 5.2 high · risk: CRITICAL money/on-chain review input for folding #12
Report: the path the runner gives you.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

PR #12 (`frontier/round4-astra-2026-12` → `frontier/round3b-2026-12`, 171 files, about +6k lines, no reviews yet) is on the critical path: about twenty queue items wait until it is folded (owner pick I8). This review is one of three that split it; `fold-12-astra-round4` fixes the blocking findings afterwards.

## Scope (only these paths of the #12 diff)

- `packages/frontier-solana/`
- `packages/frontier-e2e/`
- `packages/frontier-liquidity/`
- `packages/frontier-wallet/`
- `packages/frontier-localnet/`
- `packages/frontier-gates/`
- `packages/frontier-compliance/`

Read the diff with `git -C <your worktree> fetch -q origin frontier/round4-astra-2026-12` then `git diff origin/frontier/round3b-2026-12...origin/frontier/round4-astra-2026-12 -- <paths>`. You may `git checkout --detach origin/frontier/round4-astra-2026-12` in your own worktree, run `bash /home/bark/code/bark-queue/hooks/setup-bark-recon.sh <worktree>` if needed, and run targeted tests (`npm run build`, then `node --test` on the affected `dist/test` files). Commit nothing.

## What to check

1. Correctness of money arithmetic: integer/atomic units, rounding direction, conservation (nothing created or lost), overflow, exact fractions where the model needs them (6 Dec #1).
2. Every 0% fee path stays valid (owner F1 B, F3: `checkFee` treats 0 as valid) and an unknown venue fee never shows as 0 bps (F5). Report violations; do not propose fee-rate changes.
3. Authority, signing and recovery boundaries: AUD-006 "Outcome unknown. Don't retry." semantics (6 Dec #7), consent before any debit, no silent mock-as-live data, missing evidence never reads as safe.
4. Protected paths: every changed protected region/whole path has a matching `self` row in `docs/audit/protected-changes.md` added in the same commit (`node scripts/check-protected.mjs` on the PR head).
5. Tests: vacuous or tautological assertions, oracles that reuse the code under test, synthetic data presented as evidence.
6. Gates on the PR head: run `npm run check` once and list every red gate with the first error line.

## Research rules

- Read-only: change no tracked file, commit nothing, open no PR. Your deliverable is the Markdown report at the path the runner gives you.
- Cite every claim with `path:line` (and branch or SHA) or a URL with its access date. Mark anything you could not verify as **unverified**.
- End with "Suggested next steps": proposed queue items (id, repo, areas, model tier, why). Proposals only; nothing is queued by you.
- Rate each defect: frequency 1-10 × severity 1-10; below 5 is "file-only" (owner rule 29 Oct).

## Report format

- Findings table: `id | severity (critical/high/medium/low) | file:line on the PR head | issue | fix needed | must fix before fold? (yes/no)`. Use ids `rev12-w-NNN`.
- A short "fold verdict": can #12 be folded after the yes-rows are fixed, and which fixes need protected rows.
- Anything that needs Charlie (owner decision, waiver, gate change) in its own section.
