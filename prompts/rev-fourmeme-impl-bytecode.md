# rev-fourmeme-impl-bytecode: CRITICAL review of the Four.meme bytecode reading (first of two; owner C1)

Repo: BLOOM · kind: research (report only) · model: opus
Report: the path the runner gives you.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (afternoon picks K1–K10)"). Hard rules: read-only on every chain, no keys, no signing, no sends, no sign-ups, no spend, never print credentials. Missing evidence never implies safety: unknown, unavailable and observed stay separate states, and an unreported fee or tax is "unknown", never 0 (F5).

## Why

C1 requires CRITICAL review of the Four.meme probe work before any trading. `/home/bark/code/bark-queue/reports/2026-12-09/res-fourmeme-impl-bytecode.md` answered Q1–Q4 by reading bytecode (BC1–BC8).

## Do

Re-derive Q1–Q4 independently, with your own tooling, from `eth_getCode` at a new finalized block on public BSC RPC: the upgrade guard, `withdrawEth`, the trade gate at slot `0x170` (BC2), and the factory and role path (BC5). For each claim, report agree, disagree or could-not-verify, with block numbers and offsets. Keep every finding labelled "bytecode reading, not source verification". Use the owner frequency × severity rule. A second reviewer (Fable) follows after the 10 Dec 07:02 reset.
