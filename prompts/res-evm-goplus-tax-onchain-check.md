# res-evm-goplus-tax-onchain-check: Check GoPlus zero sell-tax against Clanker V5 on chain (F1)

Repo: BLOOM · kind: research (report only) · model: opus
Report: the path the runner gives you.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (afternoon picks K1–K10)"). Hard rules: read-only on every chain, no keys, no signing, no sends, no sign-ups, no spend, never print credentials. Missing evidence never implies safety: unknown, unavailable and observed stay separate states, and an unreported fee or tax is "unknown", never 0 (F5).

## Why

`/home/bark/code/bark-queue/reports/2026-12-09/res-evm-source-coverage-sample.md` F1 (score 63): GoPlus reports `sell_tax` "0" on 11 of 25 Base Clanker V5 tokens where Clanker's own record shows 1–2%. Shown to a user, "0" reads as "no sell tax", which would be a false safe.

## Do

For those 11 tokens, read the Clanker V5 hook and fee configuration on chain (`eth_call` on public Base RPC, read-only) and state the real sell-side fee per token, with block numbers. Conclude whether GoPlus tax fields can be used at all, and how an adapter must map them ("unknown" whenever they conflict with on-chain reads).
