# res-launchpad-readiness-gaps: Launchpad backend readiness: gaps for alerts (Q14), appeals (Q07), private alpha (#21) and conduct enforcement (Q04)

Repo: BLOOM · kind: research (report only) · model: standard (OpenCode)

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Question

`/home/bark/code/bark-queue/reports/2026-12-08/research-06-backlog-grooming-proposal.md` names backend-02: for the first public product (VISION module A), which backend pieces exist in bark-recon (`git -C /home/bark/code/bark-recon ls-tree -r --name-only origin/frontier/round3b-2026-12 packages`) and which are missing for: first-party informational alerts (6 Dec #14), one free independent moderation appeal plus material-error correction (#12), private-alpha invite/waitlist measures (#21: note the measures are not written down in DECISIONS.md, owner D6 B), conduct-list enforcement with corroboration (#18), the support trail (module G). Output a gap table with proposed spec items; no code.

## Research rules

- Read-only: change no tracked file, commit nothing, open no PR. Your deliverable is the Markdown report at the path the runner gives you.
- Cite every claim with `path:line` (and branch or SHA) or a URL with its access date. Mark anything you could not verify as **unverified**.
- End with "Suggested next steps": proposed queue items (id, repo, areas, model tier, why). Proposals only; nothing is queued by you.
- Rate each defect: frequency 1-10 × severity 1-10; below 5 is "file-only" (owner rule 29 Oct).
