# Owner questions: queue proposal 2026-12-07

For Charlie. Each question gives the options, a recommended default and the queue items it unblocks. Item ids refer to `queue-ready.tsv` and `queue-hold.tsv` in this folder. Nothing here changes fees, mainnet, custody or merge rules.

## 1. Let the queue ignore bark-recon PR #10 when it checks for file overlap

**ANSWERED (Charlie, 7 Dec 2026 23:15): done earlier (PR #10 ignored by the runner).**


**Situation:** PR #10 merges the trunk branch (`frontier/round3b-2026-12`) into an older branch. Its head is the trunk itself, so anything merged into the trunk shows up in #10 automatically, and #10 cannot conflict with it.

The runner still counts #10's 946 files as "in use". Today that blocks:
- all six review-fix batches (`rf-*`);
- 8 of the 17 READY items in this proposal;
- 2 of the volume items.

The runner already skips #1–#9 (they target other branches) and ignores #14, and ignores #11/#12 for the rf batches only.

**Options:**
- (a) Add `10` to `overlap_ignore_prs` in `settings.json`.
- (b) Archive and close #10. Per your 16:44 #4 decision, archive tags come first.
- (c) Leave it as it is.

**Recommended:** (a) now. Then (b) as part of the BLOOM import plan (`import-01`).

**Unblocks:**
- rf-ledger-curve, rf-programs-wallet, rf-venue-quotes, rf-execution, rf-lexical-filter, rf-messaging-gates;
- READY: rpc-01, pnl-01, venues-01, runner-01, server-01, cli-01, webhooks-01, routes-01;
- HOLD: intel-01, cli-03 (they also need question 14).

Evidence: `evidence/overlap-check.txt`, section 3.

## 2. Generated documents that open PRs #11 and #12 also change

**ANSWERED (Charlie, 7 Dec 2026 23:15): (a) keep the generated-docs-untouched rule; (b) once #11/#12 are decided (T-7), not now.**


**Situation:** bark-recon's `npm run check` regenerates committed documents and fails if they differ:
- the package index and the README / architecture test counts;
- the attack-surface inventory, which pins `process.env` lines and parser names;
- the frontier TODO list, which pins file:line;
- the privacy data map;
- `docs/env.md`.

#11 and #12 rewrite most of them. So every queue item is written to leave them byte-for-byte unchanged:
- no new top-level tests;
- no new exports;
- line positions kept.

An item that cannot fix its finding that way has to stop.

**Options:**
- (a) Keep that rule for now.
- (b) Fold or close #11 and #12 first. Queue items can then regenerate these documents one at a time.
- (c) Change the gates so parallel work does not collide. `import-02` will propose designs.

**Recommended:** (a) now, then (b) as soon as you have decided #11/#12. (c) during the BLOOM import.

**Unblocks:** these items wait for #11/#12 to be folded:
- mainnet-01 (env.md, attack surface, README);
- prot-03, prot-09, gates-01 (files #12 changes);
- gates-02 (#11 changes `package.json`);
- devnet-02, if its new script adds an env read.

## 3. The rf batches and `docs/audit/protected-changes.md`

**ANSWERED (Charlie, 7 Dec 2026 23:15): (a) protected-changes.md added to the areas of the four rf batches.**


**Situation:** Every change to a protected path in bark-recon needs a new row in `docs/audit/protected-changes.md` (`self`, "frontier review: pending"); `scripts/check-protected.mjs` enforces this. Four rf batches change protected code:
- rf-ledger-curve
- rf-programs-wallet
- rf-execution
- rf-messaging-gates

Their declared areas in `queue.tsv` do not include that file, and #10 and #12 also change it. If they run in parallel, their PRs will conflict on that one file.

**Options:**
- (a) Add `docs/audit/protected-changes.md` to those four batches' areas. The runner then runs them one at a time.
- (b) Leave them parallel and resolve the conflict in that file at merge.

**Recommended:** (a).

**Unblocks:** nothing new. It prevents merge conflicts between the rf batch PRs.

## 4. Protected-path follow-ups, after the rf batches merge

**ANSWERED (Charlie, 7 Dec 2026 23:15): (a) one at a time in listed order; prot-01 and prot-02 released now, the rest stay held.**


**Situation:** 13 held items fix review findings inside protected paths:
- prot-01 to prot-11
- mainnet-01
- gates-01

Each one adds its own `protected-changes.md` row. They are chained through `depends`, in priority order, only because they all append to that file. If you release them in a different order, T3 re-points `depends`.

**Options:**
- (a) Approve them one at a time, in the listed order.
- (b) Approve only the ones you pick.
- (c) Defer all of them until after the BLOOM import.

**Recommended:** (a). Start with prot-01 (owner-bound order reads, settlement checks) and prot-02 (signer verification).

**Unblocks:** prot-01, prot-02, prot-05, prot-07, prot-03, prot-04, prot-09, prot-10, prot-06, prot-08, prot-11. Also, together with other answers: mainnet-01 (with questions 2 and 8) and gates-01 (with questions 2 and 9).

## 5. Fee-adjacent validation fixes (prot-03, prot-04)

**ANSWERED (Charlie, 7 Dec 2026 23:15): (b) prot-03/prot-04 wait for fees-01's report.**


**Situation:** You said on 7 Dec at 17:22: no fee code changes without your sign-off. prot-03 makes fee-route and fee-schedule validators reject malformed input. prot-04 makes cashback and referral code do the same. Neither may change any valid amount, rate or split, and both must prove that with before/after equality checks.

**Options:**
- (a) Sign off now as "validation only, no amount change".
- (b) Wait for the zero-fee inventory (`fees-01`), then decide.
- (c) Drop both.

**Recommended:** (b).

**Unblocks:** prot-03, prot-04.

## 6. Where new feature work goes: a commit class in bark-recon, or BLOOM

**ANSWERED (Charlie, 7 Dec 2026 23:15): (b) new features go to BLOOM after the import; recovery-01 and devnet-02 stay held until then.**


**Situation:** bark-recon's commit-scope gate (`docs/audit/commit-scope.json`, a protected file) accepts only these commit subjects:
- `fix(review-…)`
- `review(…)`
- `ci(…)`
- Sol/Astra prompt ids

New features cannot pass it, and planner rules say not to disguise features as review fixes.

**Options:**
- (a) Add a queue commit class, for example `queue(<id>): `, to the gate.
- (b) Build new features in BLOOM after the import.

**Recommended:** (b), unless you want Task 004 or the devnet script before the import. In that case, (a).

**Unblocks:** recovery-01, devnet-02.

## 7. Task 004 / BLOOM #34: buy/sell recovery fixtures

**ANSWERED (Charlie, 7 Dec 2026 23:15): (a) recovery-01 yes, Fable, after rf-execution merges, built in BLOOM after the import.**


**Situation:** DECISIONS.md says to skip Task 004 unless you authorise it. On 7 Dec it was mapped to bark-recon's harness (`ARCHIVE-SHAS.md`). It turns your 6 Dec #7 rule ("Outcome unknown. Don't retry.") into tested fixtures.

**Options:**
- (a) Yes, after rf-execution merges, as a CRITICAL item (Fable).
- (b) Later, in BLOOM.
- (c) No.

**Recommended:** (a).

**Unblocks:** recovery-01, which also needs question 6.

## 8. Mainnet reads from the CLI and the research scripts

**ANSWERED (Charlie, 7 Dec 2026 23:15): (a) CLI defaults to devnet; mainnet reads need the explicit opt-in.**


**Situation:** 6 Dec #4 allows public read-only mainnet data only, with an explicit opt-in (`BARK_MAINNET_READ`). Mainnet is still the silent default in three places:
- the pump.fun watcher;
- the CLI;
- eight `sample-*` / `score-*` research scripts.

The review could not tell whether the opt-in rule is meant to cover the CLI.

**Options:**
- (a) Yes. The CLI defaults to devnet, and the CLI and the scripts need the opt-in for mainnet hosts.
- (b) The CLI is exempt, and `docs/env.md` says so.

**Recommended:** (a).

**Unblocks:** mainnet-01, which also needs questions 2 and 4.

## 9. Wording for bark-recon's decision register

**ANSWERED (Charlie, 7 Dec 2026 23:15): (a) approve the wording after decisions-01 lands.**


**Situation:** `docs/frontier/decisions.json` still lists all 26 questions as unanswered, and its tests pin that. `decisions-01` (READY) will map each question to your dated answers and propose wording. The proposal has three parts:
- an "answered" state with source and date;
- recording an answer releases no fence;
- the profile fence fails closed when its variable is unset.

**Options:**
- (a) Approve the wording once decisions-01 lands.
- (b) Change it.
- (c) Keep the register as it is.

**Recommended:** (a). The F1/F3 money fences stay closed.

**Unblocks:** gates-01, which also needs questions 2 and 4 because it touches `docs/frontier/owner/decisions.json` from #12.

## 10. One unregistered holder and the holder-pool close (money-ledger-010)

**ANSWERED (Charlie, 7 Dec 2026 23:15): (a) unregistered holder's exact share held as a bound lot; the rest distributed.**


**Situation:** Today, one holder without a registered instruction blocks the whole holder-pool close for everyone.

**Options:**
- (a) Keep that holder's exact share as a held lot bound to them, and distribute the rest.
- (b) Keep blocking, documented as intended.

**Recommended:** (a).

**Unblocks:** prot-09, which also needs questions 2 and 4.

## 11. Fee asset policy for the liquidity-controller program (programs-008)

**ANSWERED (Charlie, 7 Dec 2026 23:15): (a) document the fee-mint limit now; policy with the venue-exact qualification.**


**Situation:** The program's fee-mint checks exclude both assumed quote assets. This fails closed, but it blocks any real fee asset. 6 Dec #1 asks for venue-exact units.

**Options:**
- (a) Document the limit now, and decide the policy together with the venue-exact qualification.
- (b) Define the allowed fee mints now.

**Recommended:** (a).

**Unblocks:** the programs-008 part of prot-10. The rest of prot-10 needs only question 4.

## 12. CI coverage for the on-chain programs (gates-02)

**ANSWERED (Charlie, 7 Dec 2026 23:15): (a) gates-02 after #11 is folded; required-check status decided later.**


**Situation:** No CI job runs the C programs' property harness or the reproducible-build check. This needs:
- a root `package.json` script and a `ci.yml` job, both files the planner rules reserve for you;
- a runner with `cc` and the pinned toolchain.

Making it a required check is your ruleset decision.

**Options:**
- (a) Yes, after #11 is folded.
- (b) After the BLOOM import.
- (c) No.

**Recommended:** (a). Decide later whether it becomes a required check.

**Unblocks:** gates-02.

## 13. Devnet end-to-end rehearsal

**ANSWERED (Charlie, 7 Dec 2026 23:15): (a) devnet rehearsal at 0% fees, configuration only; capped wallet 5 SOL start, 10 SOL cap, no auto-top-up.**


**Situation:** `devnet-01` (READY) writes the spec. Running it needs your go-ahead for the capped wallet (5 SOL start, 10 SOL cap, no auto-top-up) and a fee configuration for the run.

**Options for the fee configuration:**
- (a) 0%, matching the zero-fee goal, as configuration only, if `fees-01` shows the paths accept it.
- (b) The provisional 0.68%.
- (c) Both runs.

**Recommended:** (a). No fee code change either way.

**Unblocks:** devnet-02, which also needs question 6.

## 14. Release the volume-model items

**ANSWERED (Charlie, 7 Dec 2026 23:15): done earlier (volume items released).**


**Situation:** Five small routine fixes are routed to the OpenCode volume model (20:24 decision):
- project-01
- intel-01
- honesty-01
- harness-01
- cli-03

The planner brief holds them until the volume model is set up. DECISIONS.md records that you logged OpenCode in at 20:33, and the runner itself checks `opencode auth list` before starting a volume item.

**Options:**
- (a) Move them to READY once T3 confirms the runner sees the login.
- (b) Keep them held.

**Recommended:** (a).

**Unblocks:** project-01, intel-01, honesty-01, harness-01, cli-03. intel-01 and cli-03 also need question 1.

## 15. Not a queue item: BLOOM rules still name Sonnet 5.5

**ANSWERED (Charlie, 7 Dec 2026 23:15): done earlier (BLOOM #55).**


**Situation:**
- BLOOM's rules-contract test (`scripts/bark_rules_contract.py`, run by `tests/test_bark_rules_contract.py`) still requires "Sonnet 5.5" in `AGENTS.md` / `CLAUDE.md`. That conflicts with your 20:24 decision that Sonnet is no longer used.
- Open BLOOM PR #54 carries the superseded 19:31 routing and owns those files.

**Options:**
- (a) T3 updates #54 and the contract test together.
- (b) Close #54 and open a fresh docs PR.

**Recommended:** (a). No queue item is proposed, because #54 owns those files.

**Unblocks:** nothing in this proposal. It keeps the BLOOM context consistent.
