# legal-02-question-pack: One dated legal question pack: subscriptions, VAT, AI-as-advice, sponsored slot, BNB/Base licences, data terms (B9, C7)

Repo: BLOOM · base: `main` · model: Haiku 5.5 high · kind: docs PR
Commit subject: `docs(legal-02-question-pack): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Why

Owner B9: Charlie sends legal questions to the existing legal team; C7 approved collecting them now. Three reports each list questions; merge them into one pack, de-duplicated, with no answers written in.

Sources: `/home/bark/code/bark-queue/reports/2026-12-09/res-revenue-model-options.md` §2 "Legal/licence" bullets and §6; `/home/bark/code/bark-queue/reports/2026-12-09/res-bnb-licence-artefacts.md` §8; `/home/bark/code/bark-queue/reports/2026-12-09/res-evm-free-data-qualification.md` (data terms findings E2/E6/E7/E13); `/home/bark/code/bark-queue/reports/2026-12-09/res-base-venue-dossiers.md` (licence rows). Check BLOOM `docs/bark/recon-import/LEGAL-BRIEF.md` on `main` and do not repeat its twelve questions; reference them.

## What to write

Numbered questions grouped by topic, each with: the exact clause or fact it rests on (quoted, with URL and access date), why Bark needs the answer, what it gates (private alpha, public launch, a venue, a data source), and the options Bark is considering. Plain English, one question per number.

## Files you may change (exactly)

- `docs/bark/legal/QUESTION-PACK-2026-12-09.md`

## Repository rules (BLOOM)

- BLOOM trunk is `main`. Until the bark-recon import lands, BLOOM only gets docs under `docs/bark/` (owner 8 Dec 11:27). Change only the files listed below.
- Read bark-recon with `git -C /home/bark/code/bark-recon show origin/frontier/round3b-2026-12:<path>`; never modify it.
- Plain, short English. Mark every unverified statement as unverified with its source and access date. Missing evidence never reads as safety; unknown is never shown as 0.
- Public sources only, fetched with `curl -sL` (no web-search tool), no sign-ups, no keys. Commit subject: `docs(<id>): <summary>`. Never amend or force-push.

## DONE when

The files above exist and answer every point, each fact cites its source with an access date, `git status --porcelain` is empty, and the PR text lists what stays unverified.
