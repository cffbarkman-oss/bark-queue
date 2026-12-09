# res-fourmeme-impl-bytecode: Four.meme: read the public bytecode of the current implementations (FM3), reading only, no copying

Repo: BLOOM · kind: research (report only) · model: Opus 5.5 high
Report: the path the runner gives you.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Question

Close finding FM3 of `/home/bark/code/bark-queue/reports/2026-12-09/res-fourmeme-authority-probe.md` as far as bytecode reading allows (P7-style: read only, never copy code into Bark). For the current TokenManager2, TokenManager V1 and Helper3 implementations, fetch runtime code with `eth_getCode` (public BSC RPC) and decode selectors and control flow (a local disassembler such as `evmasm`-style tooling you can run offline, or reasoning over opcodes). Confirm or refute: the `_authorizeUpgrade` guard (owner only?), the effects of `withdrawEth`/`migrate`/`collectFees`-like functions, the fee-rate setter and who may call it, and the factory's role-granting path. Label every conclusion "bytecode reading, not source verification" with the selector and offsets.

## Research rules

- Read-only: change no tracked file, commit nothing, open no PR, post no PR comment. Your deliverable is the Markdown report at the path the runner gives you.
- Public sources only, fetched with `curl -sL` (no web-search tool); no sign-ups, no keys, no spend; paced keyless calls only (at most 1 request per second per host).
- Cite every claim with `path:line` (and branch or SHA) or a URL with its access date. Mark anything you could not verify as **unverified**.
- End with "Suggested next steps": proposed queue items (id, repo, areas, model tier, why). Proposals only; nothing is queued by you.
- Rate each defect: frequency 1-10 x severity 1-10; below 5 is "file-only" (owner rule 29 Oct).
