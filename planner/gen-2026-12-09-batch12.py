#!/usr/bin/env python3
"""Batch 12 (9 Dec 2026, owner: "Approve all picks" + "from BACKLOG.md create about 30-60 new tasks ... no Fable usage left,
use Opus high instead"). Sources: /home/bark/bark-context/BACKLOG.md, the "Suggested next steps" of the 8-9 Dec reports in
reports/2026-12-0[89]/, owner picks 9 Dec morning A1-C7. Every proposal was checked against queue.tsv/queue-held.tsv and the
trunk; overlapping proposals were merged, and ones already fixed on the trunk dropped (secrets-02: .gitignore already has the
keypair patterns). Fable-class items run on Opus 5.5 high; their second reviewer is Fable (it runs on Opus while the Fable
limit lasts, then on Fable). OpenCode-tier items run on Haiku 5.5 (OpenCode paused until 14 Dec).
Writes prompts/<id>.md and planner/batch12-2026-12-09.tsv (add with `bqueue add`)."""
import os, textwrap
HOME = "/home/bark/code/bark-queue"
R8 = f"{HOME}/reports/2026-12-08"
R9 = f"{HOME}/reports/2026-12-09"
TRUNK = "frontier/round3b-2026-12"

DEC = ("Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, "
       "including \"Owner decisions 9 Dec 2026 (morning picks A1-C7)\"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, "
       "devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, "
       "no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).")

RECON_KNOWN_RED = ("Known pre-existing red gate on the trunk: protected-regions `whole:packages/execution/` (expected `36d18efa…`, got `49e2780e…`) until "
                   "PR #52 merges. If `npm run check` fails only on that line, say so in the PR text and do not fix it here. Any other gate that is green "
                   "on `origin/" + TRUNK + "` and red on your branch is yours to fix, or an owner question if no change inside your files can clear it.")

RECON_GEN = """## Repository constraints (bark-recon; read before editing)

bark-recon's gates regenerate committed documents that open draft PRs #11/#12 also change. Unless this prompt lists one of them in "Files you may change", leave all of these byte-for-byte unchanged:

1. `docs/package-index.md`, `README.md` and the count lines in `docs/architecture.md`, `docs/research/bark-map.md`, `docs/state-of-the-project.md` (`node scripts/index.mjs --check`, `node scripts/counts.mjs --check`). `scripts/index.mjs` counts top-level `test(`, `test.todo(`, `test.skip(`, `test.only(` lines in `packages/*/test/*.test.ts` and lists every exported name. So add new checks **inside an existing, relevant top-level test** (extra assertions or `await t.test("...", ...)` subtests), not as new top-level tests, and add, rename or remove no exported name. A brand-new test file adds tests to the index: only create one where this prompt says so.
2. `docs/review/attack-surface.md` (`node scripts/review-surface.mjs --check`): it pins per-file lines of `process.env` reads, filesystem calls, network hosts, `parse*`/`decode*`/`validate*`-style function declarations and primitive kinds.
3. `docs/frontier-todos.md` and `docs/test-todos.md`: do not shift a line carrying a frontier TODO marker or a `test.todo`.
4. `docs/privacy-data-map.md`: add no new stored collection.
5. Never edit `docs/handoff/`, `docs/env.md`, root `package.json`, `.github/` or `docs/audit/commit-scope.json` unless listed below.
6. A new URL host in any doc must already be in `docs/url-allowlist.json` (the urls gate); otherwise leave the URL out or raise it under "Needs Charlie's decision".

If the correct change genuinely needs one of these to change, do not restructure code to dodge an inventory. Stop, leave the worktree clean, and put it under "Needs Charlie's decision" in your final answer.

Never amend, rebase, squash or force-push; always add new commits."""

PROT = """## Protected-path rules (this item changes protected code)

- For each changed protected region or whole-path seal, add exactly one row to `docs/audit/protected-changes.md`: `| <region id> | <new sha256> | self | <reason naming the finding IDs> | frontier review: pending |`. Compute the digest the way `scripts/check-protected.mjs` does (`scripts/register-self-row.mjs` helps). The edit and its row arrive in the **same commit**.
- Never edit an existing row or `docs/audit/protected-regions.json`. `node scripts/check-protected.mjs` must show no line the trunk does not show (owner P12).
- The queue never runs two items on `docs/audit/protected-changes.md` at once (O1). Charlie's merge is the sign-off. Same-model review is not an audit."""

TEST_ONLY = """## Test-only rules

- Change test files only (unless this prompt names a source file). No fee-rate, fee-sheet, amount, rate or split change, no weakening or deleting of an existing assertion.
- `node:test` + `node:assert/strict`; synthetic fixtures carry the repo's `synthetic` marking; temp files only under `os.tmpdir()`; no network unless this prompt allows public devnet reads.
- Every new assertion must be able to fail: for each new check, name in the PR text the source mutation that makes it fail."""

def recon_done(cmds=()):
    body = "\n".join(["npm run build", "npm run typecheck"] + list(cmds) + ["node scripts/index.mjs --check", "node scripts/review-surface.mjs --check",
                      "node scripts/check-protected.mjs", "npm run check"])
    return f"""## DONE when

All of these pass in the worktree (except the known red line below), and `git status --porcelain` is empty afterwards:

```
{body}
```

{RECON_KNOWN_RED}"""

EVIDENCE = """## Evidence for the commit message / PR text

- The finding IDs closed (and any left open, with why).
- What changed, file by file, and the commands above with their results.
- "Same-model review only; not an audit; nothing here is cleared for real funds.\""""

BLOOM_DOCS = """## Repository rules (BLOOM)

- BLOOM trunk is `main`. Until the bark-recon import lands, BLOOM only gets docs under `docs/bark/` (owner 8 Dec 11:27). Change only the files listed below.
- Read bark-recon with `git -C /home/bark/code/bark-recon show origin/frontier/round3b-2026-12:<path>`; never modify it.
- Plain, short English. Mark every unverified statement as unverified with its source and access date. Missing evidence never reads as safety; unknown is never shown as 0.
- Public sources only, fetched with `curl -sL` (no web-search tool), no sign-ups, no keys. Commit subject: `docs(<id>): <summary>`. Never amend or force-push."""

RESEARCH = """## Research rules

- Read-only: change no tracked file, commit nothing, open no PR, post no PR comment. Your deliverable is the Markdown report at the path the runner gives you.
- Public sources only, fetched with `curl -sL` (no web-search tool); no sign-ups, no keys, no spend; paced keyless calls only (at most 1 request per second per host).
- Cite every claim with `path:line` (and branch or SHA) or a URL with its access date. Mark anything you could not verify as **unverified**.
- End with "Suggested next steps": proposed queue items (id, repo, areas, model tier, why). Proposals only; nothing is queued by you.
- Rate each defect: frequency 1-10 x severity 1-10; below 5 is "file-only" (owner rule 29 Oct)."""

ITEMS = []
def undent(b):
    return "\n".join(l[4:] if l.startswith("    ") else l for l in b.split("\n"))
def item(id, repo, model, areas, depends, subject, title, body, kind="code", adopt="-"):
    ITEMS.append(dict(id=id, repo=repo, model=model, areas=",".join(areas) or "-", depends=",".join(depends) or "-", subject=subject,
                      title=title, body=undent(body).strip() + "\n", kind=kind, adopt=adopt))

FIX = "fix(review-<id>): <summary>"
CI = "ci(<id>): <summary>"
DOCS = "docs(<id>): <summary>"
MODEL = {"opus": "Opus 5.5 high", "haiku": "Haiku 5.5 high", "fable": "Fable 5.2 high (this review must run on Fable; it waits for the Fable reset)"}

def files(areas): return "\n".join(f"- `{a}`" for a in areas)

def recon(id, model, areas, depends, title, why, steps, subject=FIX, protected=False, test_only=False, cmds=(), risk="normal"):
    item(id, "bark-recon", model, areas, depends, subject, title, f"""
    # {id}: {title}

    Repo: bark-recon · base: `{TRUNK}` · model: {MODEL[model]} · risk: {risk}
    Commit subject: `{subject.replace('<id>', id)}`
    {"Depends on: " + ", ".join(depends) + " (merged first)." if depends else ""}

    {DEC}

    ## Why

    {textwrap.dedent(why).strip()}

    ## What to do

    {textwrap.dedent(steps).strip()}

    ## Files you may change (exactly)

    {files(areas)}

    {PROT if protected else ""}

    {TEST_ONLY if test_only else ""}

    {RECON_GEN}

    {recon_done(cmds)}

    {EVIDENCE}
    """)

def bloom(id, model, areas, title, body):
    item(id, "BLOOM", model, areas, [], DOCS, title, f"""
    # {id}: {title}

    Repo: BLOOM · base: `main` · model: {MODEL[model]} · kind: docs PR
    Commit subject: `docs({id}): <summary>`

    {DEC}

    {textwrap.dedent(body).strip()}

    ## Files you may change (exactly)

    {files(areas)}

    {BLOOM_DOCS}

    ## DONE when

    The files above exist and answer every point, each fact cites its source with an access date, `git status --porcelain` is empty, and the PR text lists what stays unverified.
    """)

def research(id, repo, model, title, body, depends=()):
    item(id, repo, model, [], list(depends), "-", title, f"""
    # {id}: {title}

    Repo: {repo} · kind: research (report only) · model: {MODEL[model]}
    Report: the path the runner gives you.

    {DEC}

    {textwrap.dedent(body).strip()}

    {RESEARCH}
    """, kind="research")

# ================================================================= A: owner picks on open PRs
CONT_HEAD = "The runner skips the implement step on this continuation: a fresh review runs first and checks the requirement below, and fix rounds make the change. Never amend, rebase or force-push."
item("fold-14-r3b-waivers", "bark-recon", "opus", ["config/secret-scan-allowlist.json", "docs/url-allowlist.json"], [], FIX,
     "Continuation of #14 (fold-14): the one-off secret-scan and URL allowlist entries of owner pick A3", f"""
    # fold-14-r3b-waivers: continuation of PR #14 for owner pick A3

    Repo: bark-recon · branch `review/claude-r3b-2026-12` (PR #14) · model: Opus 5.5 high
    Commit subject: `fix(review-fold-14-r3b-waivers): <summary>`

    {DEC}

    {CONT_HEAD}

    ## Owner decisions already made (do not raise them again)

    - **A2 (9 Dec):** T3 re-created the two fold commits as `fix(review-fold-14-review-r3b): …` with identical trees (old head archived as `refs/tags/archive/pr14-before-a2-33aab05a`). Gate 11 must now pass on every commit of #14.
    - **A3 (9 Dec), one-off waiver like N2/A6:** add exactly two entries to `config/secret-scan-allowlist.json` and exactly four to `docs/url-allowlist.json`, each with a reason naming "owner 9 Dec A3 (bark-recon #14)":
      - secret scan: the public Ed25519 small-order point in `review-tests/wallet-authority/CLAUDE-wallet-authority-006.review.test.mjs:18` (tree and history), and the 12-word test title in history commit `025a3ba1` (`review-tests/decoders/CLAUDE-decoders-003.review.test.mjs:20`). Use the digests the fold recorded in its last commit message (`git log -1 --format=%B origin/review/claude-r3b-2026-12`).
      - urls: `evil.example`, ``api.jup.ag` `` (with the trailing backtick), ``api.mainnet-beta.solana.com` `` (with the trailing backtick) and `127.0.0.1:`, exactly as `scripts/urls-check.mjs` reports them today. A later item (`ci-urls-host-parse`) fixes the parser and removes the three quirk entries.
    - Do not reword any finding text (G8). Do not touch `review-tests/` or `docs/review/`.

    Source: `{HOME}/reviews/fold-14-review-r3b.round0.r2.md` ("Needs Charlie's decision" items 2 and 3).

    ## DONE when

    On the branch head: `npm run build`, then `node scripts/secret-scan.mjs --check` (or the secret-scan gate in `npm run check`), the urls gate, the selftest gate and gate 11 (commit scope) pass; `npm run check` shows only the known trunk line. {RECON_KNOWN_RED}

    {EVIDENCE}
    """, adopt="/home/bark/code/wt/review-claude|review/claude-r3b-2026-12")

recon("ci-urls-host-parse", "haiku", ["scripts/urls-check.mjs", "scripts/urls-check.synthetic.test.mjs", "docs/url-allowlist.json"], ["fold-14-r3b-waivers"],
      "URL gate: strip a trailing backtick or port colon from hosts, and drop the three quirk allowlist entries #14 added", f"""
      Owner pick A3 (9 Dec): #14 added four URL allowlist entries exactly as the parser reported them; three exist only because the host regex in `scripts/urls-check.mjs` keeps a trailing backtick (``api.jup.ag` ``, ``api.mainnet-beta.solana.com` ``) or the colon of `http://127.0.0.1:<port>` (`127.0.0.1:`). Source: `{HOME}/reviews/fold-14-review-r3b.round0.r2.md` item 3.""",
      """
      1. Write the failing test first in the new file `scripts/urls-check.synthetic.test.mjs` (Markdown text with a backticked URL and a `127.0.0.1:<port>` URL must yield the bare host).
      2. Fix the host extraction; no other behaviour changes (every host the gate rejects today for a real reason is still rejected).
      3. Remove the three quirk entries from `docs/url-allowlist.json`; keep `evil.example` and `api.jup.ag` (bare). Run the urls gate on the whole tree.
      4. If the new test file must be wired into a gate list outside these files, list it under "Needs Charlie's decision" instead.""",
      subject=CI, cmds=["node --test scripts/urls-check.synthetic.test.mjs"])

item("gate-licence-r2", "bark-recon", "opus",
     ["scripts/licence-check.mjs", "scripts/licence-s128.synthetic.test.mjs", "scripts/sbom.mjs", "scripts/sbom.test.mjs", "docs/licences.md", "docs/sbom.md",
      "docs/licences-retained.json", "docs/privacy-data-map.md", "docs/review/attack-surface.md", "docs/runbooks/licence-gate.md", "docs/verification.md"], [], FIX,
     "Continuation of #56 (licence gate): owner pick A4 regenerations and runbook update", f"""
    # gate-licence-r2: continuation of PR #56 for owner pick A4

    Repo: bark-recon · branch `queue/gate-licence-combined-scope-2026-12-09` (PR #56) · model: Opus 5.5 high
    Commit subject: `fix(review-gate-licence-r2): <summary>`

    {DEC}

    {CONT_HEAD}

    ## Owner decision A4 (9 Dec), one-off like A6 (do not raise it again)

    1. **Generator-only** update of exactly the two digest cells of `docs/privacy-data-map.md` for `scripts/licence-check.mjs` and `scripts/sbom.mjs` (run `node scripts/privacy-data-map.mjs`; the expected values are in the `ef9b5e92`/`fb891bc8` commit messages). Nothing else in that file may change.
    2. **Generator-only** regeneration of exactly the three changed rows of `docs/review/attack-surface.md` (licence-check sinks, sbom sinks, licence-check parsers; `node scripts/review-surface.mjs --write`). Nothing else may change.
    3. Update `docs/runbooks/licence-gate.md` and the gate-22 row of `docs/verification.md` to the new whole-tree, fail-closed gate: register entries in `docs/licences-retained.json`, `<file>.licences.json`, nested lock files and manifest copies, with one worked example each.

    Source: `{HOME}/reviews/gate-licence-combined-scope.round2.r2.md` (D1-D3). The two "privacy data map" and "review attack surface" gates must turn green; everything else stays as reviewed.

    ## DONE when

    `npm run build`, `node scripts/privacy-data-map.mjs --check`, `node scripts/review-surface.mjs --check`, the licence gate and `npm run check` pass on the branch head (except the known trunk line). {RECON_KNOWN_RED}

    {EVIDENCE}
    """, adopt="/home/bark/code/wt/bq-gate-licence-combined-scope|queue/gate-licence-combined-scope-2026-12-09")

# ================================================================= C1/C7: Four.meme, revenue, legal, entitlements
FM = f"{R9}/res-fourmeme-authority-probe.md"
for rid, model, label in (("rev-fourmeme-authority-probe", "opus", "first of two"), ("rev-fable-fourmeme-authority-probe", "fable", "second of two (Fable, after the 10 Dec 07:02 reset)")):
    research(rid, "BLOOM", model, f"CRITICAL review of the Four.meme authority probe ({label}; owner P8, C1)", f"""
    ## Why

    Owner pick C1 (9 Dec): Four.meme curve trading may open only with a pinned authority disclosure, the pause-on-change watcher and the P8 net-receipt preview, and P8 requires the probe `{FM}` to pass CRITICAL review by two fresh reviewers from different Claude models. This is the {label}. Do not read the other reviewer's report.

    ## What to check

    1. Re-run the probe's §3 reads yourself at a **new finalized block** on public BSC RPC (keyless, paced): EIP-1967 implementation/admin/beacon slots and `proxiableUUID()` of TokenManager V1, TokenManager2 and Helper3; `owner()` of each; the Safe's version, threshold, owners count, modules, guard; `_tradingFeeRate`; the `ROLE_DEPLOYER`/`ROLE_OPERATOR` holders. Report each value with block number, block hash and time, and say whether it matches §1.1-§1.5.
    2. Reproduce the FM1 simulation (`eth_simulateV1` or `eth_call` with state override, whichever the endpoint serves): the owner Safe can move TM2's native balance; a random address and the deploy-time EOA cannot. Quote the exact call data and result.
    3. Check §4's pause-on-change watch list for gaps: anything that could change who controls the curve reserves without tripping it.
    4. Verdict line first: `REVIEW fourmeme-authority-probe verified=<n>/<m> blocking=<n> watchlist-gaps=<n>`.
    """)

recon("spec-evm-venue-authority-watch", "opus", ["docs/venues/evm-authority-watch.md"], [],
      "Spec: venue-agnostic EVM authority watcher (proxy slots, code hashes, Safe config, wiring) that pauses a venue on change", f"""
      Owner picks C1 and A8/N6: a detected venue program or authority change pauses that venue and shows "unavailable: venue program changed" until a reviewed update. Four.meme showed a no-delay 3-of-7 Safe that can upgrade and withdraw curve reserves (`{FM}` §1, §4). Clanker, PancakeSwap and Uniswap have admin surfaces too. B8: EVM code later lives in one viem package after the import, so this is a spec only.""",
      f"""
      Write `docs/venues/evm-authority-watch.md`:
      1. What is watched per venue contract: EIP-1967 implementation/admin/beacon slots, runtime code hash, `owner()`, Safe threshold/owners/modules/guard, role holders, router/manager wiring; how each is read keylessly (`eth_getStorageAt`, `eth_getCode`, `eth_call`) at a finalized block.
      2. Baseline pinning (who approves a new baseline: a reviewed PR, never automatic), staleness bound, and the exact user-facing states (observed / unknown / unavailable; never "safe").
      3. The pinned authority disclosure text for Four.meme curve tokens from C1, and the same template for other venues.
      4. Interfaces only (TypeScript type sketches), matching the chain-aware read adapters spec `docs/venues/evm-read-adapters.md` on PR #60 (`git show origin/queue/spec-evm-venue-read-adapters-2026-12-09b:docs/venues/evm-read-adapters.md`).
      5. Acceptance tests a later implementation must pass, including a simulated upgrade and a Safe threshold change.""",
      subject=CI, risk="CRITICAL spec (authority); two reviewers")

research("res-fourmeme-impl-bytecode", "BLOOM", "opus", "Four.meme: read the public bytecode of the current implementations (FM3), reading only, no copying", f"""
    ## Question

    Close finding FM3 of `{FM}` as far as bytecode reading allows (P7-style: read only, never copy code into Bark). For the current TokenManager2, TokenManager V1 and Helper3 implementations, fetch runtime code with `eth_getCode` (public BSC RPC) and decode selectors and control flow (a local disassembler such as `evmasm`-style tooling you can run offline, or reasoning over opcodes). Confirm or refute: the `_authorizeUpgrade` guard (owner only?), the effects of `withdrawEth`/`migrate`/`collectFees`-like functions, the fee-rate setter and who may call it, and the factory's role-granting path. Label every conclusion "bytecode reading, not source verification" with the selector and offsets.
    """)

research("res-evm-free-log-sources", "BLOOM", "opus", "Free, terms-clean event-log sources for Base and BSC, including Four.meme's upgrade and role history (P9, FM4)", f"""
    ## Question

    Owner P9: qualify free RPC endpoints plus DexScreener/GeckoTerminal free tiers for BNB event data in one measured item; a paid plan comes back to Charlie with a price only if free paths fail. Measure, with paced keyless calls, which free public endpoints serve `eth_getLogs` over useful ranges on Base and BSC mainnet (max block range, rate limit, archive depth, error shapes), and use the best one to collect `Upgraded`, `AdminChanged`, `OwnershipTransferred`, `RoleGranted`/`RoleRevoked` for Four.meme TM1/TM2/Helper3/TRADING_FEES and the factory since block 41,983,675 (FM4 in `{FM}`). Also record Clanker v5 and Four.meme graduation events' availability. Read each endpoint's terms (commercial use, attribution, data redistribution) and quote the clauses. Start from `{R9}/res-evm-free-data-qualification.md` and `{R9}/res-evm-testnet-survey.md`.
    """)

research("res-launch-venue-fee-config", "BLOOM", "opus", "Launch venues under zero Bark fees: can partner and creator shares be 0 on Meteora DBC and Raydium LaunchLab? (C3, C7, R3/R7/Q8)", f"""
    ## Question

    Owner picks C3 and C7 (9 Dec): any Bark share of a venue fee is a Bark fee (0 by default). From the public IDLs and docs (no fee code, no sends), answer for Meteora DBC and Raydium LaunchLab: the allowed range of `creator_trading_fee_percentage` and what happens with partner = 0; whether DBC's 0.25% minimum base fee forces a non-protocol share to partner or creator (and the options: creator 100%, a venue/config where 0 is possible); LaunchLab `platform_fee_bps` = 0 behaviour, its protocol fee, and whether the 0.1% referral is added on top; post-migration Fee Key versus burn options and who receives LP fees. Give, per venue, the exact config that yields 0 Bark share and the fees the user still pays (disclosed, not zeroed: F2). Start from `{R9}/res-revenue-model-options.md` §2.5, §6 Q8 and BLOOM `docs/bark/backend/ZERO-FEE-CONFIG-INVENTORY.md`.
    """)

bloom("spec-alpha-wtp-metrics", "haiku", ["docs/bark/product/alpha-metrics/README.md"], "Private-alpha metrics: willingness to pay, feature usage and per-user AI and data cost (C2, O6)", f"""
    ## Why

    Owner picks C2 and O6: the private alpha stays free, measures willingness to pay and records metrics labelled "no target set". Source: `{R9}/res-revenue-model-options.md` §5 and finding R9.

    ## What to write

    1. The metric list: definition, unit, how it is collected, retention, and the privacy basis (data minimisation; nothing collected that the privacy map does not allow).
    2. Willingness-to-pay instruments (survey wording, price-point test for the two "Bark Pro" experiment points about $15 and $30/month), with the rule that no money is collected in the alpha.
    3. Per-user AI and data cost tracking, labelled "no target set" (O6).
    4. What stays always free (C5) so no metric nudges users away from safety surfaces.
    """)

bloom("legal-02-question-pack", "haiku", ["docs/bark/legal/QUESTION-PACK-2026-12-09.md"], "One dated legal question pack: subscriptions, VAT, AI-as-advice, sponsored slot, BNB/Base licences, data terms (B9, C7)", f"""
    ## Why

    Owner B9: Charlie sends legal questions to the existing legal team; C7 approved collecting them now. Three reports each list questions; merge them into one pack, de-duplicated, with no answers written in.

    Sources: `{R9}/res-revenue-model-options.md` §2 "Legal/licence" bullets and §6; `{R9}/res-bnb-licence-artefacts.md` §8; `{R9}/res-evm-free-data-qualification.md` (data terms findings E2/E6/E7/E13); `{R9}/res-base-venue-dossiers.md` (licence rows). Check BLOOM `docs/bark/recon-import/LEGAL-BRIEF.md` on `main` and do not repeat its twelve questions; reference them.

    ## What to write

    Numbered questions grouped by topic, each with: the exact clause or fact it rests on (quoted, with URL and access date), why Bark needs the answer, what it gates (private alpha, public launch, a venue, a data source), and the options Bark is considering. Plain English, one question per number.
    """)

bloom("spec-entitlements-free-floor", "opus", ["docs/bark/engineering/entitlements/README.md"], "Spec: entitlement model with an always-free floor; a plan never grants trading authority, rank or trust (C5)", f"""
    ## Why

    Owner pick C5 (9 Dec): warnings, evidence states (unknown, unavailable, observed), recovery, support, first-party alerts, creator AI assistance and basic trading and charting are never paid; a paid plan never gives rank, badges or trust signals. VISION: "A subscription ... grants no trading authority"; "payment does not imply expertise". C2: the first paid product is a "Bark Pro" subscription (later). Source: `{R9}/res-revenue-model-options.md` §2.1, §2.2, §5, §7.

    ## What to write

    1. Entities: plan, entitlement, quota, grant, revocation; how an entitlement check works and where it may never be consulted (consent, signing, recovery, warnings).
    2. The always-free list as a closed set, and a **fail-open-to-free** rule: if the entitlement service is unavailable, safety surfaces and free features still work; paid depth degrades, never safety.
    3. Invariants with acceptance tests: no entitlement changes trading authority, order limits, ranking, risk labels or trust badges; AI quota exhaustion never hides a warning.
    4. Audit log and privacy notes; what is out of scope until the payment rail is decided at the public-launch gate (C2/Q5).
    This is an auth/entitlement spec: CRITICAL, two reviewers.
    """)

research("res-grants-programmes", "BLOOM", "haiku", "Public ecosystem grant programmes for Solana, Base and BNB that fit Bark (C2 context)", f"""
    ## Question

    `{R9}/res-revenue-model-options.md` §2.6 left grants unresearched. List current public grant, accelerator and retro-funding programmes (Solana Foundation, Superteam, Base/Coinbase, BNB Chain/MVB, others) with: eligibility, amounts, obligations (equity, token, exclusivity, KYC), deadlines, and fit with Bark's rules (no custody, zero Bark fees, no paid promotion of rankings). Free sources only; no applications, no sign-ups.
    """)

# ================================================================= Base/BNB research and specs (B5-B8, P6-P9)
research("res-openfour-terms", "BLOOM", "haiku", "Four.meme openfour: mode terms, fee control, security review and licence for a Bark-branded integration", f"""
    ## Question

    Fetch `four-meme/openfour-docs` (GitHub) and Four.meme's public docs: what an integrator may build, the mode terms, who controls fees, the security-review process, the licence of any SDK or contract code, and anything that would conflict with Bark's rules (B1 no custody, B3 no platform fee by default, P7 no GPL code copied, P8 read-only first). Start from `{R9}/res-base-bnb-survey.md` if present, else `{R9}/res-bnb-venue-dossiers.md`.
    """)

research("res-evm-data-costs", "BLOOM", "haiku", "Price sheet for Base/BNB data and RPC providers, for Charlie (no sign-ups)", f"""
    ## Question

    Owner B7/P9: free sources first; a paid plan only comes back with a price. Build the price sheet now so the comparison is ready: Etherscan v2 tiers (note B3: Charlie will create one free key), Birdeye, GeckoTerminal Pro, DexScreener, QuickNode, Alchemy, Ankr, Chainstack and dRPC for Base and BSC: price per month, request/compute limits, archive and `eth_getLogs` limits, websocket support, terms on commercial use and redistribution. Public pricing pages only, with access dates; unknown stays unknown.
    """)

bloom("res-evm-address-pin", "opus", ["docs/bark/knowledge/evm-addresses/README.md", "docs/bark/knowledge/evm-addresses/addresses.json"], "Pinned contract addresses for the Base and BNB venues and their testnets, each with source and verification", f"""
    ## Why

    B6/P6: dossiers name venues but several addresses conflict or are unpinned (DV-01 Quoter conflict, DV-08 generation labels, DV-12 hook, DV-21 testnet). Sources: `{R9}/res-base-venue-dossiers.md`, `{R9}/res-bnb-venue-dossiers.md`, `{R9}/res-evm-testnet-survey.md` §1, `{R9}/res-bnb-licence-artefacts.md`.

    ## What to write

    `addresses.json`: one record per contract `{{chainId, venue, role, address, source URL, accessedAt, verifiedAt (Sourcify match id or "unverified"), deployer, codeHash, proxy: implementation slot value or null}}`, for Base (8453), Base Sepolia (84532), BSC (56) and BSC testnet (97). Check each address yourself with keyless `eth_getCode` / `eth_getStorageAt` at a recorded block. `README.md`: how the file was built, the conflicts resolved (with evidence) and the ones left open.
    """)

bloom("res-base-licence-register", "opus", ["docs/bark/knowledge/licences/base-venues.md"], "Per-file licence register for the Base venues, including the Clanker v5 MIT-versus-BUSL reconciliation (6 Dec #6, P7)", f"""
    ## Why

    6 Dec #6: programme-specific licence clearance, licence and artefact hash recorded before any use. P7: invoke only for GPL venues. The Base dossier left DV-04 (Clanker bundle), Uniswap BUSL files, Aerodrome gauges, Zora and Flaunch open, and the testnet survey left T9 (Clanker v5: MIT only, or mixed BUSL/UNLICENSED?). Sources: `{R9}/res-base-venue-dossiers.md`, `{R9}/res-evm-testnet-survey.md` (T9), `{R9}/res-licence-evidence-gaps.md` (method).

    ## What to write

    Per venue and contract: Sourcify match id (or verified-source URL), per-file SPDX counts, the licence text's URL and hash, bundle hash, and a status (clear to invoke / clear to read / blocked / unknown). Resolve T9 file by file on both chains. Questions for legal go to a short final list (they will join the legal pack).
    """)

bloom("res-bnb-licence-register", "haiku", ["docs/bark/knowledge/licences/bnb-venues.md"], "Per-venue licence register for the BNB venues, from the 9 Dec licence report", f"""
    ## Why

    `{R9}/res-bnb-licence-artefacts.md` holds the evidence (§1-§5: SPDX counts, Sourcify match ids, bundle hashes, npm integrity, posture) but as a report outside the repo. Owner 6 Dec #6 and P7 need it as a reviewed register next to the Base one.

    ## What to write

    Transcribe §1-§6 into a register with the same columns as `docs/bark/knowledge/licences/base-venues.md` if it exists on `main` (else: venue, contract, chain, source match id, per-file SPDX counts, licence URL + hash, bundle hash, status). Copy no code. Keep D14 (unverified testnet/TM1 contracts) as "unknown" with the reason.
    """)

bloom("spec-evm-fee-disclosure", "opus", ["docs/bark/engineering/evm-fee-disclosure/README.md"], "Spec: component-level fee disclosure for Base and BNB venues (unknown is never 0; F2, F5, B3, B5)", f"""
    ## Why

    F5: an unreported venue fee shows as "unknown", never 0 bps. F2: venue, LP and network fees are disclosed, not zeroed. B5: Base and BNB trade through existing venues with their fees disclosed. Venues encode fees differently: Uniswap v4 hook and protocol fees (DV-05) and sentinels (DV-06), Clanker splits, Four.meme 1% trading fee and launch fee, PancakeSwap v2/Infinity, Aerodrome, Base L1 data fee. Sources: `{R9}/res-base-venue-dossiers.md`, `{R9}/res-bnb-venue-dossiers.md`, `{R9}/res-fourmeme-authority-probe.md` §1.4, BLOOM `docs/bark/engineering/cost-disclosure/` on `main` (the Solana all-in cost spec): match its model.

    ## What to write

    Per venue: each fee component, where it is read (contract, field, event), its unit (rate or amount), how unknown/unavailable/observed are shown, and which ones are disclosed before consent. Include network fees and the Base L1 data fee as amounts. No fee code and no Bark fee (C3: any Bark share is 0).
    """)

bloom("spec-evm-finality-outcome", "opus", ["docs/bark/engineering/evm-finality/README.md"], "Spec: per-chain finality labels and the unknown-outcome flow on Base and BNB (6 Dec #7, B2)", f"""
    ## Why

    6 Dec #7 and B2: "Outcome unknown. Don't retry." Bark may let the user close an attempt only after proving the transaction can no longer land and did not execute. EVM chains differ from Solana: nonces, replacement transactions, reorg depth, `safe`/`finalized` tags on Base (OP stack, L1 data) and BSC (fast finality). Sources: `{R9}/res-evm-testnet-survey.md`, `{R9}/res-base-venue-dossiers.md` (DV-16), BLOOM `docs/bark/engineering/order-contract/` on `main` (B1/B2 order contract).

    ## What to write

    Per chain: finality stages and their user wording, the evidence that a transaction can no longer land (nonce consumed by another tx at finality, deadline passed at a finalized block), how "did not execute" is proven, replacement/cancel handling, and timing bounds. Map to the order contract's states. Acceptance cases a later implementation must pass.
    """)

research("res-base-watchlist-recheck", "BLOOM", "haiku", "Base watch-list recheck: Flaunch source and addresses, Virtuals licence and fee recipients, Aerodrome docs (DV-09)", f"""
    ## Question

    `{R9}/res-base-venue-dossiers.md` left Flaunch contract source and addresses, Virtuals licence and fee recipients, and Aerodrome documentation (DV-09) unresolved. Retry from primary sources (GitHub repos, official docs, Sourcify, keyless `eth_getCode`), record what changed since 9 Dec, and say per item: resolved (with evidence) or still unknown (with the attempts made).
    """)

research("res-evm-source-coverage-sample", "BLOOM", "haiku", "Sample 50 recent Clanker v5 and Four.meme tokens: source verification, safety-field completeness and pool data coverage", f"""
    ## Question

    `{R9}/res-evm-free-data-qualification.md` proposed a measured sample. Pick 25 recent Clanker v5 tokens on Base and 25 recent Four.meme tokens on BSC (from public, keyless sources; record how they were picked). For each: Sourcify hit, GoPlus field completeness (which risk fields are present, missing or null), GeckoTerminal/DexScreener pool presence and data lag. Summarise hit rates and map gaps to Bark's unknown/unavailable/observed states (missing never reads as safe).
    """)

research("res-bsc-testnet-read-path", "BLOOM", "haiku", "BSC testnet: can a block scan on the official RPC replace eth_getLogs for rehearsal reads? (P6)", f"""
    ## Question

    P6: BNB rehearsals run on local BSC forks and BSC testnet (PancakeSwap v2 and Infinity), no spend. Measure whether a block scan (`eth_getBlockByNumber` with full transactions plus receipts) on the official BSC testnet RPC keeps up with the chain within free rate limits, versus `eth_getLogs`. Record rates, error shapes and the block lag reached. Source context: `{R9}/res-evm-testnet-survey.md`.
    """)

# ================================================================= licence evidence (O7, B9)
LG = f"{R9}/res-licence-evidence-gaps.md"
bloom("licence-evidence-record", "haiku", ["docs/bark/recon-import/LICENCE-EVIDENCE.md"], "Import: reviewed licence evidence table for the retained excerpts (O7, B9)", f"""
    ## Why

    `{LG}` section 1 holds, per retained excerpt, the path, upstream commit, licence URL, read date, hash match and status, plus the Wayback URL for the vanished pump repository. Legal (B9) and the O7 retained register need it as reviewed evidence in the repo. Touch no retained excerpt bytes.

    ## What to write

    The section 1 table, re-checked: re-fetch each licence URL and upstream file, recompute the hash, update read dates, and mark any change since the report.
    """)

bloom("legal-01b-q8-q9-evidence", "opus", ["docs/bark/recon-import/LEGAL-BRIEF.md"], "Legal brief: reword questions 8 and 9 with the licence-evidence findings", f"""
    ## Why

    `legal-01` merged (BLOOM #81). `{LG}` shows question 8 should describe a reconstruction, not a mirror (the upstream returns 404), and question 9 should give the per-group status: unknown / declared GPL / contradictory MIT vs CC-BY / Meteora ToS / GPL Solana docs.

    ## What to do

    Edit only questions 8 and 9 of `docs/bark/recon-import/LEGAL-BRIEF.md` on `main` (and any summary line that restates them), citing `{LG}` sections. Do not change the other ten questions.
    """)

recon("licence-retained-register-rows", "opus", ["docs/licences-retained.json"], ["gate-licence-r2"],
      "Retained-excerpt register: list every retained third-party file by path and licence status (O7)", f"""
      O7 (9 Dec): after the import the licence gate covers the whole tree and fails closed; retained research excerpts are listed by path and licence in a "retained, not shipped" register that only Charlie's merge changes; unknown fails. `{LG}` lists 39 files with statuses `unknown`, `declared:GPL-3.0`, `MIT|CC-BY-4.0 (conflicting)`, `GPL-3.0`, `restricted:ToS` and `MIT (reconstruction; upstream unavailable)`. The register file and its schema arrive with PR #56 (gate-licence-combined-scope).""",
      """
      1. Read the schema of `docs/licences-retained.json` and the gate that reads it on the trunk after #56 merged.
      2. Add one entry per file in the report's list, with the exact status strings, the evidence URL and read date. Do not mark anything cleared: legal answers (B9) decide that later.
      3. Show the gate's output before and after; entries with an unknown status must still make the combined-tree check fail closed where the gate says so (report the exact behaviour).""",
      subject=CI)

recon("bags-venues-idl-notice-ccby", "haiku", ["packages/venues/idl/NOTICE", "packages/frontier-solana/LICENSE.raydium-docs-v1", "docs/licences.md"], ["gate-licence-r2"],
      "Record the Raydium docs-v1 CC-BY-4.0 statement and attribution next to the MIT label", f"""
      `{LG}` finding 5: the docs-v1 source carries a CC-BY-4.0 statement, but the repo labels it MIT only. 6 Dec #11 (A): factual reference with attribution and exact licence verification.""",
      """
      1. Add the CC-BY-4.0 statement with its attribution line and source URL (access date) to `packages/venues/idl/NOTICE` and the notes of `packages/frontier-solana/LICENSE.raydium-docs-v1`, next to the existing MIT label; remove no existing text.
      2. Update `docs/licences.md` only through its generator if the licence gate requires it; run the licence gate.""",
      subject=CI)

recon("spec-bnb-licence-gate-rules", "opus", ["docs/runbooks/licence-gate-evm.md"], ["gate-licence-r2"],
      "Spec: licence-gate rules for EVM venue artefacts (BUSL, GPL, AGPL, UNLICENSED, missing SPDX block; invoke-only list)", f"""
      P7: GPL venues are invoke-only; 6 Dec #6: licence and artefact hash recorded before any use; O7: the gate fails closed. `{R9}/res-bnb-licence-artefacts.md` §9 proposed gate rules for EVM artefacts (Solidity sources, npm SDKs, ABIs).""",
      """
      Write `docs/runbooks/licence-gate-evm.md`: which artefact kinds the gate sees (ABI JSON, SDK packages, copied Solidity), the blocking licences (BUSL-1.1, GPL-*, AGPL-*, UNLICENSED, missing SPDX) and when an "invoke only" entry is allowed, the register fields, and test cases a later gate change must pass. Spec only: no gate code (G10: one gate family per PR, later).""",
      subject=CI)

# ================================================================= CI and docs hygiene (bark-recon)
research("research-14-hosted-ci-durations", "bark-recon", "haiku", "CI job durations against timeouts, per job, on the self-hosted runners", f"""
    ## Question

    `{R8}/research-07-ci-gate-inventory.md` finding 10: compare real per-job durations of the 8 CI contexts with `timeout-minutes` in `.github/workflows/ci.yml` and `ci-optional.yml`. Use `gh run list`/`gh run view --json jobs` for the last 100 runs on bark-recon (read-only), give p50/p90/max per job and the queue wait, and flag any job within 30% of its timeout. Note that runners moved to user `bark-ci` on 9 Dec 01:00.
    """)

recon("docs-06-base-ref-recipes", "haiku", ["docs/frontier-boundary.md", "docs/runbooks/base-ref.md"], [],
      "Docs: origin/main is not the trunk's ancestor before the import; local gate recipes with BARK_COMMIT_SCOPE_BASE", f"""
      `{R9}/research-13-base-ref-trunk-alignment.md` F4-F6 and P2: several local recipes assume `origin/main`, which is not an ancestor of the trunk until the import, so local runs of history gates give false reds. `{R8}/research-07-ci-gate-inventory.md` finding 2: the docs never say which commit forms gate 11 classifies (`review(...)`, `fix(review-<id>)`, `ci(<id>)`, merge commits).""",
      """
      1. New `docs/runbooks/base-ref.md`: the trunk is `frontier/round3b-2026-12`; exact local commands with `BARK_COMMIT_SCOPE_BASE=origin/frontier/round3b-2026-12`, `BARK_BASE_REF`, and the openapi trunk check; the changelog recipe from research-13 §4; the commit subjects gate 11 accepts and how the queue's areas file is used.
      2. One short pointer paragraph in `docs/frontier-boundary.md`.
      Docs only. Do not touch `docs/ci.md` (PR #53) or the secret-scan runbook (PR #44).""",
      subject=CI)

recon("docs-05c-readme-example-boundary", "haiku", ["README.md"], ["fold-12b-astra-trunk-merge"],
      "README: fix the example imports, add the devnet-only caveat, label the layout excerpt", f"""
      `{R8}/research-05-doc-vs-code-drift.md` F3, F4, F8: the README example imports `formatAmount` from `@bark/pumpfun` (it lives in `@bark/solana`) and uses `quoteBuyWithBudget` without importing it; the live-endpoint section lacks the devnet-only caveat; the layout excerpt is unlabelled. README is a generated-count document #11/#12 also change, so this runs after both folds (Q2).""",
      """
      1. Fix the imports so the example compiles against the trunk's exports (check with a scratch `.ts` file under `$TMPDIR` and `npx tsc --noEmit`, then delete it).
      2. Add the devnet-only caveat and a devnet example to the live-endpoint section; no CLI code change (`mainnet-01` stays gated, Q8).
      3. Label the layout excerpt. Keep the generated count lines byte-identical except where `node scripts/counts.mjs --write` changes them.""",
      subject=CI)

# ================================================================= protected / money follow-ups (Opus instead of Fable)
recon("secrets-03-url-error-redaction", "opus", ["packages/solana/src/ws.ts", "packages/solana/test/", "packages/venues/src/http.ts", "packages/venues/test/", "docs/audit/protected-changes.md"], [],
      "Error messages from the RPC websocket and HTTP clients carry only the host, never the full URL (API keys in query strings)", f"""
      `{R8}/research-08-secret-and-env-handling-audit.md` F4: `packages/venues/src/http.ts` throws `"Request failed for " + url` and `packages/solana/src/ws.ts` logs the full URL; a provider URL with `?api-key=` would leak into logs and error reports. Both files are protected. Related TODO AUD-113 (`http.ts`).""",
      """
      1. Failing tests first: an error from each client, given a URL with credentials in the query string or user-info, must not contain them.
      2. Reduce diagnostics to scheme + host (+ path without query), matching `ReadTransportError`'s shape; optionally reject a `baseUrl` with embedded user-info in `JsonHttpClient` with a clear error.
      3. No behaviour change on the request path itself (same retries, same timeouts).""",
      protected=True, risk="CRITICAL (credentials, protected paths); two reviewers")

recon("test-runner-01-evidence-faults", "haiku", ["packages/runner/test/market.test.ts", "packages/runner/test/runner.test.ts"], [],
      "Runner tests: evidence sanitisation, one-shot fetch gaps, failed loops and stop-with-failed-write", f"""
      `{R8}/research-02-test-gap-execution-orders.md` F7-F10, F13 (proposal test-03): `fetchEvidence` sanitisation (including the `fetch-unresolved` downgrade), the one-shot unknown fetch gap and reset, `loopFailed: true`, stop with a failed evidence write, invalid last-trade price suppression, empty-mint graduation edge. `packages/runner/src/market.ts` is protected (F17): do not touch any source.""",
      """
      Add the checks as subtests inside existing top-level tests of the two files listed (no new top-level tests, no new files). If a file listed does not exist, use only the one that does. Where today's code fails a guarantee, write a labelled characterization (`// characterization, not qualification: <finding>`) and list it in the PR text.""",
      test_only=True)

recon("pumpswap-01-sol-base-orientation", "opus", ["packages/pumpswap/src/decode-transaction.ts", "packages/pumpswap/test/decode-transaction.test.ts", "packages/pumpswap/test/decoder-contracts.synthetic.test.ts"], ["fold-11b-sol-trunk-merge"],
      "PumpSwap decoder: handle or refuse SOL-base pools (price and side would invert)", f"""
      `{R8}/rev-11-sol-round4-review.md` rev11-002 and `{R8}/research-03-test-gap-pump-decoders.md` F1: the decoder assumes the quote mint is SOL; a pool with SOL as base would invert price and buy/sell side. Money-adjacent: wrong side or price misleads users.""",
      """
      1. Synthetic SOL-base fixture and failing test first.
      2. Either decode orientation correctly (detect which mint is SOL/WSOL and derive side and price accordingly) or refuse such pools with an explicit, tested "unsupported pool orientation" result: never a silently inverted trade.
      3. Keep every existing decoder contract test passing.""",
      risk="money-adjacent; two reviewers")

recon("oracle-01-dbc-migration-clamp", "opus", ["packages/frontier-curve/src/model.synthetic.ts", "packages/frontier-curve/test/", "docs/oracles/f2-diffs.synthetic.json", "docs/oracles/round4-diff-index.synthetic.json", "scripts/oracle-diff-round4.mjs", "docs/audit/protected-changes.md"], ["fold-11b-sol-trunk-merge"],
      "Test oracle: clamp the synthetic DBC sqrt price at the migration boundary (R4-ORACLE-001)", f"""
      `{R8}/rev-11-sol-round4-review.md` rev11-006 / R4-ORACLE-001: the synthetic DBC model overshoots the migration boundary, producing a 40-row disagreement cohort that is an oracle bug, not an engine bug. Owner N8: test-only oracles are allowed; they are not qualification artefacts. P1b: the oracle follows the merged fail-closed refusal (money-curve-001).""",
      """
      1. Clamp the synthetic sqrt price at the migration boundary as the venue does; show the cohort count drops to 0 and no other diff row changes.
      2. Regenerate the two oracle JSON files with `scripts/oracle-diff-round4.mjs`; record the protected row for `packages/frontier-curve/`.
      3. No engine (production) change.""",
      protected=True, risk="CRITICAL (frontier-curve, protected); two reviewers")

recon("oracle-02-diff-id-ratchet", "haiku", ["scripts/oracle-diff-round4.mjs", "docs/oracles/round4-diff-index.synthetic.json", "docs/oracles/staged/test/round4-diff.test.ts"], ["fold-11b-sol-trunk-merge", "oracle-01-dbc-migration-clamp"],
      "Oracle diff index: pin the disagreeing id sets, not just their counts (rev11-005)", f"""
      `{R8}/rev-11-sol-round4-review.md` rev11-005: the round-4 diff index pins only counts, so a swapped set of disagreeing ids with the same count passes. Money oracle: Haiku implements, Opus reviews (9 Dec 02:00).""",
      """
      Pin the sorted id set per disagreement class (or a sha256 of it) in the index, make the check compare sets, and add a test where a same-count different-set change fails.""",
      subject=FIX)

recon("prot-12-controller-deposit-dust", "opus", ["programs/bark-liquidity-controller/", "programs/bark-settlement/elf.localnet.sha256", "packages/frontier-liquidity/test/controller.localnet.mjs", "packages/frontier-liquidity/src/controller.synthetic.ts", "docs/frontier/liquidity-controller-and-lp-locks.md", "docs/audit/protected-changes.md"], ["prog-01-seal-deposit-cancel"],
      "Liquidity controller: dust sent to the fee reserve between seal and deposit must not break or skew the deposit (rev12-w-004)", f"""
      `{R8}/rev-12b-astra-onchain-review.md` rev12-w-004 and `{R8}/rev-12d-programs-web-review.md` w-003 test: anyone can send dust to the controller's reserve accounts after seal, which today makes the deposit's empty-vault check fail (griefing) or skews accounting. O3: the deposit's empty-vault check stays; prog-01 adds the creator-signed cancel first.""",
      """
      1. A localnet test that dusts the fee reserve between seal and deposit, failing first.
      2. The smallest program change that keeps O3's intent (no deposit into a vault that holds user funds) while dust cannot block or skew it; document the rule in the liquidity-controller doc.
      3. Re-pin the ELF digests; record protected rows. Localnet only.""",
      protected=True, risk="CRITICAL (on-chain program); two reviewers")

recon("test-solana-01-launchlab-layout-bytes", "opus", ["packages/frontier-solana/test/", "scripts/frontier/launchlab-observed.mjs", "docs/audit/protected-changes.md"], ["fold-12b-astra-trunk-merge"],
      "LaunchLab decoding: recorded account bytes, field-order assertions and the three-row conduct case (rev12-w-006, w-007)", f"""
      `{R8}/rev-12b-astra-onchain-review.md` rev12-w-006 and w-007: LaunchLab layout tests use hand-built buffers, so a field-order mistake in the decoder and the fixture cancels out. Public devnet reads only.""",
      """
      1. Record real devnet account bytes once with `scripts/frontier/launchlab-observed.mjs` (public RPC, keyless) and commit them as a fixture with slot, signature and observation date.
      2. Assert every field offset against the recorded bytes; add the three-row conduct case from the review.
      3. Record the protected row for `packages/frontier-solana/`.""",
      protected=True, test_only=True, risk="on-chain decode; two reviewers")

recon("web-01-sell-risk-states", "opus", ["apps/web/src/sell-risk.synthetic.tsx", "apps/web/test/screens.test.ts", "docs/audit/protected-changes.md"], ["fold-12b-astra-trunk-merge"],
      "Sell-risk screen: test every branch and keep \"not simulated\" separate from \"could not be simulated\" (w-005, w-006, w-012)", f"""
      `{R8}/rev-12d-programs-web-review.md` w-005, w-006, w-012: the sell-risk screen merges "not simulated" and "could not be simulated", and duplicates the classifier's sentences. VISION: unknown, unavailable and observed stay separate; missing evidence never reads as safe. This is a test-and-honesty fix to an existing synthetic screen, not new UI work.""",
      """
      1. Tests for every branch of the screen's state mapping, failing first where the two states merge.
      2. Separate the two states, reusing the classifier's type and sentences instead of copies.
      3. Record the protected row for `apps/web/`.""",
      protected=True)

recon("exec-aud006-hold-and-contradiction", "opus", ["packages/execution/src/order-state.ts", "packages/execution/test/order-state.test.ts", "docs/audit/protected-changes.md"], ["fold-12b-astra-trunk-merge", "prot-01-execution-state-lows"],
      "Order state: surface a landed status after an absence release, hold orders that share recovery terms, bind consent to a quote (rev12-w-007/008/009/017)", f"""
      `{R8}/rev-12a-astra-money-review.md` rev12-w-007, -008, -009, -017 on #12's AUD-006 code: after an "absence" release a later landed status is lost; two orders sharing recovery terms are not held together; consent is not bound to the quote it was given for. 6 Dec #7 and B2: "Outcome unknown. Don't retry."; close only after proof it cannot land and did not execute; fresh consent.""",
      """
      Failing tests first for each finding, then the smallest change in `order-state.ts`. Keep every AUD-006 behaviour the trunk already has. Record the `whole:packages/execution/` and region rows.""",
      protected=True, risk="CRITICAL (execution, money path); two reviewers")

recon("ledger-trade-witness-required", "opus", ["packages/frontier-ledger/src/session.ts", "packages/frontier-ledger/src/trade-earning.ts", "packages/frontier-ledger/test/", "docs/audit/protected-changes.md"], ["fold-12b-astra-trunk-merge"],
      "Ledger: the creator-leg witness check becomes mandatory and tied to the sheet rate (rev12-w-010)", f"""
      `{R8}/rev-12a-astra-money-review.md` rev12-w-010: the creator-leg check in trade earnings is optional, so a trade without the witness is booked. Use the trunk rounding rule (owner A2: the trunk rule stays live; A66's notional rule is a non-default candidate). No fee amount, rate or split change: 0% must stay valid on every path (F1 B, F3, N6).""",
      """
      Failing test first; make the witness mandatory and checked against the sheet rate in force (including a 0% sheet); a trade without it is refused with a clear reason, never booked. Record protected rows.""",
      protected=True, risk="CRITICAL (ledger, money path); two reviewers")

recon("reconcile-alert-outcome", "opus", ["packages/frontier-reconcile/src/alerts.synthetic.ts", "packages/frontier-reconcile/test/alerts.synthetic.test.ts", "docs/audit/protected-changes.md"], ["fold-12b-astra-trunk-merge"],
      "Reconcile alerts: a failed transaction never reads as \"finalized\" without its outcome (rev12-w-011)", f"""
      `{R8}/rev-12a-astra-money-review.md` rev12-w-011: the alert text says "finalized" for a transaction that finalized as failed. 6 Dec #14 first-party alerts must be truthful ("your transaction finalized" only with its outcome).""",
      """
      Failing test first; alerts carry the outcome (succeeded / failed / unknown) with finality; never a bare "finalized". Record protected rows.""",
      protected=True)

research("localnet-12-rerun", "bark-recon", "haiku", "Run the full localnet suite on the trunk after the #12 fold and report", f"""
    ## Question

    `{R8}/rev-12a-astra-money-review.md` proposed it: #12 changed the settlement and migration localnet scripts and the review never ran them. On the trunk after fold-12b merged, run `npm run build` and `npm run test:localnet` (local validator only; no devnet, no keys beyond the harness's throwaway ones) in your worktree, twice. Report each step's result, timing, flakes and the first error of any failure, and compare with `{R8}/research-09-localnet-harness-audit.md`.
    """, depends=["fold-12b-astra-trunk-merge"])

recon("localnet-02-pin-consistency-test", "opus", ["packages/frontier-liquidity/test/pins.synthetic.test.ts", "docs/package-index.md", "docs/audit/protected-changes.md"], ["fold-12b-astra-trunk-merge"],
      "Offline test: program ELF pins and cross-program constants agree with the harness, so drift fails required CI", f"""
      `{R8}/research-09-localnet-harness-audit.md` F7: the receipt program's ELF pin and the C programs' cross-program constants are checked only in the opt-in localnet suite, so drift passes required CI.""",
      """
      1. New offline test file `packages/frontier-liquidity/test/pins.synthetic.test.ts` (one top-level test with subtests): receipt ELF pin (`programs/*/elf.localnet.sha256`) equals the harness's `localReceiptProgram`; C cross-program constants equal the harness fixture-ID derivation (`packages/frontier-wallet/src/transaction.ts`, read-only).
      2. Regenerate `docs/package-index.md` with `node scripts/index.mjs --write` for the new test (this item's areas list it) and record the protected row for `packages/frontier-liquidity/`.""",
      protected=True, test_only=True)

recon("localnet-03-zero-fee-fixture", "opus", ["packages/frontier-liquidity/test/", "packages/frontier-settlement/test/", "docs/audit/protected-changes.md"], ["fold-12b-astra-trunk-merge", "localnet-02-pin-consistency-test"],
      "Localnet: admission to claim to settlement with a 0% fee configuration, configuration only (Q13, F1)", f"""
      `{R8}/research-09-localnet-harness-audit.md` F12. Q13: the devnet rehearsal uses 0% fees as configuration only; F1 (B): 0% is the default profile. Prove the mechanics locally first. No fee code change: configuration and fixtures only.""",
      """
      Add config-only fixture variants (accrued = 0, all Bark components 0%) and run admission → claim → settlement on localnet; assert no division-by-zero, no stranded amount (O5), claims of 0 behave as the zero-amount claim drill (R5). Add checks as subtests of existing top-level tests. Record protected rows.""",
      protected=True, test_only=True, risk="money-adjacent; two reviewers")

# ---------------------------------------------------------------- write
rows = []
for it in ITEMS:
    open(f"{HOME}/prompts/{it['id']}.md", "w").write(it["body"])
    rows.append("\t".join([it["id"], it["repo"], "@trunk", it["model"], it["id"] + ".md", it["areas"], it["depends"], it["subject"], it["title"], it["adopt"], it["kind"]]))
open(f"{HOME}/planner/batch12-2026-12-09.tsv", "w").write("#id\trepo\tbase\tmodel\tprompt_file\tareas\tdepends\tcommit_subject\ttitle\tadopt\tkind\n" + "\n".join(rows) + "\n")
from collections import Counter
print(len(ITEMS), "items", Counter(it["model"] for it in ITEMS), Counter(it["kind"] for it in ITEMS))
