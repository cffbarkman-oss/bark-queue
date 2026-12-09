# licence-evidence-record: Import: reviewed licence evidence table for the retained excerpts (O7, B9)

Repo: BLOOM · base: `main` · model: Haiku 5.5 high · kind: docs PR
Commit subject: `docs(licence-evidence-record): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Why

`/home/bark/code/bark-queue/reports/2026-12-09/res-licence-evidence-gaps.md` section 1 holds, per retained excerpt, the path, upstream commit, licence URL, read date, hash match and status, plus the Wayback URL for the vanished pump repository. Legal (B9) and the O7 retained register need it as reviewed evidence in the repo. Touch no retained excerpt bytes.

## What to write

The section 1 table, re-checked: re-fetch each licence URL and upstream file, recompute the hash, update read dates, and mark any change since the report.

## Files you may change (exactly)

- `docs/bark/recon-import/LICENCE-EVIDENCE.md`

## Repository rules (BLOOM)

- BLOOM trunk is `main`. Until the bark-recon import lands, BLOOM only gets docs under `docs/bark/` (owner 8 Dec 11:27). Change only the files listed below.
- Read bark-recon with `git -C /home/bark/code/bark-recon show origin/frontier/round3b-2026-12:<path>`; never modify it.
- Plain, short English. Mark every unverified statement as unverified with its source and access date. Missing evidence never reads as safety; unknown is never shown as 0.
- Public sources only, fetched with `curl -sL` (no web-search tool), no sign-ups, no keys. Commit subject: `docs(<id>): <summary>`. Never amend or force-push.

## DONE when

The files above exist and answer every point, each fact cites its source with an access date, `git status --porcelain` is empty, and the PR text lists what stays unverified.
