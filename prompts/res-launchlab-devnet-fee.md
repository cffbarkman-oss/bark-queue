# res-launchlab-devnet-fee: read Raydium LaunchLab's real fee settings on devnet (owner pick K2 condition)

Repo: bark-recon (report only) · kind: research · model: Opus 5.5 high
Report: the path the runner gives you.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (afternoon picks K1–K10)"; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet sends, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

K2 (9 Dec afternoon) puts DBC launches at "creator fee 0.20% (venue minimum)" on the condition that LaunchLab's real `trade_fee_rate` is higher than DBC's 0.25% floor. `reports/2026-12-09/res-launch-venue-fee-config.md` (V2, V6, V7) found Raydium's docs inconsistent (1% with 50/50, 60:20:20, or "small %") and the program source not public.

## What to do

1. With public devnet RPC only (`https://api.devnet.solana.com`, read-only `getAccountInfo` / `getProgramAccounts` with filters; no keys, no transactions), find LaunchLab's devnet program id from Raydium's official docs or SDK, read its GlobalConfig and PlatformConfig accounts, and decode `trade_fee_rate`, the protocol split and the platform fields. Use the IDL fetched from the deployed program if available (`anchor idl fetch` read-only), otherwise the published IDL, and say which.
2. Record each value as **observed** with slot, commitment (`finalized`), date and account address. Note whether mainnet docs and devnet values may differ (unverified unless read).
3. Compare with DBC's 0.25% floor and state the K2 outcome: "LaunchLab costs traders more" (K2 a stands), "not higher" (K2 returns to Charlie), or "unknown" (say what is missing).

## Rules

Read-only; nothing is sent; no sign-ups. Cite every source with URL and access date. First line: `REPORT launchlab-fee trade_fee_rate=<value|unknown> k2=<stands|returns|unknown>`.
