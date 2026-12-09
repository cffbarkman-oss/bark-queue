# legal-02-r2: continuation of `legal-02-question-pack` (BLOOM #85)

Repo: BLOOM · model: Opus 5.5 high (the Haiku run ended after two fix rounds with open findings) · docs only
Commit subject: `docs(legal-02-r2): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (afternoon picks K1–K10)"; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet sends, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

BLOOM PR #85 ended its two fix rounds with open findings. Read every review comment on it (`gh pr view 85 -R cffbarkman-oss/BLOOM --comments`) and fix every open blocking and high finding inside the item's file. The runner skips the implement step; a fresh review runs first and fix rounds follow. Rebase is not allowed: if the branch is behind `origin/main`, merge `origin/main` into it (a merge commit is fine for docs).

## Owner decision K7 (9 Dec afternoon), apply it

Add two questions, each one question per number, with its gate and sources:
1. **MiCA:** when a user launches a token on Bark, is that an offer of a crypto-asset to the public under MiCA (Regulation (EU) 2023/1114), who must publish the white paper and notify, and what may Bark's launch flow require from the creator? Cite the regulation text from eur-lex (fetched with `curl -sL`, access date).
2. **AML/KYC and sanctions:** for a non-custodial launch and trading front end (B1: no custody), which AML/KYC and sanctions-screening duties apply to Bark in Sweden/the EU (AMLR, the transfer-of-funds rule, EU sanctions lists), and what must the launch and trade flows collect or block?

## Owner decision D3 (9 Dec evening), apply it

Add these questions, one question per number, each with its quoted source, URL and access date, and what it gates:
3. **Free RPC provider terms:** may Bark use these public endpoints in a product, and on what conditions: Pocket, Sentio, Tenderly, dRPC and NodeFlare (terms unreadable or unclear on 9 Dec), plus PublicNode's "no standalone resale" clause. Source: `/home/bark/code/bark-queue/reports/2026-12-09/res-evm-free-log-sources.md` (Evidence index, L4).
4. **Virtuals licence gap:** the Virtuals repo has no LICENSE file and no SPDX lines on `BondingV5.sol` / `BondingConfig.sol`, while the deployed BondingV5 source says MIT. May Bark invoke or adapt it, and which text governs? Also the bondv5-trader provenance line. Source: `/home/bark/code/bark-queue/reports/2026-12-09/res-base-watchlist-recheck.md` (W04, W13).

## Owner decisions M4 and M9 (9 Dec night), apply them

Add these questions the same way (one question per number, quoted source, URL, access date, what it gates):
5. **RugCheck terms (M4):** may Bark show RugCheck's risk data, creator rug history and locker data as a labelled provider view in the product, and on what conditions (attribution, caching, commercial use, rate limits)? Bark's own decoder takes facts only from RugCheck's raw on-chain fields. Source: `/home/bark/code/bark-queue/reports/2026-12-09/res-safety-live-shape-verification.md` (Q-C; RugCheck terms were not verified there: read `https://rugcheck.xyz` terms yourself and record the URL and access date, or record that none was found). Gates: any user-facing RugCheck use.
6. **Keyless sources with unclear commercial terms (M9):** Bark uses these only for internal research and qualification until legal answers. Before private alpha, may Bark use them in a product, and on what conditions: the GeckoTerminal public API, GoPlus, the Clanker public API (`clanker.world/api`), and the Etherscan keyless MCP. Ask one question per source. Sources: `/home/bark/code/bark-queue/reports/2026-12-09/res-evm-free-data-qualification.md` (Q2 and its evidence) and `res-evm-free-log-sources.md` (Evidence index). Gates: any product dependency on each source (private alpha onward, B9).

Also fix every open finding of the last two reviews: split bundled questions so each number asks one question, fix the Q22 source citation, add Part 7 rows for Q20 and Q22, cite C2 (not O6) for the free alpha, cite B6 for "primary", fix the garbled Q29 sentence, source or soften Q37, and retag local reads.

---

# ORIGINAL ITEM PROMPT (legal-02-question-pack)

# legal-02-question-pack: One dated legal question pack: subscriptions, VAT, AI-as-advice, sponsored slot, BNB/Base licences, data terms (B9, C7)

Repo: BLOOM · base: `main` · model: Haiku 5.5 high · kind: docs PR
Commit subject: `docs(legal-02-question-pack): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Why

Owner B9: Charlie sends legal questions to the existing legal team; C7 approved collecting them now. Three reports each list questions; merge them into one pack, de-duplicated, with no answers written in.

Sources: `/home/bark/code/bark-queue/reports/2026-12-09/res-revenue-model-options.md` §2 "Legal/licence" bullets and §6; `/home/bark/code/bark-queue/reports/2026-12-09/res-bnb-licence-artefacts.md` §8; `/home/bark/code/bark-queue/reports/2026-12-09/res-evm-free-data-qualification.md` (data terms findings E2/E6/E7/E13); `/home/bark/code/bark-queue/reports/2026-12-09/res-base-venue-dossiers.md` (licence rows). Check BLOOM `docs/bark/recon-import/LEGAL-BRIEF.md` on `main` and do not repeat its twelve questions; reference them.

## What to write

Numbered questions grouped by topic, each with: the exact clause or fact it rests on (quoted, with URL and access date), why Bark needs the answer, what it gates (private alpha, public launch, a venue, a data source), and the options Bark is considering. Plain English, one question per number.

## Files you may change (exactly)

- `docs/bark/legal/QUESTION-PACK-2026-12-09.md`

## Repository rules (BLOOM)

- BLOOM trunk is `main`. Until the bark-recon import lands, BLOOM only gets docs under `docs/bark/` (owner 8 Dec 11:27). Change only the files listed below.
- Read bark-recon with `git -C /home/bark/code/bark-recon show origin/frontier/round3b-2026-12:<path>`; never modify it.
- Plain, short English. Mark every unverified statement as unverified with its source and access date. Missing evidence never reads as safety; unknown is never shown as 0.
- Public sources only, fetched with `curl -sL` (no web-search tool), no sign-ups, no keys. Commit subject: `docs(<id>): <summary>`. Never amend or force-push.

## DONE when

The files above exist and answer every point, each fact cites its source with an access date, `git status --porcelain` is empty, and the PR text lists what stays unverified.
