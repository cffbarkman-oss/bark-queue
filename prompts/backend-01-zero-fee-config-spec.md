# backend-01-zero-fee-config-spec: the zero-fee configuration, as an implementable spec

Repo: BLOOM · base: `main` · model: Opus 5.5 high · risk: HIGH (fee code is money path; this item writes a spec only)
Commit subject: `docs(backend-01-zero-fee-config-spec): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

Zero fees on launchpad and trading are the day-one goal (7 Dec 17:22). The read-only inventory is BLOOM `docs/bark/recon-import/ZERO-FEE-CONFIG-INVENTORY.md` (#60). Charlie's 8 Dec picks decide the shape: **F1 B** (0% is the default in every profile; 0.68% kept only as a named "under review" profile), F2 (zero every Bark-controlled component; creator fee defaults to 0; venue, LP and network fees disclosed, not zeroed), F3 (`checkFee` treats 0 as valid), **F4 B** (keep a medium finding: no fee-based sniper protection), F5 (unknown venue fee shows "unknown", never 0 bps), F6 (migration surplus 0% protocol / 100% creator), F7 (retire legacy `launch.splitFee`, AUD-050; one fee path), F8 (keep referral/cashback/support code, no programme, no backfill), F9 (no decaying anti-sniper fee in v1), F10 (claim charges 0, cap mechanism stays), F11 (fee-asset policy unchanged).

## Deliverable: `docs/bark/engineering/zero-fee/SPEC.md` (+ `CHANGES.md` if long)

1. For every inventory row (Z-ids): today's behaviour, target behaviour under F1-F11, the exact bark-recon file/symbol to change, tests that prove it (including "0% accepted everywhere a valid non-zero fee is"), and whether the code is protected (needs a row).
2. A change plan split into queue-sized items (id, areas, depends, model: Fable for fee code), ordered so no two touch the same files, each ending as a draft PR that **needs Charlie's sign-off by merge** because it changes fee code.
3. Disclosure requirements (consent screen fields) for venue, LP, network and priority costs (VISION principles).
4. Open questions for Charlie (revenue model stays open).

## Repository rules (BLOOM)

- BLOOM trunk is `main`. Until the bark-recon import lands, BLOOM only gets import-planning and docs under `docs/bark/` (owner 8 Dec 11:27). Change only the files listed below.
- Do not modify bark-recon; read it with `git -C /home/bark/code/bark-recon show origin/frontier/round3b-2026-12:<path>` (or the branch named in this prompt).
- Plain, short English. Mark every unverified statement as unverified with its source and date. Missing evidence never reads as safety.
- Commit subject: `docs(<id>): <summary>`. One commit is fine.

## DONE when

The spec covers every Z-row in the inventory (list any it leaves out and why), `git status --porcelain` is empty, and the PR text summarises the item list.
