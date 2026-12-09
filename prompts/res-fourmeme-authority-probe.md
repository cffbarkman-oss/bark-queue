# res-fourmeme-authority-probe: read-only authority probe design for Four.meme (P8)

Kind: research (report only) · model: Opus 5.5 high

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 6–9 Dec sections first, especially B5–B9 of 8 Dec evening and P6–P10 of 9 Dec). Research only: write the report, change no repository file, open no PR, spend nothing, sign up for nothing, never print or copy credentials. Fetch pages with `curl -sL`; cite every source URL with its access date. Keep fact, interpretation and unknowns separate; a missing fact is "unknown", never assumed. Input: `/home/bark/code/bark-queue/reports/2026-12-09/res-bnb-venue-dossiers.md` (sections 7–9).

## Task

Design, and run where it needs only free public read-only calls, a probe of Four.meme's TokenManager2 and Helper3 contracts on BSC: ERC1967 admin and implementation slots, owner getters, fee-collector address, upgrade history. Record transaction or block, finality and observation date for every reading (6 Dec #4/N6). Output: what is verified, what stays unknown, and a pause-on-change rule (which slot or getter change pauses Bark's Four.meme coverage). No sends, no keys, no paid endpoints.
