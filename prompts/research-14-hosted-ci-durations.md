# research-14-hosted-ci-durations: CI job durations against timeouts, per job, on the self-hosted runners

Repo: bark-recon · kind: research (report only) · model: Haiku 5.5 high
Report: the path the runner gives you.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Question

`/home/bark/code/bark-queue/reports/2026-12-08/research-07-ci-gate-inventory.md` finding 10: compare real per-job durations of the 8 CI contexts with `timeout-minutes` in `.github/workflows/ci.yml` and `ci-optional.yml`. Use `gh run list`/`gh run view --json jobs` for the last 100 runs on bark-recon (read-only), give p50/p90/max per job and the queue wait, and flag any job within 30% of its timeout. Note that runners moved to user `bark-ci` on 9 Dec 01:00.

## Research rules

- Read-only: change no tracked file, commit nothing, open no PR, post no PR comment. Your deliverable is the Markdown report at the path the runner gives you.
- Public sources only, fetched with `curl -sL` (no web-search tool); no sign-ups, no keys, no spend; paced keyless calls only (at most 1 request per second per host).
- Cite every claim with `path:line` (and branch or SHA) or a URL with its access date. Mark anything you could not verify as **unverified**.
- End with "Suggested next steps": proposed queue items (id, repo, areas, model tier, why). Proposals only; nothing is queued by you.
- Rate each defect: frequency 1-10 x severity 1-10; below 5 is "file-only" (owner rule 29 Oct).
