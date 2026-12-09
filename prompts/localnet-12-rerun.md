# localnet-12-rerun: Run the full localnet suite on the trunk after the #12 fold and report

Repo: bark-recon · kind: research (report only) · model: Haiku 5.5 high
Report: the path the runner gives you.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Question

`/home/bark/code/bark-queue/reports/2026-12-08/rev-12a-astra-money-review.md` proposed it: #12 changed the settlement and migration localnet scripts and the review never ran them. On the trunk after fold-12b merged, run `npm run build` and `npm run test:localnet` (local validator only; no devnet, no keys beyond the harness's throwaway ones) in your worktree, twice. Report each step's result, timing, flakes and the first error of any failure, and compare with `/home/bark/code/bark-queue/reports/2026-12-08/research-09-localnet-harness-audit.md`.

## Research rules

- Read-only: change no tracked file, commit nothing, open no PR, post no PR comment. Your deliverable is the Markdown report at the path the runner gives you.
- Public sources only, fetched with `curl -sL` (no web-search tool); no sign-ups, no keys, no spend; paced keyless calls only (at most 1 request per second per host).
- Cite every claim with `path:line` (and branch or SHA) or a URL with its access date. Mark anything you could not verify as **unverified**.
- End with "Suggested next steps": proposed queue items (id, repo, areas, model tier, why). Proposals only; nothing is queued by you.
- Rate each defect: frequency 1-10 x severity 1-10; below 5 is "file-only" (owner rule 29 Oct).
