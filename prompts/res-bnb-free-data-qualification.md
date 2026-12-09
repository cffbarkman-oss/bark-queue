# res-bnb-free-data-qualification: free data sources for BNB events (P9)

Kind: research (report only) · model: Haiku 5.5

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 6–9 Dec sections first, especially B5–B9 of 8 Dec evening and P6–P10 of 9 Dec). Research only: write the report, change no repository file, open no PR, spend nothing, sign up for nothing, never print or copy credentials. Fetch pages with `curl -sL`; cite every source URL with its access date. Keep fact, interpretation and unknowns separate; a missing fact is "unknown", never assumed. Input: `/home/bark/code/bark-queue/reports/2026-12-09/res-bnb-venue-dossiers.md` (sections 7–9).

## Task

Measure the free paths for BNB event data named in P9: chainlist-listed free RPC and WebSocket endpoints (does `eth_getLogs` work, range limits, rate limits, observed latency), DexScreener and GeckoTerminal free tiers (BSC network id, graduation and market events available, limits), Clanker and Four.meme public API limits (D16). Small, polite measurements only, within published free limits. Output a coverage sheet per venue read path, and state plainly where free paths fail so a priced decision could follow.
