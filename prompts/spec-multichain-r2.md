# spec-multichain-r2: continuation of `spec-multichain-chain-identity`

Continuation of BLOOM PR #79 (two fix rounds ended with 2 blocking findings). Read the review comments on PR #79 (`gh pr view 79 -R cffbarkman-oss/BLOOM --comments`) for the open findings. The runner skips the implement step; a fresh review runs first and fix rounds follow.

---

# ORIGINAL ITEM PROMPT (spec-multichain-chain-identity)

# spec-multichain-chain-identity: Spec: chain identity and {chain,address} keying for Base and BNB (picks B5-B8)

Repo: BLOOM · base: `main` · model: Opus 5.5 high · docs only
Commit subject: `docs(spec-multichain-chain-identity): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec sections, both 8 Dec sections and the "8 Dec 2026 evening" section first; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet transactions, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`. Do not change any fee amount, rate or split (7 Dec 17:22, F-all). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

8 Dec evening B5-B8: Base and BNB first trade and read through existing venues with fees disclosed; one pinned library (viem) in a separate package once that code starts after the import; the no-dependency rule stays for Solana and the money core. `/home/bark/code/bark-queue/reports/2026-12-08/res-base-bnb-survey.md` (F1, F7) found that bark-recon's venue, project and projection types key assets by a bare Solana address, so every EVM adapter first needs a chain discriminator.

## What to write

`docs/bark/engineering/multichain/CHAIN-IDENTITY.md`:
1. The identity model: chain id, address format per chain, checksum rules, how a token on two chains is two assets.
2. A migration plan for bark-recon's types (`packages/venues/src/types.ts`, `packages/project/src/types.ts`, `packages/projection/src/accounts.ts`; cite `path:line` on trunk `frontier/round3b-2026-12`, read-only in `/home/bark/code/bark-recon`) that keeps every Solana adapter and test unchanged in behaviour.
3. Where the EVM package sits (B8), what it may import, and how the money core stays dependency-free.
4. Finality, reorg and "unknown" states per chain, so an EVM read never reads as final before it is.
5. Acceptance criteria and a proposed sequence of implementation items (after the import). No fee code.

## Constraints

- BLOOM gets docs only until the import (8 Dec 11:27). Change nothing outside the areas: `docs/bark/engineering/multichain/`.
- Code that this spec implies is built later in bark-recon (or in BLOOM after the import); do not write code here.
- Run BLOOM's checks that apply to docs (`python3 scripts/check-static.py` if present, `git diff --check`).
- Plain English, short sentences. Every requirement says which owner decision it rests on, or is marked "new: needs Charlie" and listed at the end under "Questions for Charlie" with three options and a recommendation.

## Evidence for the commit message / PR text

- What changed, file by file, and the checks you ran with their results.
- Every claim about code cites `path:line` on the commit you read.
- Anything you could not verify is marked **unverified**.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

End your final message with the line `DONE spec-multichain-chain-identity`.
