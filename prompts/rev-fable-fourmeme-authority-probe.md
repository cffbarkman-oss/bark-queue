# rev-fable-fourmeme-authority-probe: CRITICAL review of the Four.meme authority probe (second of two (Fable, after the 10 Dec 07:02 reset); owner P8, C1)

Repo: BLOOM · kind: research (report only) · model: Fable 5.2 high (this review must run on Fable; it waits for the Fable reset)
Report: the path the runner gives you.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Why

Owner pick C1 (9 Dec): Four.meme curve trading may open only with a pinned authority disclosure, the pause-on-change watcher and the P8 net-receipt preview, and P8 requires the probe `/home/bark/code/bark-queue/reports/2026-12-09/res-fourmeme-authority-probe.md` to pass CRITICAL review by two fresh reviewers from different Claude models. This is the second of two (Fable, after the 10 Dec 07:02 reset). Do not read the other reviewer's report.

## What to check

1. Re-run the probe's §3 reads yourself at a **new finalized block** on public BSC RPC (keyless, paced): EIP-1967 implementation/admin/beacon slots and `proxiableUUID()` of TokenManager V1, TokenManager2 and Helper3; `owner()` of each; the Safe's version, threshold, owners count, modules, guard; `_tradingFeeRate`; the `ROLE_DEPLOYER`/`ROLE_OPERATOR` holders. Report each value with block number, block hash and time, and say whether it matches §1.1-§1.5.
2. Reproduce the FM1 simulation (`eth_simulateV1` or `eth_call` with state override, whichever the endpoint serves): the owner Safe can move TM2's native balance; a random address and the deploy-time EOA cannot. Quote the exact call data and result.
3. Check §4's pause-on-change watch list for gaps: anything that could change who controls the curve reserves without tripping it.
4. Verdict line first: `REVIEW fourmeme-authority-probe verified=<n>/<m> blocking=<n> watchlist-gaps=<n>`.

## Research rules

- Read-only: change no tracked file, commit nothing, open no PR, post no PR comment. Your deliverable is the Markdown report at the path the runner gives you.
- Public sources only, fetched with `curl -sL` (no web-search tool); no sign-ups, no keys, no spend; paced keyless calls only (at most 1 request per second per host).
- Cite every claim with `path:line` (and branch or SHA) or a URL with its access date. Mark anything you could not verify as **unverified**.
- End with "Suggested next steps": proposed queue items (id, repo, areas, model tier, why). Proposals only; nothing is queued by you.
- Rate each defect: frequency 1-10 x severity 1-10; below 5 is "file-only" (owner rule 29 Oct).

## Owner note (9 Dec night, settled row)

Include §B of `/home/bark/code/bark-queue/reports/2026-12-09/res-evm-free-log-sources.md` in your review scope: the authority history and the newly found operator `0x5c23…5e2a`, which holds OPERATOR on TokenManager V1 and V2 (it can suspend tokens and set the launch fee). Check whether the probe's §4 flag list covers it, and say so in your findings.
