# res-bnb-licence-artefacts: licence and artefact register for the BNB venues

Kind: research (report only) · model: Haiku 5.5

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 6–9 Dec sections first, especially B5–B9 of 8 Dec evening and P6–P10 of 9 Dec). Research only: write the report, change no repository file, open no PR, spend nothing, sign up for nothing, never print or copy credentials. Fetch pages with `curl -sL`; cite every source URL with its access date. Keep fact, interpretation and unknowns separate; a missing fact is "unknown", never assumed. Input: `/home/bark/code/bark-queue/reports/2026-12-09/res-bnb-venue-dossiers.md` (sections 7–9).

## Task

For each BNB venue in the dossiers (Clanker v5, Four.meme, Uniswap v4, PancakeSwap v2 and Infinity) record, per contract and SDK Bark would invoke or read: the licence (SPDX and where it was read), the artefact hash or verified-source id (Sourcify match id, verifiedAt; npm version and gitHead), and whether Bark may invoke only, reference only, or copy (P7: GPL venues are invoke only). Resolve or restate findings D1 (PancakeSwap v2 core licence unknown), D13/D14, D15 and the Four.meme deployed-source licence. Output one table per venue and a list of questions for the legal team (B9 channel), marked as questions, not answers.
