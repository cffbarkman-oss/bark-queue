# res-fourmeme-safe-nonce-history: Every admin call the Four.meme Safe executed (FM4 follow-up)

Repo: BLOOM · kind: research (report only) · model: opus
Report: the path the runner gives you.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (afternoon picks K1–K10)"). Hard rules: read-only on every chain, no keys, no signing, no sends, no sign-ups, no spend, never print credentials. Missing evidence never implies safety: unknown, unavailable and observed stay separate states, and an unreported fee or tax is "unknown", never 0 (F5).

## Why

`/home/bark/code/bark-queue/reports/2026-12-09/res-evm-free-log-sources.md` §B rebuilt Four.meme's authority history by sampling archive state. Admin calls that reverted inside a sampling interval, and role grants to accounts it did not query, are invisible (L5, L9). The Safe is an L2 Safe, so every execution emits `SafeMultiSigTransaction` with full call data.

## Do

Bisect the Safe `nonce()` (about 171 points) on the Pocket and Sentio archive endpoints used there, then read the 1-block `SafeMultiSigTransaction` logs to list every Safe-executed admin call (upgrades, role grants, fee and gate changes) with decoded call data, block and time. Pace at 1 request per second per host, about 5k calls in total. Mark anything unverified. Compare the result with §B and list differences.
