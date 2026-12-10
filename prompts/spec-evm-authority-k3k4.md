# spec-evm-authority-k3k4: apply owner picks K3, K4, D1 and D2 to the EVM authority-watch spec (bark-recon #61)

Repo: bark-recon · adopts the branch of #61 (`queue/spec-evm-venue-authority-watch-2026-12-09`) · model: Opus 5.5 high · docs only
Commit subject: `ci(spec-evm-authority-k3k4): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md`. Read "Owner decisions 9 Dec 2026 (afternoon picks K1–K10)" first. Hard rules: draft PR only, never merge, no keys, no signing, no mainnet sends, no fee code.

## Why

Charlie approved K3 and K4 on 9 Dec 2026 (about 14:00), while #61 was already in review. #61's `docs/venues/evm-authority-watch.md` may still quote the earlier C1 disclosure wording and may not cover OpenFour.

## Do

1. **K4.** Every place in `docs/venues/evm-authority-watch.md` that quotes or templates the Four.meme disclosure uses exactly this text: "Venue admin: a 3-of-7 multisig can upgrade this contract and withdraw the BNB and tokens held by the curve, with no delay." Update the decision citation next to it (K4 replaces the C1 wording).
2. **K3.** OpenFour (Four.meme's newer product) gets the same gates as C1: read-only now; trading only with a pinned authority disclosure on each token, the pause-on-change watcher and the P8 net-receipt preview, after CRITICAL review. Add OpenFour to the watch set and the venue tables. Mark any contract address you cannot verify from `/home/bark/code/bark-queue/reports/2026-12-09/` reports or public verified sources as "address to be verified". Never invent an address.
3. **D2 (9 Dec evening, replaces the K4 line).** The pinned Four.meme and OpenFour disclosure is exactly: "Venue admin: a 3-of-7 multisig can upgrade this contract, withdraw the BNB and tokens held by the curve, and block buys and sells, with no delay." Add the trade gate (TokenManager2 slot `0x170`, itself a Safe-owned upgradeable proxy; `/home/bark/code/bark-queue/reports/2026-12-09/res-fourmeme-impl-bytecode.md` BC2) and the three further Safe-owned proxies (BC3) to the watch set.
4. **D1 (9 Dec evening).** After a detected venue upgrade, read-only data (prices, charts, history) resumes right away with the banner "upgraded at <time>, under review". Quotes and trading stay paused until a CRITICAL-reviewed re-baseline merges (bytecode hash, selector diff, re-derived authority table). An authority change (owner, Safe owners or threshold, roles) pauses read-only coverage too. Add the re-baseline procedure, and the rule that an endpoint returning `[]` outside its verified history window means "unavailable", never "no event" (`res-evm-free-log-sources.md` L1, L2, L5).
5. Touch nothing else. If all points are already fully applied, make no commit and say so.

## Done when

The spec uses the D2 text everywhere, covers OpenFour under the K3 gates and the D1 upgrade rule, cites K3/K4/D1/D2, and the repo's checks that ran before still pass.
