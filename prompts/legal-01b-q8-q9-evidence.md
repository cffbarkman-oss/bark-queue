# legal-01b-q8-q9-evidence: Legal brief: reword questions 8 and 9 with the licence-evidence findings

Repo: BLOOM · base: `main` · model: Opus 5.5 high · kind: docs PR
Commit subject: `docs(legal-01b-q8-q9-evidence): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Why

`legal-01` merged (BLOOM #81). `/home/bark/code/bark-queue/reports/2026-12-09/res-licence-evidence-gaps.md` shows question 8 should describe a reconstruction, not a mirror (the upstream returns 404), and question 9 should give the per-group status: unknown / declared GPL / contradictory MIT vs CC-BY / Meteora ToS / GPL Solana docs.

## What to do

Edit only questions 8 and 9 of `docs/bark/recon-import/LEGAL-BRIEF.md` on `main` (and any summary line that restates them), citing `/home/bark/code/bark-queue/reports/2026-12-09/res-licence-evidence-gaps.md` sections. Do not change the other ten questions.

## Files you may change (exactly)

- `docs/bark/recon-import/LEGAL-BRIEF.md`

## Repository rules (BLOOM)

- BLOOM trunk is `main`. Until the bark-recon import lands, BLOOM only gets docs under `docs/bark/` (owner 8 Dec 11:27). Change only the files listed below.
- Read bark-recon with `git -C /home/bark/code/bark-recon show origin/frontier/round3b-2026-12:<path>`; never modify it.
- Plain, short English. Mark every unverified statement as unverified with its source and access date. Missing evidence never reads as safety; unknown is never shown as 0.
- Public sources only, fetched with `curl -sL` (no web-search tool), no sign-ups, no keys. Commit subject: `docs(<id>): <summary>`. Never amend or force-push.

## DONE when

The files above exist and answer every point, each fact cites its source with an access date, `git status --porcelain` is empty, and the PR text lists what stays unverified.
