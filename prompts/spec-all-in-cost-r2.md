# spec-all-in-cost-r2: continuation of `spec-all-in-cost-disclosure`

Continuation of BLOOM PR #67 on Opus 5.5 (the Haiku run ended with 2 blocking findings after two fix rounds). Read the review comments on PR #67 (`gh pr view 67 -R cffbarkman-oss/BLOOM --comments`) for the open findings. The runner skips the implement step; a fresh review runs first and fix rounds follow. Do not change any fee amount, rate or split (zero-fee rules F1–F10, 8 Dec).

---

# ORIGINAL ITEM PROMPT (spec-all-in-cost-disclosure)

# spec-all-in-cost-disclosure

Repo: BLOOM · base: `main` · model: standard (Qwen4 Max) · review: Gemini Argon plus Opus 5.5 high (fee-adjacent)
Commit subject: `docs(spec-all-in-cost-disclosure): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

`/home/bark/code/bark-queue/reports/2026-12-08/research-11-competitor-api-docs-survey.md` F5/F6/F8 and VISION's consent principle (show action, asset, recipient, total potential debit, costs, minimum receipt, expiry, cancellation/recovery before consent). Owner F2: venue, LP and network fees are disclosed, not zeroed; F5: an unreported venue fee shows "unknown", never 0 bps; F1 B: Bark's own fee is 0% by default.

## Deliverable: `docs/bark/engineering/cost-disclosure/SPEC.md`

Itemized consent-screen rows per action (launch, buy, sell, claim, migrate), the source of each number, the unknown/unavailable/observed states, the pump fee schedule marked "unverified, observed 2026-12-08", preset caps (slippage ≤ 10,000 bps, owner N7), and how backend-01's fee configuration feeds it. Spec only; no code.

## Repository rules (BLOOM)

- BLOOM trunk is `main`. Until the bark-recon import lands, BLOOM only gets import-planning and docs under `docs/bark/` (owner 8 Dec 11:27). Change only the files listed below.
- Do not modify bark-recon; read it with `git -C /home/bark/code/bark-recon show origin/frontier/round3b-2026-12:<path>` (or the branch named in this prompt).
- Plain, short English. Mark every unverified statement as unverified with its source and date. Missing evidence never reads as safety.
- Commit subject: `docs(<id>): <summary>`. One commit is fine.

## DONE when

Every row cites its source and `git status --porcelain` is empty.
