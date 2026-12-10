# res-bnb-licence-register-r2: continuation of `res-bnb-licence-register` (BLOOM #87)

Repo: BLOOM · model: Opus 5.5 high (the Haiku run ended after two fix rounds with open findings) · docs only
Commit subject: `docs(res-bnb-licence-register-r2): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (afternoon picks K1–K10)"; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet sends, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

BLOOM PR #87 ended its two fix rounds with open findings. Read every review comment on it (`gh pr view 87 -R cffbarkman-oss/BLOOM --comments`) and fix every open blocking and high finding inside the item's file. The runner skips the implement step; a fresh review runs first and fix rounds follow. Rebase is not allowed: if the branch is behind `origin/main`, merge `origin/main` into it (a merge commit is fine for docs).

Fix every open blocking finding of the last review comment exactly as it describes; keep every unverified statement marked as unverified with source and access date.

---

# ORIGINAL ITEM PROMPT (res-bnb-licence-register)

# res-bnb-licence-register: Per-venue licence register for the BNB venues, from the 9 Dec licence report

Repo: BLOOM · base: `main` · model: Haiku 5.5 high · kind: docs PR
Commit subject: `docs(res-bnb-licence-register): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Why

`/home/bark/code/bark-queue/reports/2026-12-09/res-bnb-licence-artefacts.md` holds the evidence (§1-§5: SPDX counts, Sourcify match ids, bundle hashes, npm integrity, posture) but as a report outside the repo. Owner 6 Dec #6 and P7 need it as a reviewed register next to the Base one.

## What to write

Transcribe §1-§6 into a register with the same columns as `docs/bark/knowledge/licences/base-venues.md` if it exists on `main` (else: venue, contract, chain, source match id, per-file SPDX counts, licence URL + hash, bundle hash, status). Copy no code. Keep D14 (unverified testnet/TM1 contracts) as "unknown" with the reason.

## Files you may change (exactly)

- `docs/bark/knowledge/licences/bnb-venues.md`

## Repository rules (BLOOM)

- BLOOM trunk is `main`. Until the bark-recon import lands, BLOOM only gets docs under `docs/bark/` (owner 8 Dec 11:27). Change only the files listed below.
- Read bark-recon with `git -C /home/bark/code/bark-recon show origin/frontier/round3b-2026-12:<path>`; never modify it.
- Plain, short English. Mark every unverified statement as unverified with its source and access date. Missing evidence never reads as safety; unknown is never shown as 0.
- Public sources only, fetched with `curl -sL` (no web-search tool), no sign-ups, no keys. Commit subject: `docs(<id>): <summary>`. Never amend or force-push.

## DONE when

The files above exist and answer every point, each fact cites its source with an access date, `git status --porcelain` is empty, and the PR text lists what stays unverified.
