# res-safety-data-coverage: Token-safety data coverage: GoPlus Solana beta, DEX Screener boosts, unknown/unavailable/observed mapping

Repo: BLOOM · kind: research (report only) · model: standard (OpenCode)

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Question

For each risk flag Bark plans to show (mint/freeze authority, LP lock, holder concentration, honeypot simulation, dev wallet history, boosts/ads), which public source covers Solana tokens today, with what blind spots, and how should each map to Bark's **unknown / unavailable / observed** states (VISION: missing evidence never implies safety)? Start from `/home/bark/code/bark-queue/reports/2026-12-08/research-11-competitor-api-docs-survey.md` F7 and bark-recon `packages/simulate/`, `packages/venues/`. Separate paid boosts/ads from organic signals. Public docs only.

## Research rules

- Read-only: change no tracked file, commit nothing, open no PR. Your deliverable is the Markdown report at the path the runner gives you.
- Cite every claim with `path:line` (and branch or SHA) or a URL with its access date. Mark anything you could not verify as **unverified**.
- End with "Suggested next steps": proposed queue items (id, repo, areas, model tier, why). Proposals only; nothing is queued by you.
- Rate each defect: frequency 1-10 × severity 1-10; below 5 is "file-only" (owner rule 29 Oct).
