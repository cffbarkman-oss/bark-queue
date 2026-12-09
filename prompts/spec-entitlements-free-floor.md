# spec-entitlements-free-floor: Spec: entitlement model with an always-free floor; a plan never grants trading authority, rank or trust (C5)

Repo: BLOOM · base: `main` · model: Opus 5.5 high · kind: docs PR
Commit subject: `docs(spec-entitlements-free-floor): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Why

Owner pick C5 (9 Dec): warnings, evidence states (unknown, unavailable, observed), recovery, support, first-party alerts, creator AI assistance and basic trading and charting are never paid; a paid plan never gives rank, badges or trust signals. VISION: "A subscription ... grants no trading authority"; "payment does not imply expertise". C2: the first paid product is a "Bark Pro" subscription (later). Source: `/home/bark/code/bark-queue/reports/2026-12-09/res-revenue-model-options.md` §2.1, §2.2, §5, §7.

## What to write

1. Entities: plan, entitlement, quota, grant, revocation; how an entitlement check works and where it may never be consulted (consent, signing, recovery, warnings).
2. The always-free list as a closed set, and a **fail-open-to-free** rule: if the entitlement service is unavailable, safety surfaces and free features still work; paid depth degrades, never safety.
3. Invariants with acceptance tests: no entitlement changes trading authority, order limits, ranking, risk labels or trust badges; AI quota exhaustion never hides a warning.
4. Audit log and privacy notes; what is out of scope until the payment rail is decided at the public-launch gate (C2/Q5).
This is an auth/entitlement spec: CRITICAL, two reviewers.

## Files you may change (exactly)

- `docs/bark/engineering/entitlements/README.md`

## Repository rules (BLOOM)

- BLOOM trunk is `main`. Until the bark-recon import lands, BLOOM only gets docs under `docs/bark/` (owner 8 Dec 11:27). Change only the files listed below.
- Read bark-recon with `git -C /home/bark/code/bark-recon show origin/frontier/round3b-2026-12:<path>`; never modify it.
- Plain, short English. Mark every unverified statement as unverified with its source and access date. Missing evidence never reads as safety; unknown is never shown as 0.
- Public sources only, fetched with `curl -sL` (no web-search tool), no sign-ups, no keys. Commit subject: `docs(<id>): <summary>`. Never amend or force-push.

## DONE when

The files above exist and answer every point, each fact cites its source with an access date, `git status --porcelain` is empty, and the PR text lists what stays unverified.
