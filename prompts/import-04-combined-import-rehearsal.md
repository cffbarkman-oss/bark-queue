# import-04-combined-import-rehearsal: Rehearse the bark-recon to BLOOM import on throwaway clones and check every plan item

Repo: BLOOM · base: `main` · model: Opus 5.5 high · research (report only, no PR)

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec sections, both 8 Dec sections and the "8 Dec 2026 evening" section first; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet transactions, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`. Do not change any fee amount, rate or split (7 Dec 17:22, F-all). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

The import plan (BLOOM `docs/bark/recon-import/IMPORT-PLAN.md`, `GATE-INVENTORY.md`, `OPEN-FINDINGS.md`, `QUESTION-ANSWER-MAP.md`) and picks I1-I10 define the import. `/home/bark/code/bark-queue/reports/2026-12-08/research-10-bloom-import-readiness.md` proposed a full rehearsal before T3 proposes the trunk SHA (I10). #46 (merge-aware gates) is merged.

## What to do

In a scratch directory under `/tmp` (fresh clones of both repos, read-only towards GitHub; never push): build the import merge exactly as I1/I2 describe (root-level merge, BLOOM `main` first parent, `--allow-unrelated-histories`, merge commit), then run bark-recon's `npm run check` and BLOOM's three required checks on the result, and walk every checklist item of IMPORT-PLAN.md, recording pass, fail or unverified with the command output. Include the protected-regions and history gates on the merge and on one synthetic PR on top. Delete the scratch directory at the end. Report path: `/home/bark/code/bark-queue/reports/<today>/import-04-combined-import-rehearsal.md`.

## Report rules

- Write the report to the path given above. Start with a five-line summary, then findings rated frequency × severity (owner rule 29 Oct 2026: below 5 is file-only), then proposed follow-up queue items (id, repo, areas, model, why) and, separately, "Questions for Charlie" with three options and a recommendation each (only genuine decisions).
- Every claim about code cites `path:line` and the commit; every fact from the web cites the URL and the date you read it. Anything you could not verify is marked **unverified**.
- Read-only: change no repository file, open no PR, sign up for nothing, spend nothing, send no transaction. Public read-only HTTP reads are allowed (6 Dec #4); no API keys.

End your final message with the line `REPORT {id} <report path>`.
