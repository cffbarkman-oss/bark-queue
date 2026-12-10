# spec-alpha-wtp-r2: continuation of `spec-alpha-wtp-metrics` (BLOOM #84)

Repo: BLOOM · model: Opus 5.5 high (the Haiku run ended after two fix rounds with open findings) · docs only
Commit subject: `docs(spec-alpha-wtp-r2): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (afternoon picks K1–K10)"; the newest dated decision wins). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds or signing, no mainnet sends, no real funds, never print or copy credentials, never read `~/.config/bark/*.env`, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec). Missing evidence never implies safety: keep unknown, unavailable and observed as separate states.

## Why

BLOOM PR #84 ended its two fix rounds with open findings. Read every review comment on it (`gh pr view 84 -R cffbarkman-oss/BLOOM --comments`) and fix every open blocking and high finding inside the item's file. The runner skips the implement step; a fresh review runs first and fix rounds follow. Rebase is not allowed: if the branch is behind `origin/main`, merge `origin/main` into it (a merge commit is fine for docs).

## Owner decision K1 (9 Dec afternoon), apply it

The "interested in Bark Pro" opt-in is a separate, purpose-specific record with its own privacy-map row and notice. The alpha waitlist stays access-only and never orders access by Pro interest (C2, C5). Rewrite the spec's opt-in parts accordingly (README.md around lines 73 and 156 in the review) and note that its legal basis is settled with legal Q05.

Also fix the six blocking findings of the last review: M15 units, the M11 denominator, the missing retention metric, the consent denominators, feature usage, and the undefined no-price arm; and the three residual high findings.

---

# ORIGINAL ITEM PROMPT (spec-alpha-wtp-metrics)

# spec-alpha-wtp-metrics: Private-alpha metrics: willingness to pay, feature usage and per-user AI and data cost (C2, O6)

Repo: BLOOM · base: `main` · model: Haiku 5.5 high · kind: docs PR
Commit subject: `docs(spec-alpha-wtp-metrics): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Why

Owner picks C2 and O6: the private alpha stays free, measures willingness to pay and records metrics labelled "no target set". Source: `/home/bark/code/bark-queue/reports/2026-12-09/res-revenue-model-options.md` §5 and finding R9.

## What to write

1. The metric list: definition, unit, how it is collected, retention, and the privacy basis (data minimisation; nothing collected that the privacy map does not allow).
2. Willingness-to-pay instruments (survey wording, price-point test for the two "Bark Pro" experiment points about $15 and $30/month), with the rule that no money is collected in the alpha.
3. Per-user AI and data cost tracking, labelled "no target set" (O6).
4. What stays always free (C5) so no metric nudges users away from safety surfaces.

## Files you may change (exactly)

- `docs/bark/product/alpha-metrics/README.md`

## Repository rules (BLOOM)

- BLOOM trunk is `main`. Until the bark-recon import lands, BLOOM only gets docs under `docs/bark/` (owner 8 Dec 11:27). Change only the files listed below.
- Read bark-recon with `git -C /home/bark/code/bark-recon show origin/frontier/round3b-2026-12:<path>`; never modify it.
- Plain, short English. Mark every unverified statement as unverified with its source and access date. Missing evidence never reads as safety; unknown is never shown as 0.
- Public sources only, fetched with `curl -sL` (no web-search tool), no sign-ups, no keys. Commit subject: `docs(<id>): <summary>`. Never amend or force-push.

## DONE when

The files above exist and answer every point, each fact cites its source with an access date, `git status --porcelain` is empty, and the PR text lists what stays unverified.
