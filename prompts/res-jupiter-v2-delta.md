# res-jupiter-v2-delta: Jupiter Swap/Trigger V2: dated delta against Bark's October venue records

Repo: BLOOM · kind: research (report only) · model: standard (OpenCode)

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Question

What changed in Jupiter Swap V2 and Trigger V2 since BLOOM's October venue records (endpoints, fee schedule including the 50 bps <24 h tokens rule, custody model, integrator fees, USD-only triggers), and which Bark specs now cite stale facts? Start from `/home/bark/code/bark-queue/reports/2026-12-08/research-11-competitor-api-docs-survey.md` F1/F2/F3/F9 and search BLOOM `docs/` for Jupiter references (`git -C /home/bark/code/BLOOM grep -n -i jupiter origin/main -- docs`). Public docs only, with access dates; no sign-ups, no keys.

## Research rules

- Read-only: change no tracked file, commit nothing, open no PR. Your deliverable is the Markdown report at the path the runner gives you.
- Cite every claim with `path:line` (and branch or SHA) or a URL with its access date. Mark anything you could not verify as **unverified**.
- End with "Suggested next steps": proposed queue items (id, repo, areas, model tier, why). Proposals only; nothing is queued by you.
- Rate each defect: frequency 1-10 × severity 1-10; below 5 is "file-only" (owner rule 29 Oct).
