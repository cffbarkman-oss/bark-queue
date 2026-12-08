# res-base-bnb-survey: Base and BNB qualification survey: launchpads, venues, data sources (owner H09: Solana first, then Base/BNB)

Repo: BLOOM · kind: research (report only) · model: standard (OpenCode)

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Question

What does Bark need to qualify Base and BNB as its own work (owner 7 Dec 17:22 H09; AstraSol is not on the critical path)? Survey public docs for the main launchpad/bonding-curve venues and DEXes on each chain, their licences (6 Dec #6: programme-specific licence clearance), data sources, and which bark-recon abstractions (`packages/venues/`, `packages/solana/`) are Solana-specific. Output a qualification plan outline and open questions; public documentation only, no sign-ups.

## Research rules

- Read-only: change no tracked file, commit nothing, open no PR. Your deliverable is the Markdown report at the path the runner gives you.
- Cite every claim with `path:line` (and branch or SHA) or a URL with its access date. Mark anything you could not verify as **unverified**.
- End with "Suggested next steps": proposed queue items (id, repo, areas, model tier, why). Proposals only; nothing is queued by you.
- Rate each defect: frequency 1-10 × severity 1-10; below 5 is "file-only" (owner rule 29 Oct).
