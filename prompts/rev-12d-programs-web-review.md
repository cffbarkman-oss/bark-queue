# rev-12d-programs-web-review: fresh review of bark-recon PR #12 (Astra round 4): `programs/` and `apps/web/`

Repo: bark-recon · kind: research (report only) · model: Fable 5.2 high · risk: CRITICAL on-chain review input for folding #12
Report: the path the runner gives you.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

The three reviews of PR #12 (rev-12a money, rev-12b on-chain packages, rev-12c docs and scripts) left two parts of its diff unassigned: the on-chain programs under `programs/` and the web app under `apps/web/` (finding rev-12b w-005, repeated as item 4 of the fold-12 review in `/home/bark/code/bark-queue/reviews/fold-12-astra-round4.round0.md`). #12 cannot be folded with unreviewed program code.

## Scope (only these paths of the #12 diff)

- `programs/` (every program the PR touches, including build scripts, `*.sha256` pins and localnet test scripts)
- `apps/web/`

Read the diff with `git fetch -q origin frontier/round4-astra-2026-12` then `git diff origin/frontier/round3b-2026-12...origin/frontier/round4-astra-2026-12 -- programs/ apps/web/`. The PR head now includes the six fold-12 fix commits; review the head as it is. You may `git checkout --detach origin/frontier/round4-astra-2026-12` in your own worktree, run `bash /home/bark/code/bark-queue/hooks/setup-bark-recon.sh <worktree>` if needed, and run targeted tests. Localnet program tests may run only with the pinned validator under `~/.cache/bark-agave/`; nothing may contact devnet or mainnet. Commit nothing.

## What to check

1. Programs: account validation (owner, signer, writable, PDA seeds and bumps), authority and upgrade-key handling, arithmetic (checked maths, atomic units, rounding direction, conservation), re-initialisation and close paths, CPI targets pinned to the expected program ids, and that every instruction a test calls is the one the client builders build.
2. The `elf.localnet.sha256` pins and build scripts: the pin matches a reproducible build, or the report says exactly why it could not be reproduced here.
3. 6 Dec #2 (controller per funded launch; protected rights fixed before the first deposit; the 11% timed / 89% controller-protected design) and Q11 a (fee-mint limit documented, fee asset policy undecided): report any place the code decides more than the owner did.
4. `apps/web/`: no signing, key or seed handling; synthetic data is labelled; missing evidence never renders as safe; unknown, unavailable and observed stay distinct states; no fee figure is shown as 0 when it is unknown (F5).
5. Protected paths: every changed protected whole path has a matching `self` row added in the same commit (`node scripts/check-protected.mjs` on the PR head; compare with the trunk's known output).
6. Tests: vacuous assertions, oracles that reuse the code under test, synthetic data presented as evidence.

## Research rules

- Read-only: change no tracked file, commit nothing, open no PR, post no PR comment. Your deliverable is the Markdown report at the path the runner gives you.
- Cite every claim with `path:line` (and branch or SHA). Mark anything you could not verify as **unverified**.
- Rate each defect: frequency 1-10 × severity 1-10; below 5 is "file-only" (owner rule 29 Oct).
- Same-model or cross-model AI review is not an independent or human audit; say so in the report.

## Report format

- Findings table: `id | severity (critical/high/medium/low) | file:line on the PR head | issue | fix needed | must fix before fold? (yes/no)`. Use ids `rev12d-w-NNN`.
- A short fold verdict for these two paths, and which fixes would need protected rows.
- "Needs Charlie's decision" in its own section, each with a recommended option.
- End with "Suggested next steps": proposed queue items (id, areas, model tier, why). Proposals only.
