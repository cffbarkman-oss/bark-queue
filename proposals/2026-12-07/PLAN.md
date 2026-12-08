# Queue proposal 2026-12-07: plan

Planner: Opus 5.5 (xhigh). Files only; no repository was changed, nothing was pushed, and no PR was touched.

**Totals:** 38 items, 17 READY and 21 HOLD. Detail is under [Totals](#totals).

## Method

The work started from the Claude review of bark-recon round3b (`74c3c9a5`):

- the 10 slice reports on `origin/review/claude-r3b-2026-12`, with 148 findings: 16 high, 46 medium, 65 low and 21 info;
- `claude-review/FIX-PLAN.md`;
- the six review-fix batches already in `queue.tsv`.

Every finding not owned by an rf batch was triaged with the owner rule "frequency × severity < 5 → file only". Each remaining finding was grouped into an item of about 30–60 minutes that owns its files exclusively.

For each candidate I read the trunk source (`origin/frontier/round3b-2026-12`) to check three things:

- **Protected paths and regions:** `docs/audit/protected-regions.json`.
- **Commit-scope rules:** after PR #17, only `fix(review-…)`, `review(…)` and `ci(…)` subjects pass, plus Sol/Astra prompt ids.
- **Generated-document traps** that collide with open PRs #11/#12:
  - `scripts/index.mjs`, which counts top-level tests and exports;
  - `review-surface.mjs`, which pins env and filesystem lines, parser names and primitives;
  - `frontier-todos.mjs`, which pins TODO lines;
  - `privacy-data-map.mjs`, which lists stored collections.

Items that can be done without touching any of those went to READY, with explicit line-position rules. Items in protected code, items needing a commit class, items needing #11/#12 folded or an owner answer, and all volume-model items went to HOLD.

The model split follows the 20:24 routing:

- **fable:** money, signing, on-chain and authority work.
- **opus:** non-money code and all specs.
- **volume:** routine fixes.

BLOOM items are read-only research documents that prepare the import and the open owner decisions. Each writes exactly one new file under `docs/bark/recon-import/` or `docs/bark/backend/`. UI work is excluded.

## Groups

The **Status** column gives counts: READY / HOLD.

| Group | Items | Status | Repo | Model | What it achieves |
| --- | --- | --- | --- | --- | --- |
| rpc | 1 | 1 / 0 | bark-recon | fable | `SolanaRpc` cannot send writes or retry them, and cannot leak a keyed URL. Malformed replies fail instead of reading as "empty". |
| import | 3 | 3 / 0 | BLOOM | opus | Decision-ready plan, gate inventory and findings register for consolidating bark-recon into BLOOM (owner 7 Dec 16:14/16:44 #1). |
| quote | 1 | 1 / 0 | bark-recon | fable | Cost disclosures reject negative units and zero denominators. |
| pnl | 1 | 1 / 0 | bark-recon | fable | PnL, leaderboard, wallet route and card never net different quote assets; `oversold` is shown. |
| venues | 2 | 2 / 0 | bark-recon | opus | Correct CLMM status byte, unknown GoPlus fee/hook stays unknown, Jupiter v1 quote bound to the request, provider URLs validated, no invented decimals. |
| decisions | 1 | 1 / 0 | BLOOM | opus | Map of bark-recon's 26 open questions to the 5–7 Dec answers, without releasing any fence. |
| fees | 1 | 1 / 0 | BLOOM | opus | Read-only inventory of 0% fee support (zero-fee goal, 7 Dec 17:22); no fee code changed. |
| runner | 1 | 1 / 0 | bark-recon | opus | One unpriced trade no longer kills a mint's chart; the journal refresh bound applies to the tail. |
| server | 1 | 1 / 0 | bark-recon | opus | Anonymous floods cannot starve everyone; honest chart-unavailable and stale answers; `no-store` on order reads. |
| cli | 2 | 1 / 1 | bark-recon | opus / volume | Real units and control-character-safe CLI output (READY); `status` works on the real tree (HOLD, volume). |
| embed | 1 | 1 / 0 | bark-recon | opus | Embed tokens get a lifetime cap and a minimum secret length. |
| webhooks | 1 | 1 / 0 | bark-recon | opus | Finished deliveries no longer fill the queue; each attempt is signed at its own time. |
| routes | 1 | 1 / 0 | bark-recon | opus | API keys re-checked with a fresh clock before a write takes effect. |
| devnet | 2 | 1 / 1 | BLOOM / bark-recon | opus / fable | Capped-wallet devnet end-to-end rehearsal: spec (READY), dry-run-first script (HOLD). |
| recovery | 1 | 0 / 1 | bark-recon | fable | Task 004 buy/sell "outcome unknown" fixtures in the harness. |
| mainnet | 1 | 0 / 1 | bark-recon | opus | No silent mainnet reads in the watcher, CLI or research scripts. |
| prot | 11 | 0 / 11 | bark-recon | fable | Review fixes inside protected paths: execution, txbuilder/simulate, auth, Jupiter v2, launch, rewards, frontier journals, localnet/programs, wallet/embedded, WebSocket, verify-chain. |
| gates | 2 | 0 / 2 | bark-recon | opus | Owner answers recorded in the decision register with no fence release; CI runs the C programs' property harness. |
| project / intel / honesty / harness | 4 | 0 / 4 | bark-recon | volume | Look-alike token text, sentiment/look-alike checks, honest empty metrics and unknown costs, honest harness assertions. |

READY items are listed in priority order in `queue-ready.tsv`. The order is:

1. money/safety risk reduction and unblocking the BLOOM import (rpc-01, import-01/02, quote-01, pnl-01, venues-01, decisions-01, fees-01);
2. correctness (runner-01, server-01, cli-01, venues-02);
3. hardening (embed-01, webhooks-01, routes-01);
4. docs/spec (import-03, devnet-01).

## Overlap check

Script: `evidence/overlap_check.py`, run with `python3 -I`. Output: `evidence/overlap-check.txt`.

The script reuses `bqueue.py`'s area semantics verbatim (`is_glob`, `lit`, `area_overlap`, `file_in_area`) and the runner's open-PR rule from `item_reason`. Under that rule, only PRs whose base or head is the item's trunk count, and the `settings.json` ignore lists apply.

Open-PR file lists were saved on 7 Dec with `gh pr view <n> --json files` as `evidence/pr1-files.txt` … `pr14-files.txt` and `evidence/bloom-pr50-files.txt` / `bloom-pr54-files.txt`.

Results:

- **bqueue's own validator:** `validate_rows`, imported read-only. It reports 0 errors for `queue-ready.tsv`, and 0 errors for `queue-hold.tsv` checked after the READY ids. The hold file gives 132 warnings, and all of them are non-adjacent pairs in the `protected-changes.md` chain; the last line of `overlap-check.txt` confirms this. Add `queue-ready.tsv` first, then `queue-hold.tsv` with `--hold`, because HOLD rows depend on READY ids.
- **Format:** all 38 rows have 10 columns, valid ids, `@trunk`, `adopt = -`, a prompt file, and known `depends`. Every HOLD title has `[HOLD: …]`. Every volume item is held. Every READY bark-recon item uses `fix(review-<id>)`.
- **Against the six rf batches:**
  - Every overlap with an rf batch is covered by a direct `depends`: prot-01/03/04/05/09/10/11, mainnet-01, gates-01, routes-01 and intel-01.
  - No READY item overlaps an rf batch except routes-01, which depends on rf-lexical-filter.
- **Between new items:** 0 uncovered overlaps.
  - pnl-01 → server-01 → prot-01 share `packages/server/src/server.ts`, with direct `depends`.
  - cli-01 → mainnet-01 and cli-01 → prot-07 are also direct.
  - The 13 items that append to `docs/audit/protected-changes.md` form one `depends` chain. Non-adjacent pairs are transitive, so `bqueue add` will print overlap warnings for them. The runner still runs them one at a time.
- **Against open PRs #11–#14:** no READY item touches a file in #11, #12, #13 or #14.
  - Held items that do: mainnet-01 (#11/#12: `docs/env.md`, `README.md`, attack surface), all prot-* and gates-01 (#12: `protected-changes.md` and frontier files), and gates-02 (#11: `package.json`). Each says so in its hold reason.
  - The BLOOM items do not touch #54's files (`AGENTS.md`, `CLAUDE.md`, `docs/bark/context/*`). #50 targets the old integration branch.
- **PR #10:** its head is the trunk itself, and the runner still counts its 946 files. Today it blocks all six rf batches, 8 READY items and 2 volume items. With #10 ignored, no READY item is blocked by any open PR. This is owner question 1.
- **#1–#9:** these target other branches, so the current runner skips them.
- **Protected paths:** no READY item touches a protected whole path or a do-not-touch file. cli-01 edits `packages/cli/src/providers.ts` outside the protected `renderOrder` region (lines 6–42); its prompt forbids changing lines 1–44.
- **Pinned lines:** the READY items whose files carry pinned env/TODO lines (pnl-01, runner-01, server-01, cli-01, webhooks-01, routes-01) each name the pinned lines and the rule for keeping them in place.
- **The rf batches and protected-changes.md:** rf-ledger-curve, rf-programs-wallet, rf-execution and rf-messaging-gates change protected code, so each will need a `protected-changes.md` row. That file is not in their areas, so they could run in parallel and conflict on it. This is owner question 3. I did not change `queue.tsv`.

## Coverage of the review findings

The 148 findings split as follows:

- **43** are owned by the six rf batches or by Batch 0 (the commit-scope fix, PR #17), per the FIX-PLAN.md batch lists.
- **71** are covered by items in this proposal:
  - 23 are fixed by READY items. Four of those only partly, and each prompt names the rest: decoders-012 (v1 only), decoders-016 (no WebSocket part), server-api-008 (only the `no-store` part), and web-embed-cli-001 (route hops excluded). Their remaining parts are in HOLD items.
  - The other 48 are only in HOLD items. `decisions-01` prepares gates-docs-005, wallet-authority-013 and money-curve-012, but the fix itself is the held `gates-01`.
- **34** are not queued:
  - 33 low or info findings, filed only under the triage rule (frequency × severity below 5);
  - web-embed-cli-006 (medium), whose browser-suite CI part is UI work and is excluded until the UI phase.

The 71 and the 43 do not overlap. No GitHub Issues are created. `import-03-open-findings-register` will record every finding with its disposition, score the 33 lows and infos, and name any gap for Charlie. The split was computed with `comm` over the finding headers of the 10 reports, the ids named in `prompts/*.md`, and the expanded FIX-PLAN batch lists.

## Notes for T3

- **Brake.** The runner pauses new starts at 10 unmerged queue PRs, so the READY order matters. With #10 ignored, the first ten bark-recon and BLOOM items can all start, at most 3 at a time.
- **Fable share of READY.** 3 of the 17 READY items use Fable (rpc-01, quote-01, pnl-01), in addition to the four Fable rf batches. That stays within the "Fable ≤ ~50% of the weekly pool" routing.
- **Cross-repo `depends`.** gates-01 depends on the BLOOM item decisions-01, and devnet-02 depends on devnet-01. `bqueue` checks only that the ids exist and that the dependency's PR is merged, so cross-repo `depends` work.
- **Volume items.** They are held per the brief ("volume model not set up"). DECISIONS.md says Charlie logged OpenCode in at 20:33, and the runner checks `opencode auth list` itself. Owner question 14 is to release them.

## Totals

- READY: 17. By model: fable 3, opus 14. By repo: bark-recon 11, BLOOM 6.
- HOLD: 21. By model: fable 13, opus 3, volume 5. All in bark-recon.
- All: 38 prompts in `prompts/`.
