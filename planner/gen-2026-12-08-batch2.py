#!/usr/bin/env python3
"""Generate the 8 Dec 2026 batch 2 prompts + TSV (owner: 'approve the 8 Dec picks ... write the next batch of 20-50 prompts').
Sources: /home/bark/bark-context/BACKLOG.md, reports/2026-12-08/research-01..12, BLOOM docs/bark/recon-import/GATE-INVENTORY.md,
owner decisions 8 Dec (DECISIONS.md). Writes prompts/<id>.md and planner/batch2-2026-12-08.tsv (add with `bqueue add`)."""
import os, textwrap
HOME = "/home/bark/code/bark-queue"
R = "/home/bark/code/bark-queue/reports/2026-12-08"
GI = "BLOOM `docs/bark/recon-import/GATE-INVENTORY.md` (read with `git -C /home/bark/code/BLOOM show origin/main:docs/bark/recon-import/GATE-INVENTORY.md`)"
TRUNK = "frontier/round3b-2026-12"

# ---------------------------------------------------------------- shared blocks
DEC = ("Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). "
       "Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, "
       "no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).")

RECON_KNOWN_RED = ("Known pre-existing red gates on the trunk: the CI-schema runner pin (`scripts/ci-workflow-schema.mjs` expects `ubuntu-latest`; fixed by `ci-02`) "
                   "and the handoff index (fixed by `ci-01`, PR #32). If `npm run check` fails only on those, say so in the PR text; do not fix them here.")

RECON_GEN = """## Repository constraints (bark-recon; read before editing)

bark-recon's gates regenerate committed documents that open draft PRs #11/#12 also change. Unless this prompt lists one of them in "Files you may change", leave all of these byte-for-byte unchanged:

1. `docs/package-index.md`, `README.md` and the count lines in `docs/architecture.md`, `docs/research/bark-map.md`, `docs/state-of-the-project.md` (`node scripts/index.mjs --check`, `node scripts/counts.mjs --check`). `scripts/index.mjs` counts top-level `test(`, `test.todo(`, `test.skip(`, `test.only(` lines in `packages/*/test/*.test.ts` and lists every exported name. So add new checks **inside an existing, relevant top-level test** (extra assertions or `await t.test("...", ...)` subtests), not as new top-level tests, and add, rename or remove no exported name. A brand-new test file adds tests to the index: only create one where this prompt says so.
2. `docs/review/attack-surface.md` (`node scripts/review-surface.mjs --check`): it pins per-file lines of `process.env` reads, filesystem calls, network hosts, `parse*`/`decode*`/`validate*`-style function declarations and primitive kinds.
3. `docs/frontier-todos.md` and `docs/test-todos.md` (`node scripts/frontier-todos.mjs --check`, `node scripts/test-todos.mjs --check`): do not shift a line carrying a frontier TODO marker or a `test.todo`.
4. `docs/privacy-data-map.md` (`node scripts/privacy-data-map.mjs`): add no new stored collection.
5. Never edit `docs/handoff/`, `docs/env.md`, root `package.json`, `.github/` or `docs/audit/commit-scope.json` unless listed below.

If the correct change genuinely needs one of these to change, do not restructure code to dodge an inventory. Stop, leave the worktree clean, and put it under "Needs Charlie's decision" in your final answer (the item then waits until #11/#12 are folded)."""

TEST_ONLY = """## Test-only rules

- Change **test files only** (the files listed below). No production source change, no fee-rate, fee-sheet, amount, rate or split change, no weakening or deleting of an existing assertion.
- `node:test` + `node:assert/strict`; synthetic fixtures carry the repo's `synthetic` marking and `.synthetic.test.ts` naming where the package uses it; temp files only under `os.tmpdir()`; no network.
- Where today's code cannot meet a guarantee, add a clearly labelled **non-qualifying characterization** (assert today's behaviour, comment `// characterization, not qualification: <finding id>`) or a `test.todo` **only if** this prompt allows touching `docs/test-todos.md`; never change production code to make a test pass, and never claim qualification.
- Every new assertion must be able to fail: for each new check, say in the PR text which mutation of the source would make it fail."""

PROT = """## Protected-path rules (this item changes protected code)

- For each changed protected region or whole-path seal, add exactly one row to `docs/audit/protected-changes.md`: `| <region id> | <new sha256> | self | <reason naming the finding IDs> | frontier review: pending |`. Compute the digest the way `scripts/check-protected.mjs` does (`scripts/register-self-row.mjs` helps). The edit and its row arrive in the **same commit**.
- Never edit an existing row or `docs/audit/protected-regions.json`. `node scripts/check-protected.mjs` must pass.
- Charlie's merge (Rebase and merge, owner pick N4) is the sign-off. Same-model review is not an audit."""

def recon_done(cmds):
    body = "\n".join(["npm run build", "npm run typecheck"] + cmds + ["node scripts/index.mjs --check", "node scripts/review-surface.mjs --check",
                      "node scripts/frontier-todos.mjs --check", "node scripts/check-protected.mjs", "npm run check"])
    return f"""## DONE when

All of these pass in the worktree (except the known red gates named below), and `git status --porcelain` is empty afterwards (`dist/` and `node_modules/` stay untracked):

```
{body}
```

{RECON_KNOWN_RED}"""

EVIDENCE = """## Evidence for the commit message / PR text

- The finding IDs closed (and any left open, with why).
- What changed, file by file, and the commands above with their results.
- "Same-model review only; not an audit; nothing here is cleared for real funds.\""""

BLOOM_DOCS = """## Repository rules (BLOOM)

- BLOOM trunk is `main`. Until the bark-recon import lands, BLOOM only gets import-planning and docs under `docs/bark/` (owner 8 Dec 11:27). Change only the files listed below.
- Do not modify bark-recon; read it with `git -C /home/bark/code/bark-recon show origin/frontier/round3b-2026-12:<path>` (or the branch named in this prompt).
- Plain, short English. Mark every unverified statement as unverified with its source and date. Missing evidence never reads as safety.
- Commit subject: `docs(<id>): <summary>`. One commit is fine."""

RESEARCH = """## Research rules

- Read-only: change no tracked file, commit nothing, open no PR. Your deliverable is the Markdown report at the path the runner gives you.
- Cite every claim with `path:line` (and branch or SHA) or a URL with its access date. Mark anything you could not verify as **unverified**.
- End with "Suggested next steps": proposed queue items (id, repo, areas, model tier, why). Proposals only; nothing is queued by you.
- Rate each defect: frequency 1-10 × severity 1-10; below 5 is "file-only" (owner rule 29 Oct)."""

BQ = """## Repository rules (bark-queue)

- Repo `cffbarkman-oss/bark-queue` (private), trunk `main`. The live runner runs from `/home/bark/code/bark-queue` (the `main` checkout): **never edit files there**; work only in your worktree. Charlie merges; T3 pulls `main` into the live checkout and restarts the runner by draining first.
- Never read or print `~/.config/bark/*.env`, tokens or keys; never add them to the repo. Runtime dirs (`logs/`, `state/`, `costs/`, `reviews/`, `reports/`) stay untracked.
- Test with a dry run in a scratch home, never the live one: `BQ_HOME=<tmpdir> BQ_DRY=1 BQ_QUEUE_MD=<tmpdir>/Q.md python3 bqueue.py ...` (copy `models.json`, `templates/`, a minimal `settings.json`, `repos.json` and a prompt into the tmpdir). Add your checks to `tests/` as plain `python3 -I tests/<name>.py` scripts that exit non-zero on failure (create `tests/` if missing).
- Keep every existing owner rule in the code (comments citing owner dates). Commit subject: `queue(<id>): <summary>`."""

def bq_done(extra=""):
    return f"""## DONE when

```
python3 -m py_compile bqueue.py
for t in tests/*.py; do python3 -I "$t" || exit 1; done
```
pass, your new dry-run test proves the behaviour, `git status --porcelain` is empty, and HOWTO.md describes any changed behaviour. {extra}"""

ITEMS = []
def undent(b):
    # templates are indented 4 spaces; interpolated shared blocks are not, so strip exactly 4 where present
    return "\n".join(l[4:] if l.startswith("    ") else l for l in b.split("\n"))
def item(id, repo, model, areas, depends, subject, title, body, kind="code", adopt="-"):
    ITEMS.append(dict(id=id, repo=repo, model=model, areas=",".join(areas), depends=",".join(depends) or "-", subject=subject,
                      title=title, body=undent(body).strip() + "\n", kind=kind, adopt=adopt))

FIX = "fix(review-<id>): <summary>"
CI = "ci(<id>): <summary>"
DOCS = "docs(<id>): <summary>"
QQ = "queue(<id>): <summary>"

# ================================================================= CLAUDE: #11/#12 review + fold (critical path)
R12A = ["packages/frontier-ledger/", "packages/frontier-reconcile/", "packages/frontier-fees/", "packages/frontier-curve/",
        "packages/frontier-settlement/", "packages/frontier-migration/", "packages/launch/", "packages/execution/"]
R12B = ["packages/frontier-solana/", "packages/frontier-e2e/", "packages/frontier-liquidity/", "packages/frontier-wallet/",
        "packages/frontier-localnet/", "packages/frontier-gates/", "packages/frontier-compliance/"]
R12C = ["docs/frontier/", "scripts/frontier/", "scripts/frontier-gates.mjs", "scripts/frontier-status.mjs", "docs/audit/", "docs/handoff/", "README.md"]

def rev12(id, model, paths, focus):
    return f"""
    # {id}: fresh review of bark-recon PR #12 (Astra round 4): {focus}

    Repo: bark-recon · kind: research (report only) · model: {model} high · risk: CRITICAL money/on-chain review input for folding #12
    Report: the path the runner gives you.

    {DEC}

    ## Why

    PR #12 (`frontier/round4-astra-2026-12` → `{TRUNK}`, 171 files, about +6k lines, no reviews yet) is on the critical path: about twenty queue items wait until it is folded (owner pick I8). This review is one of three that split it; `fold-12-astra-round4` fixes the blocking findings afterwards.

    ## Scope (only these paths of the #12 diff)

    {chr(10).join('- `' + p + '`' for p in paths)}

    Read the diff with `git -C <your worktree> fetch -q origin frontier/round4-astra-2026-12` then `git diff origin/{TRUNK}...origin/frontier/round4-astra-2026-12 -- <paths>`. You may `git checkout --detach origin/frontier/round4-astra-2026-12` in your own worktree, run `bash /home/bark/code/bark-queue/hooks/setup-bark-recon.sh <worktree>` if needed, and run targeted tests (`npm run build`, then `node --test` on the affected `dist/test` files). Commit nothing.

    ## What to check

    1. Correctness of money arithmetic: integer/atomic units, rounding direction, conservation (nothing created or lost), overflow, exact fractions where the model needs them (6 Dec #1).
    2. Every 0% fee path stays valid (owner F1 B, F3: `checkFee` treats 0 as valid) and an unknown venue fee never shows as 0 bps (F5). Report violations; do not propose fee-rate changes.
    3. Authority, signing and recovery boundaries: AUD-006 "Outcome unknown. Don't retry." semantics (6 Dec #7), consent before any debit, no silent mock-as-live data, missing evidence never reads as safe.
    4. Protected paths: every changed protected region/whole path has a matching `self` row in `docs/audit/protected-changes.md` added in the same commit (`node scripts/check-protected.mjs` on the PR head).
    5. Tests: vacuous or tautological assertions, oracles that reuse the code under test, synthetic data presented as evidence.
    6. Gates on the PR head: run `npm run check` once and list every red gate with the first error line.

    {RESEARCH}

    ## Report format

    - Findings table: `id | severity (critical/high/medium/low) | file:line on the PR head | issue | fix needed | must fix before fold? (yes/no)`. Use ids `rev12-{id[-1]}-NNN`.
    - A short "fold verdict": can #12 be folded after the yes-rows are fixed, and which fixes need protected rows.
    - Anything that needs Charlie (owner decision, waiver, gate change) in its own section.
    """

item("rev-12a-astra-money-review", "bark-recon", "fable", R12A, [], "-", "Review #12 (Astra round 4) money packages: ledger, reconcile, fees, curve, settlement, migration, launch, execution",
     rev12("rev-12a-astra-money-review", "Fable 5.2", R12A, "money packages"), kind="research")
item("rev-12b-astra-onchain-review", "bark-recon", "fable", R12B, [], "-", "Review #12 (Astra round 4) on-chain/wallet packages: solana, e2e, liquidity, wallet, localnet, gates, compliance",
     rev12("rev-12b-astra-onchain-review", "Fable 5.2", R12B, "on-chain, wallet and gate packages"), kind="research")
item("rev-12c-astra-docs-scripts-review", "bark-recon", "opus", R12C, [], "-", "Review #12 (Astra round 4) docs, scripts, qualification records and protected-change rows",
     rev12("rev-12c-astra-docs-scripts-review", "Opus 5.5", R12C, "docs, scripts, qualification JSON and protected-change rows"), kind="research")

R11 = ["packages/pumpfun/", "packages/pumpswap/", "packages/indexer/", "packages/projection/", "packages/eval/", "packages/bags/",
       "packages/labels/", "docs/oracles/", "scripts/", "docs/audit/", "docs/handoff/", "package.json"]
item("rev-11-sol-round4-review", "bark-recon", "opus", R11, [], "-", "Review #11 (Sol round 4): money oracles, pump decoders, indexer/projection, scripts and generated docs", f"""
    # rev-11-sol-round4-review: fresh review of bark-recon PR #11 (Sol round 4)

    Repo: bark-recon · kind: research (report only) · model: Opus 5.5 high · risk: HIGH (money oracles, on-chain decoders)

    {DEC}

    ## Why

    PR #11 (`frontier/round4-sol-2026-12` → `{TRUNK}`, 150 files, +124,787 lines of which about 121k are docs/oracle vectors, no reviews yet) must be folded before the queue can touch the generated docs and the pump packages (owner picks I8, Q2). `fold-11-sol-round4` fixes the blocking findings afterwards.

    ## Scope

    The whole #11 diff, weighted to code: `packages/pumpfun/` (12 files), `packages/pumpswap/` (8), `indexer` (3), `projection` (4), `eval`, `bags`, `labels`, `scripts/oracle-diff*.mjs`, `scripts/decoder-contracts.mjs`, `scripts/runner-preflight.mjs`, `docs/oracles/staged/` (money oracles: test-only, independently authored per 5 Dec N8), root `package.json`. Skim the generated docs only for consistency with their generators.

    Fetch: `git -C <your worktree> fetch -q origin frontier/round4-sol-2026-12`; diff against `origin/{TRUNK}`. You may check it out detached in your worktree and run targeted tests. Commit nothing.

    ## What to check

    1. Oracles (`docs/oracles/staged/`): independence from the code under test (5 Dec N8: test-only, not qualification artefacts), exact rational arithmetic, vectors that can actually fail.
    2. Decoders: SOL-on-base pool orientation, failed-transaction semantics, router attribution (cross-check `{R}/research-03-test-gap-pump-decoders.md` F1, F5, F9: does #11 fix or worsen them?).
    3. `package.json` script changes: nothing that runs network, mainnet or signing in `npm test`/`check`.
    4. Gates on the PR head: run `npm run check` once; list every red gate with its first error line.

    {RESEARCH}

    ## Report format

    Findings table `id | severity | file:line on the PR head | issue | fix needed | must fix before fold?` with ids `rev11-NNN`, a fold verdict, and a "Needs Charlie" section.
    """, kind="research")

def fold(id, pr, branch, reviews, model, areas_note):
    return f"""
    # {id}: fix the must-fix review findings on bark-recon PR #{pr} so Charlie can fold it

    Repo: bark-recon · branch: `{branch}` (the PR's own head; the runner checks it out) · model: {model} high · risk: CRITICAL
    Commit subject: `fix(review-{id}): <summary>` (one commit per finding group).

    {DEC}

    ## Why

    Owner pick I8: fold #11/#12. The fresh reviews ({', '.join('`'+r+'`' for r in reviews)}) list the findings. Their reports are at `/home/bark/code/bark-queue/reports/<date>/<review id>.md` (find them with `ls /home/bark/code/bark-queue/reports/*/rev-1*`).

    ## Steps

    1. Read the review reports. Make a list of every row marked "must fix before fold: yes" plus every red gate on the PR head.
    2. Fix them on this branch, smallest correct change each. Add or strengthen tests for each fix. {areas_note}
    3. Protected paths: each changed protected region/whole path gets a new `self` row in `docs/audit/protected-changes.md` in the same commit (`scripts/register-self-row.mjs`). Never edit existing rows.
    4. Regenerate generated documents **with their generators only** (`node scripts/index.mjs --write`, `node scripts/review-surface.mjs --write`, `node scripts/frontier-todos.mjs --write`, `node scripts/test-todos.mjs --write`, `node scripts/handoff-index.mjs --write`, `node scripts/counts.mjs --write` where they exist; check `--help`). Never hand-edit them.
    5. Do **not** rebase, merge the trunk in, force-push or rewrite history: only add commits. If the branch conflicts with the trunk, say so in the PR text; Charlie decides the fold order.
    6. Findings you cannot fix inside this PR's scope, or that need an owner decision, go under "Needs Charlie's decision" in your final answer, not into code.

    ## Reviewer note (for the fresh-session review of this item)

    The PR's earlier content was already reviewed by {', '.join(reviews)}. Review **only the commits this item added** (`git log --oneline origin/{TRUNK}..HEAD` and compare to the PR head before this item: `git rev-parse {branch}@{{1}}` or the reports' SHA) and check that every must-fix row is resolved or correctly escalated. Do not re-review the whole PR.

    ## DONE when

    `npm run build`, `npm run typecheck`, the targeted tests for each fix, `node scripts/check-protected.mjs` and `npm run check` pass on the branch head (except the known red gates: {RECON_KNOWN_RED}), and `git status --porcelain` is empty.

    {EVIDENCE}
    """

ALL11 = ["packages/pumpfun/", "packages/pumpswap/", "packages/indexer/", "packages/projection/", "packages/eval/", "packages/bags/", "packages/labels/",
         "docs/oracles/", "docs/audit/", "docs/handoff/", "docs/decoder-fuzzing.md", "docs/env.md", "docs/frontier-todos.md", "docs/test-todos.md",
         "docs/package-index.md", "docs/privacy-data-map.md", "docs/pumpfun-layouts.md", "docs/review/attack-surface.md", "docs/runbooks/",
         "docs/tree-hygiene.md", "docs/architecture.md", "docs/state-of-the-project.md", "docs/research/bark-map.md", "README.md", "package.json", "scripts/"]
ALL12 = ["packages/execution/", "packages/frontier-compliance/", "packages/frontier-curve/", "packages/frontier-e2e/", "packages/frontier-fees/",
         "packages/frontier-gates/", "packages/frontier-ledger/", "packages/frontier-liquidity/", "packages/frontier-localnet/", "packages/frontier-migration/",
         "packages/frontier-reconcile/", "packages/frontier-settlement/", "packages/frontier-solana/", "packages/frontier-wallet/", "packages/launch/",
         "apps/web/", "programs/", "docs/frontier/", "docs/audit/", "docs/handoff/", "docs/package-index.md", "docs/privacy-data-map.md",
         "docs/review/attack-surface.md", "docs/frontier-todos.md", "docs/test-todos.md", "docs/architecture.md", "docs/state-of-the-project.md",
         "docs/research/bark-map.md", "README.md", "scripts/frontier/", "scripts/frontier-gates.mjs", "scripts/frontier-status.mjs", "scripts/frontier-reconcile-kit.synthetic.mjs"]
item("fold-12-astra-round4", "bark-recon", "fable", ALL12, ["rev-12a-astra-money-review", "rev-12b-astra-onchain-review", "rev-12c-astra-docs-scripts-review"], FIX,
     "Fold #12: fix the must-fix findings from rev-12a/b/c on the Astra round-4 branch",
     fold("fold-12-astra-round4", 12, "frontier/round4-astra-2026-12", ["rev-12a-astra-money-review", "rev-12b-astra-onchain-review", "rev-12c-astra-docs-scripts-review"],
          "Fable 5.2", "Stay inside the packages and docs #12 already changes; anything else is a Needs-Charlie item."),
     adopt="/home/bark/code/wt/round4-astra|frontier/round4-astra-2026-12")
item("fold-11-sol-round4", "bark-recon", "opus", ALL11, ["rev-11-sol-round4-review"], FIX,
     "Fold #11: fix the must-fix findings from rev-11 on the Sol round-4 branch",
     fold("fold-11-sol-round4", 11, "frontier/round4-sol-2026-12", ["rev-11-sol-round4-review"], "Opus 5.5",
          "Stay inside the packages and docs #11 already changes; anything else is a Needs-Charlie item."),
     adopt="/home/bark/code/wt/round4-sol|frontier/round4-sol-2026-12")

# ================================================================= CLAUDE: CI + execution-003 + gate redesign
item("ci-02-workflow-schema-runner-pin", "bark-recon", "opus",
     ["scripts/ci-workflow-schema.mjs", "scripts/ci-workflow-schema.synthetic.test.mjs", "docs/ci.md", "docs/verification.md", "docs/verification.json"], [], CI,
     "CI schema gate: accept the self-hosted netcup runner labels (unblocks gate 78 and npm run check)", f"""
    # ci-02-workflow-schema-runner-pin: make the CI-schema gate match the self-hosted runners

    Repo: bark-recon · base: `{TRUNK}` · model: Opus 5.5 high · risk: CI gate (not money)
    Commit subject: `ci(ci-02-workflow-schema-runner-pin): <summary>`

    {DEC}

    ## Why

    `.github/workflows/ci.yml` runs every job on `runs-on: [self-hosted, linux, x64, netcup]` (owner-approved runner move), but `scripts/ci-workflow-schema.mjs` (lines ~121 and ~152, both job builders) and its synthetic test still pin `runs-on: ubuntu-latest`. Gate 78 and the CI-schema test inside gate 45 cannot pass, so `npm run check` is red on the trunk for every item. Sources: {GI} §8.3; `{R}/research-05-doc-vs-code-drift.md` F1; `{R}/research-07-ci-gate-inventory.md`; ci-01's review (PR #32).

    ## Files you may change (exactly)

    - `scripts/ci-workflow-schema.mjs`, `scripts/ci-workflow-schema.synthetic.test.mjs`
    - `docs/ci.md` (record the runner move and why), `docs/verification.md`, `docs/verification.json` (regenerate with their generator if the gate text changes; never by hand)

    ## Steps

    1. Make the schema expect exactly the label array `[self-hosted, linux, x64, netcup]` for every job. Do **not** accept "any runner": a job that silently moves to another runner must still fail the gate.
    2. Update the synthetic test: the netcup labels pass; `ubuntu-latest`, a missing label, an extra label and a reordered/partial array fail.
    3. Do not touch `.github/workflows/ci.yml`.

    {RECON_GEN}

    {recon_done(["node --test scripts/ci-workflow-schema.synthetic.test.mjs", "node scripts/ci-workflow-schema.mjs"])}

    {EVIDENCE}
    """)

item("exec-01-keeper-market-mint", "bark-recon", "fable",
     ["packages/orders/src/orders.ts", "packages/orders/src/keeper.ts", "packages/runner/src/market.ts", "packages/orders/test/",
      "packages/runner/test/market.test.ts", "packages/integration/src/scenario.ts", "review-tests/execution/", "docs/audit/protected-changes.md"],
     ["rf-execution"], FIX, "execution-003 follow-up: keeper must never fire one token's order on another token's price (CRITICAL)", f"""
    # exec-01-keeper-market-mint: bind every keeper market input to the order's mint (execution-003)

    Repo: bark-recon · base: `{TRUNK}` · model: Fable 5.2 high · risk: **CRITICAL** money path (protected `packages/orders/src/keeper.ts`, `packages/runner/src/market.ts` (F17), `orders.ts`)
    Commit subject: `fix(review-exec-01-keeper-market-mint): <summary>` · Depends on: `rf-execution` (PR #21) merged.

    {DEC}

    ## Why (owner picks N3, N5, 8 Dec)

    execution-003 (high): the keeper can fire one token's conditional order on **another token's** price, because the market input it evaluates is not bound to the order's mint. #21 could not fix it because the protected files were outside its areas. N5: queue it now, release after #21 merges, CRITICAL on Fable, one at a time, two fresh reviewers and Charlie's merge. Never record execution-003 as closed until this PR merges.

    Read: `docs/review/` finding execution-003 on the trunk (search `execution-003`), the #21 review comments (`gh pr view 21 -R cffbarkman-oss/bark-recon --comments`), and `{R}/research-02-test-gap-execution-orders.md` (keeper and market sections, F4).

    ## Also fix (low, same files)

    - `tick` fails open on an invalid trailing distance (a non-finite, zero or negative trailing distance must refuse the order, not evaluate it).

    ## Steps

    1. Make the market input carry its mint (and venue/quote where the type has them) and make the keeper refuse (not fire, not mark fired) any order whose mint differs from the input's mint. Prefer a type-level binding plus a runtime check.
    2. Keep F17 (4 Dec, DECISIONS): keep the audit's keeper market-input change in `market.ts`; extend it, do not revert it.
    3. Regression tests inside existing top-level tests: order for mint A + price for mint B → no fire, no state change; same mint → unchanged behaviour; invalid trailing distance → refused. Add the scenario in `packages/integration/src/scenario.ts` only if an existing scenario covers the keeper loop.
    4. Protected rows as below.

    {PROT}

    {RECON_GEN}

    {recon_done(["node --test packages/orders/dist/test/*.test.js packages/runner/dist/test/market.test.js"])}

    {EVIDENCE}
    """)

GATE_COMMON = f"""Source: {GI} (sections 6, 7, 8.2 and 9) and owner picks G1-G10, I3, I7 (DECISIONS.md, 8 Dec). The import plan is BLOOM `docs/bark/recon-import/IMPORT-PLAN.md`. G10: one gate family per PR, made in bark-recon before the import; gates 11 and 39 are CRITICAL (two fresh reviews and Charlie's sign-off). A green gate is never an approval."""

item("gate-r1-merge-aware-provenance", "bark-recon", "fable",
     ["scripts/check-protected.mjs", "scripts/check-protected.synthetic.test.mjs", "scripts/register-self-row.mjs", "scripts/audit-status.mjs", "scripts/audit-status.test.mjs"],
     [], CI, "Gates 39/40: make the history lookups merge-aware (owner I3/R1, CRITICAL)", f"""
    # gate-r1-merge-aware-provenance: protected-change and audit-status provenance must survive merge commits

    Repo: bark-recon · base: `{TRUNK}` · model: Fable 5.2 high · risk: **CRITICAL** (gate 39 protects every money path)
    Commit subject: `ci(gate-r1-merge-aware-provenance): <summary>`

    {DEC}

    ## Why

    {GATE_COMMON}

    Gate 39 (`scripts/check-protected.mjs`) finds the commit that introduced each `self` row by walking the **first-parent** history of `docs/audit/protected-changes.md` and rejects an introducing commit if *any* parent already has the row. A two-parent merge commit (GitHub's PR checkout, and the history-preserving BLOOM import, owner I2) therefore fails. Gate 40 (`scripts/audit-status.mjs`) has the same first-parent dependency. Owner I3 picked "make the two lookups merge-aware" over a ruleset bypass or a regenerated baseline. Until this lands, protected PRs merge with Rebase and merge (N4/I4).

    ## Required behaviour

    1. The introducing commit of a row is the commit on the **first-parent chain** of the checked ref where the row first appears; when that commit is a merge, attribute the row to the commit **inside the merged side** that added it, and check the digest rules (recorded digest at that commit, different at every parent of *that* commit) there.
    2. Nothing gets weaker: a row added later to cover an earlier edit still fails; a row whose edit and row arrive in different commits still fails; a re-baseline still fails; a merge commit that itself changes protected content without a row (an "evil merge") must fail.
    3. Same treatment for gate 40's commit lookups.
    4. Synthetic tests (temp git repos, no network) for: linear history (unchanged), squash, rebase, a two-parent PR merge, a merge of a long-lived branch with several row commits, an evil merge, a late row, and a row/edit split across commits.

    {RECON_GEN}

    {recon_done(["node --test scripts/check-protected.synthetic.test.mjs scripts/audit-status.test.mjs", "node scripts/audit-status.mjs --check"])}

    {EVIDENCE}
    """)

item("gate-11-commit-scope-by-areas", "bark-recon", "fable",
     ["scripts/check-commit-scope.mjs", "scripts/check-commit-scope.synthetic.test.mjs", "docs/audit/commit-scope-areas.md"],
     [], CI, "Gate 11: check each PR against its queue item's declared areas (owner I7/D5, CRITICAL)", f"""
    # gate-11-commit-scope-by-areas: commit scope from the item's declared areas

    Repo: bark-recon · base: `{TRUNK}` · model: Fable 5.2 high · risk: **CRITICAL** (gate 11)
    Commit subject: `ci(gate-11-commit-scope-by-areas): <summary>`

    {DEC}

    ## Why

    {GATE_COMMON}

    Today gate 11 classifies commits by retired lane grammar (`wave4-NN`, `astra-ANN`, `r3-runner`) and does **not check** `review(`, `fix(review-`, `ci(` subjects or merge commits at all ({GI} §7). Owner I7: check each PR against its queue item's declared areas. The areas must come from a source the PR cannot edit (today's rule: an authorisation file outside the worktree).

    ## Required behaviour

    1. New input: `BARK_COMMIT_SCOPE_AREAS_FILE` (must resolve **outside** the worktree, same rule as `BARK_COMMIT_SCOPE_AUTHORIZATION_FILE`): a TSV/JSON listing `item id → areas` (the queue's `queue.tsv` format: columns `id` and `areas`, comma-separated paths, trailing `/` = directory).
    2. For `fix(review-<id>): ` and `ci(<id>): ` commits, read `<id>` from the subject; when the areas file is given, every path the commit changes must be inside that item's areas, else fail with the path and item. Unknown id → fail.
    3. When the areas file is **not** given, keep today's behaviour exactly and print one notice line that areas were not checked. Removing the blanket exemption when CI has no areas file is an owner step: list it under "Needs Charlie's decision" (how CI on the netcup runner should receive the file).
    4. Do not duplicate gate 39 ("protected edit arrives with its row" stays there). Keep the lane grammar for historical commits; freeze `docs/audit/commit-scope.json` (no edit).
    5. Write `docs/audit/commit-scope-areas.md`: what is checked, the input, and the remaining gap, in plain English.
    6. Synthetic tests: inside areas passes; one path outside fails; id missing from file fails; areas file inside the worktree is refused; no file → old behaviour plus notice; merge commits unchanged.

    {RECON_GEN}

    {recon_done(["node --test scripts/check-commit-scope.synthetic.test.mjs"])}

    {EVIDENCE}
    """)

item("gate-g2-protected-changes-per-scope", "bark-recon", "fable",
     ["scripts/check-protected.mjs", "scripts/check-protected.synthetic.test.mjs", "scripts/register-self-row.mjs", "docs/audit/protected-changes/", "docs/audit/protected-changes.md"],
     ["gate-r1-merge-aware-provenance", "fold-12-astra-round4"], CI, "Protected-change log per scope + accepted 'merged PR, owner sign-off' disposition (owner G1, G2)", f"""
    # gate-g2-protected-changes-per-scope: one change log per protected scope, and a real review disposition

    Repo: bark-recon · base: `{TRUNK}` · model: Fable 5.2 high · risk: **CRITICAL** (gate 39)
    Commit subject: `ci(gate-g2-protected-changes-per-scope): <summary>` · Depends on: `gate-r1-merge-aware-provenance` and the #12 fold.

    {DEC}

    ## Why

    {GATE_COMMON}

    - **G2:** every protected PR appends to the one shared `docs/audit/protected-changes.md`, so two PRs in different packages conflict. Move to one file per protected scope (`docs/audit/protected-changes/<scope>.md`), same row format. The old file stays as **frozen history** (byte for byte); the gate reads both.
    - **G1:** today the only accepted fifth cell is `frontier review: pending`. Add one accepted disposition: `reviewed: same-model review plus owner sign-off, merged in PR #<n> (not an outside audit)`. The gate checks that the PR number is a merged PR whose merge contains the row's commit **when** `gh`/network is unavailable it must not fail open: accept the text form only, and say so in the output. `pending` stays valid.

    ## Required behaviour

    1. Scope key = the protected region's or whole path's scope (package or path), defined once in the script; document the mapping in the file header of each new log.
    2. `register-self-row.mjs` writes to the right per-scope file.
    3. All existing digest/provenance rules unchanged (including R1's merge-aware lookup); a row in the wrong scope file fails; a duplicate row across files fails.
    4. Synthetic tests for each rule above.

    {RECON_GEN}

    {recon_done(["node --test scripts/check-protected.synthetic.test.mjs"])}

    {EVIDENCE}
    """)

item("gate-40-fixed-row-pr-provenance", "bark-recon", "opus",
     ["scripts/audit-status.mjs", "scripts/audit-status.test.mjs", "docs/audit/FIX-STATUS.md"],
     ["gate-r1-merge-aware-provenance"], CI, "Gate 40: accept a merged-PR reference for new 'fixed' rows; freeze existing rows (owner G8)", f"""
    # gate-40-fixed-row-pr-provenance: PR references as provenance for new fixed findings

    Repo: bark-recon · base: `{TRUNK}` · model: Opus 5.5 high · risk: HIGH (audit-status gate)
    Commit subject: `ci(gate-40-fixed-row-pr-provenance): <summary>` · Depends on: `gate-r1-merge-aware-provenance`.

    {DEC}

    ## Why

    {GATE_COMMON}

    Owner G8: first-parent commit provenance breaks across the import merge. For **new** "fixed" rows in `docs/audit/FIX-STATUS.md`, accept `PR #<n>` (a merged PR) instead of a first-parent commit; existing rows are frozen exactly as they are.

    ## Required behaviour

    1. New rows may cite `PR #<n>`; the gate checks the format and, when `gh` is available, that the PR is merged into the trunk; when it is not available it reports "PR reference not verified (offline)" and still fails on malformed references. Never fail open on a malformed row.
    2. Existing rows: freeze them (digest of the existing block, checked); any edit to an existing row fails.
    3. Keep the generated list of unresolved findings.
    4. Tests for: valid PR row, malformed row, edited frozen row, old commit rows unchanged.

    {RECON_GEN}

    {recon_done(["node --test scripts/audit-status.test.mjs", "node scripts/audit-status.mjs --check"])}

    {EVIDENCE}
    """)

item("gate-registers-symbol-pin", "bark-recon", "opus",
     ["scripts/recon-fence-sites.mjs", "scripts/recon-fence-sites.synthetic.test.mjs", "scripts/compliance-sites.mjs", "scripts/compliance-sites.synthetic.test.mjs",
      "scripts/frontier-todos.mjs", "scripts/test-todos.mjs", "scripts/test-todos.synthetic.test.mjs", "docs/frontier/recon-fences.md", "docs/compliance-hook-sites.md",
      "docs/frontier-todos.md", "docs/test-todos.md", "docs/cli-schemas/frontier-todos.schema.json"],
     ["fold-11-sol-round4", "fold-12-astra-round4"], CI, "Gates 7, 9, 31, 32: pin review registers by symbol, no line numbers, no totals (owner G3)", f"""
    # gate-registers-symbol-pin: registers keyed by file + enclosing symbol

    Repo: bark-recon · base: `{TRUNK}` · model: Opus 5.5 high · risk: MEDIUM (review aids for authority/compliance boundaries)
    Commit subject: `ci(gate-registers-symbol-pin): <summary>` · Depends on: both #11/#12 folds (they change these documents).

    {DEC}

    ## Why

    {GATE_COMMON}

    Owner G3 (design B, {GI} §5.2): keep the four committed registers (gates 7 recon-fence-sites, 9 compliance-sites, 31 frontier TODOs, 32 test TODOs) but key each row by **file + enclosing symbol** (function, class member or test title, with an ordinal when one symbol holds several entries; a documented fallback key for top-level entries), drop `file:line`, `#L` links and grand totals. Unrelated line shifts must no longer change them.

    ## Required behaviour

    1. Same coverage as today: every site/marker still appears exactly once; a new site still fails `--check` until the document is regenerated.
    2. Regenerate the four documents with the generators. Update the JSON schema for frontier TODOs if the shape changes.
    3. Tests: inserting lines above a site leaves the document unchanged; adding a site changes it; moving a site to another function changes it; two sites in one function get ordinals.

    {recon_done(["node --test scripts/recon-fence-sites.synthetic.test.mjs scripts/compliance-sites.synthetic.test.mjs scripts/test-todos.synthetic.test.mjs"])}

    {EVIDENCE}
    """)

item("gate-inventories-ci-built", "bark-recon", "opus",
     ["scripts/index.mjs", "scripts/review-surface.mjs", "scripts/review-surface.synthetic.test.mjs", "scripts/verify-index.mjs", "docs/package-index.md",
      "docs/review/attack-surface.md", "docs/review/attack-surface.ack", "docs/package-index.ack", "docs/ci.md", ".github/workflows/ci.yml"],
     ["fold-11-sol-round4", "fold-12-astra-round4", "ci-02-workflow-schema-runner-pin", "gate-registers-symbol-pin"], CI,
     "Gates 26, 62, 67, 68: build large inventories in CI with a short committed acknowledgement list (owner G4)", f"""
    # gate-inventories-ci-built: large inventories become CI artefacts

    Repo: bark-recon · base: `{TRUNK}` · model: Opus 5.5 high · risk: MEDIUM-HIGH (attack-surface inventory feeds the outside audit)
    Commit subject: `ci(gate-inventories-ci-built): <summary>` · Depends on: both folds, ci-02, gate-registers-symbol-pin.

    {DEC}

    ## Why

    {GATE_COMMON}

    Owner G4 (design A): the package index and the attack-surface inventory (gates 26, 62, and the related gates 67, 68: identify them from `docs/verification.json`) are the main collision source. Build them in the CI `gates` job as uploaded artefacts; commit only a short, sorted acknowledgement list keyed by stable names (route path, environment variable name, script name, package export). CI fails on any entry the list does not explain.

    ## Required behaviour

    1. The generators gain an artefact mode; `--check` compares the generated names with the committed `.ack` lists. New, unacknowledged names fail; removed names fail until removed from the list.
    2. CI uploads the full documents as artefacts. Artefact retention: raise to 90 days for these artefacts (outside-audit need) and record that in `docs/ci.md`. The workflow schema (gate 78) must still pass: update `scripts/ci-workflow-schema.mjs` only if the step shape requires it, and then add it to this item's PR text as a Needs-Charlie note because it is outside these areas.
    3. Remove the committed full documents only after the ack lists exist and pass; keep a one-paragraph stub at the old path saying where the artefact is.
    4. Tests in the existing synthetic tests.

    {recon_done(["node --test scripts/review-surface.synthetic.test.mjs"])}

    {EVIDENCE}
    """)

item("gate-freeze-runner-registers", "bark-recon", "opus",
     ["scripts/handoff-index.mjs", "scripts/handoff-index.test.mjs", "scripts/frontier-status.mjs", "scripts/frontier-status.synthetic.test.mjs",
      "scripts/frontier-status.synthetic.json", "scripts/check-all.mjs", "scripts/history-pins.mjs", "docs/verification.json", "docs/verification.md", "docs/gates.md"],
     ["ci-01-handoff-index-gate", "ci-02-workflow-schema-runner-pin", "fold-11-sol-round4", "fold-12-astra-round4"], CI,
     "Gates 34-37: freeze the runner-era handoff index and frontier status byte for byte (owner G6)", f"""
    # gate-freeze-runner-registers: freeze docs/handoff and docs/frontier/STATUS.md

    Repo: bark-recon · base: `{TRUNK}` · model: Opus 5.5 high · risk: MEDIUM
    Commit subject: `ci(gate-freeze-runner-registers): <summary>` · Depends on: ci-01 (#32) merged, ci-02, both folds.

    {DEC}

    ## Why

    {GATE_COMMON}

    Owner G6: the runners that wrote `docs/handoff/INDEX.md` and `docs/frontier/STATUS.md` are retired. Stop running gates 34-37 (handoff index, frontier status and their selftests) and instead **pin both trees byte for byte** (sha256 per file plus the file list), the way BLOOM pins its history documents. Any change to a frozen file fails.

    ## Required behaviour

    1. A small `scripts/history-pins.mjs --check` (or an extension of an existing pin script if one fits better; say which) with the pinned digests; wire it into `scripts/check-all.mjs` in place of gates 34-37; update `docs/verification.json`/`.md` with their generator and `docs/gates.md`.
    2. Keep `handoff-index.mjs` and `frontier-status.mjs` in the tree (history) but out of the default check; record why in `docs/gates.md`.
    3. Test: editing one byte of a frozen file fails; adding a file under `docs/handoff/` fails.
    4. Adding/removing gates changes `docs/review/attack-surface.md` (script list): if it must change, put it under "Needs Charlie's decision" instead of editing it.

    {recon_done(["node scripts/history-pins.mjs --check"])}

    {EVIDENCE}
    """)

item("import-02b-combined-gate-compat", "bark-recon", "opus",
     ["scripts/test-reporter-pinned.mjs", "scripts/test-reporter-pinned.test.mjs", "scripts/urls-check.mjs", "scripts/forbidden-source-check.mjs",
      "scripts/secret-scan.mjs", "scripts/security-scan.synthetic.test.mjs", "docs/bark/recon-import/"],
     ["gate-r1-merge-aware-provenance", "secrets-01-scan-shape-coverage"], CI,
     "Whole-repo gates: reviewed scope settings so they pass on the combined BLOOM tree without blanket allowlists", f"""
    # import-02b-combined-gate-compat: whole-repo gates in a combined tree

    Repo: bark-recon · base: `{TRUNK}` · model: Opus 5.5 high · risk: HIGH (secret scan and forbidden-source gates)
    Commit subject: `ci(import-02b-combined-gate-compat): <summary>`

    {DEC}

    ## Why

    {GATE_COMMON}

    Seven gates walk the whole repository ({GI} §8.1). `{R}/research-10-bloom-import-readiness.md` (finding 3) reports four of them fail on BLOOM's tree: reporter lint (13 hits), urls (147 unlisted hosts), forbidden sources (retained research paths containing `raydium-sdk-V2`), secret scan (BLOOM's tracked binaries). Owner I1: root-level merge. Each needs a **reviewed scope setting**, not a blanket allowlist.

    ## Steps

    1. Reproduce read-only: run each gate against a scratch combined tree (`git worktree add` of BLOOM `origin/main` copied next to a bark-recon checkout in a temp dir; never push it).
    2. For each gate add an explicit, reviewed scope rule: e.g. BLOOM history paths that are pinned elsewhere are excluded by exact path list with a reason per entry; binary files are scanned by size/type rule, not skipped wholesale. Secret scan must keep scanning every text file.
    3. Fixtures shaped like the BLOOM failures in the existing tests (no BLOOM files copied into bark-recon).
    4. Write `docs/bark/recon-import/combined-gate-scope.md` listing each rule and why.

    {RECON_GEN}

    {recon_done(["node --test scripts/test-reporter-pinned.test.mjs scripts/security-scan.synthetic.test.mjs"])}

    {EVIDENCE}
    """)

# ================================================================= CLAUDE: BLOOM specs
item("backend-01-zero-fee-config-spec", "BLOOM", "opus", ["docs/bark/engineering/zero-fee/"], [], DOCS,
     "Spec: zero-fee configuration across launch and trade, applying owner picks F1-F11 to the fees-01 inventory", f"""
    # backend-01-zero-fee-config-spec: the zero-fee configuration, as an implementable spec

    Repo: BLOOM · base: `main` · model: Opus 5.5 high · risk: HIGH (fee code is money path; this item writes a spec only)
    Commit subject: `docs(backend-01-zero-fee-config-spec): <summary>`

    {DEC}

    ## Why

    Zero fees on launchpad and trading are the day-one goal (7 Dec 17:22). The read-only inventory is BLOOM `docs/bark/recon-import/ZERO-FEE-CONFIG-INVENTORY.md` (#60). Charlie's 8 Dec picks decide the shape: **F1 B** (0% is the default in every profile; 0.68% kept only as a named "under review" profile), F2 (zero every Bark-controlled component; creator fee defaults to 0; venue, LP and network fees disclosed, not zeroed), F3 (`checkFee` treats 0 as valid), **F4 B** (keep a medium finding: no fee-based sniper protection), F5 (unknown venue fee shows "unknown", never 0 bps), F6 (migration surplus 0% protocol / 100% creator), F7 (retire legacy `launch.splitFee`, AUD-050; one fee path), F8 (keep referral/cashback/support code, no programme, no backfill), F9 (no decaying anti-sniper fee in v1), F10 (claim charges 0, cap mechanism stays), F11 (fee-asset policy unchanged).

    ## Deliverable: `docs/bark/engineering/zero-fee/SPEC.md` (+ `CHANGES.md` if long)

    1. For every inventory row (Z-ids): today's behaviour, target behaviour under F1-F11, the exact bark-recon file/symbol to change, tests that prove it (including "0% accepted everywhere a valid non-zero fee is"), and whether the code is protected (needs a row).
    2. A change plan split into queue-sized items (id, areas, depends, model: Fable for fee code), ordered so no two touch the same files, each ending as a draft PR that **needs Charlie's sign-off by merge** because it changes fee code.
    3. Disclosure requirements (consent screen fields) for venue, LP, network and priority costs (VISION principles).
    4. Open questions for Charlie (revenue model stays open).

    {BLOOM_DOCS}

    ## DONE when

    The spec covers every Z-row in the inventory (list any it leaves out and why), `git status --porcelain` is empty, and the PR text summarises the item list.
    """)

item("spec-order-contract-venue-adapters", "BLOOM", "opus", ["docs/bark/engineering/order-contract/"], [], DOCS,
     "Spec: typed Bark order contract mapped to Jupiter V2 / pump instructions; custody conflict as an owner question", f"""
    # spec-order-contract-venue-adapters: one order contract, several venue adapters

    Repo: BLOOM · base: `main` · model: Opus 5.5 high · risk: HIGH (order/execution design; spec only)
    Commit subject: `docs(spec-order-contract-venue-adapters): <summary>`

    {DEC}

    ## Why

    `{R}/research-11-competitor-api-docs-survey.md` F2/F3: Jupiter Swap/Trigger V2 changed (fees, custody, USD-only triggers), and Bark's order types are not written down as one contract. VISION: before consent show action, asset, recipient, total potential debit, costs, minimum receipt, expiry, cancellation/recovery; the user keeps control and an independent exit.

    ## Deliverable: `docs/bark/engineering/order-contract/SPEC.md`

    1. The typed order contract (market, limit, conditional/trigger, migration-wait), its states (align with bark-recon `packages/execution/src/order-state.ts` and AUD-006 "Outcome unknown. Don't retry."), and invariants (mint binding: see execution-003; slippage cap 10,000 bps, owner N7).
    2. Mapping tables to Jupiter V2 swap/trigger and pump.fun / PumpSwap instructions: what each venue can and cannot express; supply-basis rule for market-cap triggers.
    3. Custody: any venue mode that takes custody of user funds conflicts with VISION; write it as an exact owner decision ask with options; adopt nothing.
    4. 0% Bark fee everywhere (F1 B); venue fees disclosed (F2, F5).
    5. Proposed queue items to implement it in bark-recon (areas, Fable for money paths).

    {BLOOM_DOCS}

    ## DONE when

    The spec cites bark-recon paths and research-11 sections for every claim, marks unverified venue facts with their date, and `git status --porcelain` is empty.
    """)

# ================================================================= CLAUDE: bark-queue guardrails (opus)
item("queue-08-agent-guardrails", "bark-queue", "opus", ["bqueue.py", "guard/", "templates/", "tests/", "HOWTO.md", "opencode-permissions.json"], [], QQ,
     "Runner: tighter agent permissions and a post-item secret scan of logs and reports (research-12 F11, owner Q2)", f"""
    # queue-08-agent-guardrails: least privilege for queue agents

    Repo: bark-queue · base: `main` · model: Opus 5.5 high · risk: HIGH (secret exposure, runner authority)
    Commit subject: `queue(queue-08-agent-guardrails): <summary>`

    {DEC}

    ## Why

    `{R}/research-12-queue-throughput-review.md` F11 and owner Q2 (queue-08 first): Claude agents get `--add-dir` on the live queue home and the context pack even for code items, so an implement session could edit the live runner; `gh api`, `env`, `printenv` and secret-path reads are not denied; OpenCode relies on a PATH shim (`guard/`). Nothing scans `logs/` and `reports/` for leaked secrets.

    ## Required behaviour

    1. Code items: `--add-dir` only the context pack read-only and the item's report dir if needed; never the live queue home. Research items: only the reports dir. If Claude CLI cannot make an added dir read-only, deny `Edit`/`Write` on those paths with `--disallowedTools` patterns and test it.
    2. Deny for every role: `gh api`, `gh auth`, `env`, `printenv`, `cat`/`Read` of `~/.config/bark/`, `~/.ssh/`, `~/.config/gh/`, `*.env`; keep the existing denies.
    3. OpenCode: replace the PATH shim with OpenCode's permission configuration (`opencode-permissions.json`, loaded the documented way; check `~/.opencode/bin/opencode --help` and its docs offline) with the same denies; keep the shim as a second layer.
    4. After each item: scan that item's `logs/<id>/`, review files and report with the secret patterns from bark-recon `scripts/secret-scan.mjs` (copy the regexes, do not import); on a hit, redact the file in place, log "secret redacted in <file>" without the value, set the item `done-blocked` with note "possible secret in transcript", and never post that review to GitHub.
    5. Dry-run tests for 1, 2 and 4 (fake transcript containing a fake key shape).

    {BQ}

    {bq_done()}
    """)

# ================================================================= OPENCODE: bark-queue runner items (owner Q2/Q3)
item("queue-02-persist-review-rounds", "bark-queue", "standard", ["bqueue.py", "tests/", "HOWTO.md"], ["queue-08-agent-guardrails"], QQ,
     "Runner: persist review round and verdict across restarts; fail closed on an unknown GitHub PR list (research-12 F1, F5, F6)", f"""
    # queue-02-persist-review-rounds: keep the two-fix-round rule across restarts, and fail closed on GitHub errors

    Repo: bark-queue · base: `main` · model: standard (Qwen4 Max) · review: Gemini Argon
    Commit subject: `queue(queue-02-persist-review-rounds): <summary>`

    {DEC}

    ## Why

    `{R}/research-12-queue-throughput-review.md` F1, F5, F6 (owner Q2: queue-02 and queue-06 first; queue-06 is merged into this item):
    - A restart re-runs the review from round 0, so an item can get more than two fix rounds and already-paid reviews are redone.
    - `pr_merged` is not cached; an unknown PR list must stop new starts (fail closed), not count as "no overlap".

    ## Required behaviour

    1. Persist `round`, each reviewer's verdict and the fix-round count in `state/<id>/`; on resume continue at the recorded round; never overwrite an existing `reviews/<id>.roundN*.md`; total fix rounds per item ≤ `max_fix_rounds` across restarts.
    2. TTL-cache `pr_merged` (120 s), bound `gh` calls per poll, and when the open-PR list for a repo is unknown start nothing in that repo (reason logged once per minute).
    3. Dry-run tests: restart between review and fix keeps the round; unknown PR list blocks starts.

    {BQ}

    {bq_done()}
    """)

item("queue-03-routing-status-costs", "bark-queue", "simple", ["bqueue.py", "tests/", "HOWTO.md"], ["queue-02-persist-review-rounds"], QQ,
     "Runner: money routing on declared areas, waiting reason in status, effective model in the cost ledger (research-12 F2, F4, F7, F8)", f"""
    # queue-03-routing-status-costs

    Repo: bark-queue · base: `main` · model: simple (MiniMax M4) · review: Gemini Argon
    Commit subject: `queue(queue-03-routing-status-costs): <summary>`

    {DEC}

    ## Why

    `{R}/research-12-queue-throughput-review.md` F2, F4, F7, F8. Owner 8 Dec 19:10: OpenCode items touching money, wallet, on-chain or auth get Argon **plus** an extra Opus 5.5 high review (already implemented in `reviewers_for`; keep it).

    ## Required behaviour

    1. `MONEY_RE` matches **declared areas** only (not the title), plus an optional `review_model` override column read from the TSV if present; document it in HOWTO.md. Keep `protected-changes` and every current keyword.
    2. A reviewer from a paused pool must not stall an item whose implementer is in the other pool: wait for that pool (as today) but show the reason in status.
    3. `bqueue status` shows the waiting reason and current phase/reviewer for every non-terminal status.
    4. `costs/all.tsv`: record the effective model and effort (the Fable→Opus fallback included), skip rows for limit errors, and `bqueue costs` prints per-item and per-pool totals.
    5. Dry-run tests for 1, 3, 4.

    {BQ}

    {bq_done()}
    """)

item("queue-09-retry-cleanup-docs", "bark-queue", "simple", ["bqueue.py", "bqueue", "tests/", "HOWTO.md", "settings.json"], ["queue-03-routing-status-costs"], QQ,
     "Runner: `bqueue retry <id>`, worktree cleanup, log rotation, HOWTO refresh (owner Q3; research-12 F10, F12, F13, F15-F17)", f"""
    # queue-09-retry-cleanup-docs

    Repo: bark-queue · base: `main` · model: simple (MiniMax M4) · review: Gemini Argon
    Commit subject: `queue(queue-09-retry-cleanup-docs): <summary>`

    {DEC}

    ## Why

    Owner Q3 (8 Dec): add `bqueue retry <id>` for transient failures; no automatic retries. `{R}/research-12-queue-throughput-review.md` F10, F12, F13, F15, F16, F17.

    ## Required behaviour

    1. `bqueue retry <id>`: only for `failed` or `no-changes`; archives `state/<id>/status` and `note` to `state/<id>/history/` with a timestamp, logs who/when, and leaves branch/PR state so the item resumes. Refuses for any other status.
    2. Remove worktrees of items that are `done` and whose PR is merged or closed (`--keep` setting to opt out); never remove a worktree with uncommitted changes.
    3. Rotate `logs/runner.log` at 20 MB (keep 5).
    4. HOWTO.md: current model routing (owner 8 Dec 10:30 and 19:10), `bqueue pause` scope, the drain-then-restart rule, delete dead settings `max_parallel` and `opencode_usage_pause_pct` from code and docs.
    5. Dry-run tests for 1 and 2.

    {BQ}

    {bq_done()}
    """)

# ================================================================= OPENCODE: money-package test items (research-01)
def money_test(id, title, areas, why, model="hard", depends=(), newfile=None):
    nf = (f"You may create exactly one new test file: `{newfile}` (it is in the areas). Its top-level tests change `docs/package-index.md` and the README count, which #11/#12 also change; so regenerate them with `node scripts/index.mjs --write` and `node scripts/counts.mjs --write` only if this prompt's areas list them, else put new checks as subtests under **one** top-level test and report the index change under Needs Charlie's decision."
          if newfile else "Add checks inside existing top-level tests only.")
    item(id, "bark-recon", model, areas, list(depends), FIX, title, f"""
    # {id}: {title}

    Repo: bark-recon · base: `{TRUNK}` · model: {model} (OpenCode) · review: Gemini Argon **plus** Opus 5.5 high (money path, owner 8 Dec 19:10)
    Commit subject: `fix(review-{id}): <summary>`

    {DEC}

    ## Why

    {why}

    Source: `{R}/research-01-test-gap-money-packages.md` (read the package section and the matching "Suggested next steps" entry first). Money oracles and checks are allowed as **test-only** (5 Dec N8); they are not qualification artefacts.

    ## Files you may change (exactly)

    {chr(10).join('- `' + a + '`' for a in areas)}

    {nf}

    {TEST_ONLY}

    {RECON_GEN}

    {recon_done(["node --test packages/<package>/dist/test/<the files you changed>.js"])}

    {EVIDENCE}
    """)

money_test("test-curve-01-executable-history", "Curve: executable 1-64 step mixed histories conserve backing and fees",
           ["packages/frontier-curve/test/engine.synthetic.test.ts", "packages/frontier-curve/test/review.synthetic.test.ts"],
           "Add a test-side executable reducer and 1-64-step mixed buy/sell/exact-in/exact-out/dust/invalid sequences. Assert blocked and zero-net actions leave realized state unchanged, and accepted actions conserve per-asset backing and fee components. Include 0% fee configurations (owner F1 B: 0% is the default) in the generated cases.")
money_test("test-curve-02-graduation-replay", "Curve: replaying a finished migration is closed with zero new effects",
           ["packages/frontier-curve/test/parity.synthetic.test.ts", "packages/frontier-curve/test/fixtures/corpus.synthetic.ts"],
           "For both adapter paths feed a successful migration's `post` back into migrate, buy and sell; require `closed`, zero new effects and unchanged state. Add conflicting migration replays to the corpus. Localnet extensions are out of scope here.")
money_test("test-fees-01-consent-terminal-matrix", "Fees: idempotency-key mutation matrix, quarantine and zero-net reservation",
           ["packages/frontier-fees/test/store-contract.synthetic.ts", "packages/frontier-fees/test/store.synthetic.test.ts",
            "packages/frontier-fees/test/waterfall.synthetic.test.ts", "packages/frontier-fees/test/fixtures.synthetic.ts"],
           "Mutate every request field under a reused key, including cross-operation and post-restart pending conflicts; add first-attempt success and post-success quarantine cases; malformed-sheet rejection vectors; prove a positive-gross/zero-net review cannot reserve. **A 0% fee sheet must be accepted** (owner F1 B, F3); if today's code rejects it, add a labelled characterization and list it for `backend-01`. Keep all expected fee arithmetic unchanged.")
money_test("test-ledger-01-carry-terminal-recovery", "Ledger: exact 1/3-2/3 carry, restore/replay without a second receipt, terminal orderings",
           ["packages/frontier-ledger/test/accounting.test.ts", "packages/frontier-ledger/test/contract.synthetic.test.ts", "packages/frontier-ledger/test/history.synthetic.test.ts"],
           "Three one-unit holder-pool periods yielding exact 1/3 and 2/3 rights, pay A=1 and B=2, then restore/replay without a second receipt. Same-key field mutations, invalid no-effect releases, settle/release orderings, conflicting closure evidence, restart cases for batch, release and expense commands. Owner Q10 (a): one unregistered holder's exact share is a held lot bound to that holder.")
money_test("test-ledger-02-global-replay-boundary", "Ledger: characterize cross-session duplicate earnings (single-session dedupe boundary)",
           ["packages/frontier-ledger/test/history.synthetic.test.ts"],
           "Give two independent sessions/restored writers the same physical earning and collection and record whether liabilities duplicate. Label the result explicitly as a single-session/global-dedupe **boundary characterization**, not a passing global-replay qualification. Propose (in the PR text only) a shared economic-effect registry; do not implement it.",
           depends=["test-ledger-01-carry-terminal-recovery"])
money_test("test-launch-01-claim-ownership", "Launch: route payouts → claim policies → partial claims → canonical destinations",
           ["packages/launch/test/claims.test.ts", "packages/launch/test/routes.test.ts", "packages/launch/test/migration.test.ts"],
           "Compose route payouts, generated claim policies, accrual, partial claims and canonical destinations. Characterize post-accrual `setPolicy` replacement and duplicate-bucket last-write-wins as non-qualifying behaviour (prot-03 fixes duplicates). Both zero-share sides for split fee-key validation, and a migration-to-claim ownership fixture. Do not change fee policy.",
           depends=["prot-03-launch-validators"])
money_test("test-launch-02-rounding-properties", "Launch: rate/gross conservation, all-zero-rate config, monotone reserve release",
           ["packages/launch/test/launch.test.ts", "packages/launch/test/reserved.test.ts"],
           "Generated valid rate/gross conservation and dust identities, an explicit all-zero-rate configuration (owner F1 B), repeated accrual/claim conservation, small/awkward-supply reserve schedules; assert monotone cumulative release and exact final release; separately characterize non-integral configuration inputs.",
           depends=["test-launch-01-claim-ownership"])

# ================================================================= OPENCODE: execution / pump test items (research-02, -03)
def plain_test(id, title, model, areas, depends, src, why, review_note):
    item(id, "bark-recon", model, areas, depends, FIX, title, f"""
    # {id}: {title}

    Repo: bark-recon · base: `{TRUNK}` · model: {model} (OpenCode) · review: {review_note}
    Commit subject: `fix(review-{id}): <summary>`

    {DEC}

    ## Why

    {why}

    Source: `{src}` (read the findings and the matching "Suggested next steps" entry).

    ## Files you may change (exactly)

    {chr(10).join('- `' + a + '`' for a in areas)}

    {TEST_ONLY}

    {RECON_GEN}

    {recon_done(["node --test <the dist/test files you changed>"])}

    {EVIDENCE}
    """)

plain_test("test-exec-01-order-state-resolution", "Execution: unknown→landed/failed/pending after evidence and restart; markRejected; expiry immunity", "standard",
           ["packages/execution/test/order-state.test.ts", "packages/execution/test/order-store.test.ts"], ["rf-execution", "prot-01-execution-state-lows"],
           f"{R}/research-02-test-gap-execution-orders.md",
           "Closes F1/F2/F3/F11: drive unknown→landed/failed/pending after evidence arrives and after restart; pin the pre-submission chain-status contract (or assert the guard if rf-execution/prot-01 added one); markRejected success paths; submitted-order expiry immunity; restart continuation to terminal. AUD-006 boundary (6 Dec #7: prove it cannot still land and did not already execute; expiry alone is not enough).",
           "Gemini Argon plus Opus 5.5 high (execution is money path)")
plain_test("test-exec-02-keeper-entry-contracts", "Orders/entry: no double fire; migration waits; entry submit/double-submit contracts", "standard",
           ["packages/orders/test/keeper.test.ts", "packages/orders/test/orders.test.ts", "packages/orderentry/test/entry.test.ts"],
           ["exec-01-keeper-market-mint", "rf-messaging-gates"], f"{R}/research-02-test-gap-execution-orders.md",
           "Closes F4/F5/F6: tick→fire→mark-fired→tick no-double-fire loop; a migration order waits on `migrationSupport:\"unsupported\"` at the evaluate/tick seam; entry submit-without-markSigned, double-submit, requestQuote-while-busy, invalid-quote-field contracts. Include a mint-mismatch case only if exec-01 did not already cover it.",
           "Gemini Argon plus Opus 5.5 high (duplicate-submission semantics)")
plain_test("test-exec-03-runner-evidence-faults", "Runner: evidence sanitization table, fetch gaps, loop failure, stop-with-failed-write", "standard",
           ["packages/runner/test/runner.test.ts", "packages/runner/test/scheduler.test.ts", "packages/runner/test/observability.synthetic.test.ts"], [],
           f"{R}/research-02-test-gap-execution-orders.md",
           "Closes F7/F8/F9/F10/F13-runner: fetchEvidence sanitization table (incl. the `fetch-unresolved` downgrade), one-shot unknown fetch gap + reset, `loopFailed:true`, stop with a failed evidence write, invalid last-trade price suppression, empty-mint graduation edge. Put every case as a subtest inside an existing top-level test of these files (no new files, no new top-level tests). Do not touch `packages/runner/src/market.ts` or `market.test.ts` (protected F17; exec-01 owns them).",
           "Gemini Argon")
plain_test("test-pump-04-attribution-semantics", "Pump parsers: failed-tx semantics, router attribution, ByteReader bounds, v1 fee-bps projection", "standard",
           ["packages/pumpfun/test/parse.test.ts", "packages/pumpswap/test/parse.test.ts", "packages/solana/test/bytes.test.ts", "packages/solana/test/units.test.ts"],
           ["fold-11-sol-round4"], f"{R}/research-03-test-gap-pump-decoders.md",
           "Closes F5/F9/F10/F12/F13: pin failed-tx semantics, router-frame attribution and the `programIds` override, ByteReader u64/i64/i128 boundaries, the v1 fee-bps projection (characterize the zeroing), mulDiv/slippage negative and zero guards. Runs after #11 is folded (it changes the pump packages).",
           "Gemini Argon")
plain_test("test-pump-02-quote-boundaries", "Pump quote math: zero-fee configs, reserve caps, splitFromGross convergence, rounding direction (tests only)", "hard",
           ["packages/pumpswap/test/math.test.ts", "packages/pumpswap/test/buy.test.ts", "packages/pumpfun/test/curve.test.ts"],
           ["fold-11-sol-round4"], f"{R}/research-03-test-gap-pump-decoders.md",
           "F3+F4+F11, **tests only**: zero-fee configurations (owner F1 B), completion/reserve caps, non-positive effective depth, `splitFromGross` non-convergence, exact rounding-direction cases (\"to the lamport\" is ±1). Document today's behaviour as characterization where it is wrong; adding guards changes quote behaviour and is a separate item that needs Charlie (list it in the PR text).",
           "Gemini Argon plus Opus 5.5 high (quote math is money-adjacent)")

# ================================================================= OPENCODE: secrets / env / docs / deps / localnet
item("secrets-01-scan-shape-coverage", "bark-recon", "hard",
     ["scripts/secret-scan.mjs", "scripts/security-scan.synthetic.test.mjs", "docs/verification-local.md", "docs/runbooks/secret-scan.md"], ["rf-messaging-gates"], CI,
     "Secret scan: add bk_ keys, hex-64/128, byte-array keypairs, credential URLs and base58 shapes with controls (research-08 F1/F2)", f"""
    # secrets-01-scan-shape-coverage

    Repo: bark-recon · base: `{TRUNK}` · model: hard (Kimi K3.1 Pro) · review: Gemini Argon plus Opus 5.5 high (auth/key-adjacent)
    Commit subject: `ci(secrets-01-scan-shape-coverage): <summary>`

    {DEC}

    ## Why

    `{R}/research-08-secret-and-env-handling-audit.md` F1/F2: the scanner misses `bk_` keys, hex-64/128 private keys, 32/64-byte array literals (single and multi-line: Solana keypair JSON), credential assignments, credential-bearing URLs (`api-key`, `token`, userinfo) and base58 32-44 strings in key-like contexts.

    ## Required behaviour

    1. Add each shape with **synthetic** positive and negative controls in the existing synthetic test (generate fake values in the test; never paste a real-looking key into a committed file outside the test's generator).
    2. Keep false positives low: base58 only in key-like contexts (assignment to `*key*`, `*secret*`, `*seed*`, keypair JSON); public program IDs and mints in fixtures must not trip it (run it on the repo).
    3. Document the residual limits in `docs/runbooks/secret-scan.md`.

    {RECON_GEN}

    {recon_done(["node --test scripts/security-scan.synthetic.test.mjs", "node scripts/secret-scan.mjs"])}

    {EVIDENCE}
    """)

item("secrets-02-gitignore-keypair-patterns", "bark-recon", "simple", [".gitignore"], ["rf-messaging-gates"], CI,
     "Ignore *.env, *.pem, *.key, id.json and keypair*.json so key files cannot be committed (research-08 F3)", f"""
    # secrets-02-gitignore-keypair-patterns

    Repo: bark-recon · base: `{TRUNK}` · model: simple (MiniMax M4) · review: Gemini Argon plus Opus 5.5 high (key handling)
    Commit subject: `ci(secrets-02-gitignore-keypair-patterns): <summary>`

    {DEC}

    ## Why

    `{R}/research-08-secret-and-env-handling-audit.md` F3: standard keypair and certificate files are not ignored.

    ## Steps

    1. Add `*.env` (keep `.env.example` tracked with a `!` rule), `.env.*` except `.env.example`, `*.pem`, `*.key`, `id.json`, `keypair*.json`, `*-keypair.json`.
    2. Confirm with `git check-ignore -v` that no tracked file becomes ignored (`git ls-files -ci --exclude-standard` must print nothing) and that test fixtures that must stay tracked still are.

    {recon_done(["git ls-files -ci --exclude-standard", "node scripts/secret-scan.mjs"])}

    {EVIDENCE}
    """)

item("envdocs-01-env-example-sync", "bark-recon", "simple", [".env.example", "docs/env.md", "docs/venues/helius.md"], ["fold-11-sol-round4", "rpc-01c-rpc-private-endpoint"], DOCS.replace("docs(", "fix(review-"),
     "Sync .env.example and docs/env.md with the variables the code reads (research-08 F6)", f"""
    # envdocs-01-env-example-sync

    Repo: bark-recon · base: `{TRUNK}` · model: simple (MiniMax M4) · review: Gemini Argon
    Commit subject: `fix(review-envdocs-01-env-example-sync): <summary>`

    {DEC}

    ## Why

    `{R}/research-08-secret-and-env-handling-audit.md` F6: `.env.example` lacks `BARK_FRONTIER_PROFILE`, `BARK_SYNTHETIC_CHECK`, `BARK_SYNTHETIC_BASE_URL`, `BARK_DEVNET_KEYPAIR`; `docs/venues/helius.md` names `HELIUS_API_KEY` that nothing reads (or wire it: say which); `docs/env.md` lists the profile twice and classes the keypair variable wrongly. Owner D8: an unset `BARK_FRONTIER_PROFILE` refuses (gates-01 implements that): document it that way. `BARK_MAINNET_READ` is the explicit mainnet-read opt-in (owner Q8).

    ## Steps

    Empty placeholders only (never a value), one-line comment each. Fix the env doc rows. If `docs/env.md` is generated, regenerate it with its generator.

    {recon_done([])}

    {EVIDENCE}
    """)

item("docs-05d-cli-desc-flags", "bark-recon", "standard",
     ["packages/cli/package.json", "packages/cli/src/main.ts", "README.md", "docs/commands.md", "docs/commands.json"], ["fold-11-sol-round4", "fold-12-astra-round4"], FIX,
     "CLI: drop the false 'reconcile settlement' claim, add --rpc to four usage lines, regenerate README table and commands doc (research-05 F5/F6)", f"""
    # docs-05d-cli-desc-flags

    Repo: bark-recon · base: `{TRUNK}` · model: standard (Qwen4 Max) · review: Gemini Argon
    Commit subject: `fix(review-docs-05d-cli-desc-flags): <summary>`

    {DEC}

    ## Why

    `{R}/research-05-doc-vs-code-drift.md` F5 (package description claims settlement reconciliation the CLI does not do) and F6 (`--rpc` is accepted but missing from four usage lines). No behaviour change. The CLI defaults to devnet; mainnet reads need `BARK_MAINNET_READ` (owner Q8).

    ## Steps

    Fix the description and usage strings, then regenerate `README.md` (CLI table) and `docs/commands.md`/`.json` **with their generators**. Also fix research-05 F4 (README import examples: `formatAmount` from `@bark/solana`, import `quoteBuyWithBudget`) and F8 (label the Layout excerpt) since README is in your areas.

    {recon_done(["node packages/cli/dist/src/main.js --help"])}

    {EVIDENCE}
    """)

item("docs-05e-lifecycle-doc-gate", "bark-recon", "simple", ["scripts/check-all.mjs", "docs/verification.json", "docs/verification.md", "docs/gates.md"],
     ["ci-02-workflow-schema-runner-pin", "gate-freeze-runner-registers"], CI,
     "Wire lifecycle-doc --check into the aggregate gates so docs/lifecycle.md cannot drift (research-05 F7)", f"""
    # docs-05e-lifecycle-doc-gate

    Repo: bark-recon · base: `{TRUNK}` · model: simple (MiniMax M4) · review: Gemini Argon
    Commit subject: `ci(docs-05e-lifecycle-doc-gate): <summary>`

    {DEC}

    ## Why

    `{R}/research-05-doc-vs-code-drift.md` F7: `scripts/lifecycle-doc.mjs` has a `--check` mode but no gate runs it, so `docs/lifecycle.md` can drift silently.

    ## Steps

    Add it to `scripts/check-all.mjs` the way neighbouring doc gates are wired; regenerate `docs/verification.json`/`.md` with their generator; add the row to `docs/gates.md`. If `docs/review/attack-surface.md` would change, stop and report it under Needs Charlie's decision.

    {recon_done(["node scripts/lifecycle-doc.mjs --check"])}

    {EVIDENCE}
    """)

item("dep-02-toolchain-hash-inventory", "bark-recon", "standard", ["docs/frontier/DEPENDENCIES.md", "docs/supply-chain.md"], [], DOCS.replace("docs(", "fix(review-"),
     "Record SHA-256 pins for the Solana CLI 4.1.2 and Agave 2.3.13 validator binaries used by localnet/devnet (research-04 F3)", f"""
    # dep-02-toolchain-hash-inventory

    Repo: bark-recon · base: `{TRUNK}` · model: standard (Qwen4 Max) · review: Gemini Argon
    Commit subject: `fix(review-dep-02-toolchain-hash-inventory): <summary>`

    {DEC}

    ## Why

    `{R}/research-04-dependency-security-audit.md` F3: the operator-installed Solana CLI and Agave validator binaries used by the localnet/devnet lanes have no recorded digests, unlike the platform-tools pin.

    ## Steps

    1. Locate the installed binaries on this server (`command -v solana solana-test-validator cargo-build-sbf`, `solana --version`); compute `sha256sum` of each binary. Do not download or install anything.
    2. Add a "Toolchain binaries" section to `docs/frontier/DEPENDENCIES.md` mirroring the platform-tools pin pattern (version, path pattern, sha256, observed date, host "netcup"), and a short pointer in `docs/supply-chain.md`.
    3. If a binary is not installed, write "not installed on netcup (observed <date>)", never a guessed hash.

    {recon_done([])}

    {EVIDENCE}
    """)

item("localnet-01-harness-flake-hardening", "bark-recon", "standard",
     ["packages/frontier-localnet/src/harness.localnet.ts", "packages/frontier-localnet/src/selection.ts", "packages/frontier-localnet/test/self.localnet.mjs", "docs/audit/protected-changes.md"],
     ["fold-12-astra-round4"], FIX, "Localnet harness: port-bind retry, build timeout, budgets, orphan-validator cleanup, typed toolchain block (research-09 F2-F6)", f"""
    # localnet-01-harness-flake-hardening

    Repo: bark-recon · base: `{TRUNK}` · model: standard (Qwen4 Max) · review: Gemini Argon plus Opus 5.5 high (protected path)
    Commit subject: `fix(review-localnet-01-harness-flake-hardening): <summary>`

    {DEC}

    ## Why

    `{R}/research-09-localnet-harness-audit.md` F2-F6, a prerequisite for a trustworthy gates-02 lane on the shared host (three self-hosted runners share it). `packages/frontier-localnet/` is a protected whole path.

    ## Required behaviour

    1. Detect bind failures and retry on another port (bounded); build timeout; configurable RPC/confirmation budgets with today's defaults; no orphan validators (non-detached spawn with process-group kill on parent exit, or a watchdog); a typed "toolchain missing/blocked" exit distinct from a test failure.
    2. Localnet only: never point at devnet/mainnet; never sign with anything but the harness's generated local keys.
    3. Extend `self.localnet.mjs` for each behaviour (run it if `solana-test-validator` is installed; otherwise say so).

    {PROT}

    {RECON_GEN}

    {recon_done([])}

    {EVIDENCE}
    """)

item("docs-01-context-pack-refresh", "BLOOM", "simple", ["docs/bark/context/BACKLOG.md", "docs/bark/context/STATE.md", "docs/bark/context/VISION.md"], [], DOCS,
     "Context pack: replace the stale 4 Dec BACKLOG with the 8 Dec backend backlog; refresh STATE and VISION trunk wording", f"""
    # docs-01-context-pack-refresh

    Repo: BLOOM · base: `main` · model: simple (MiniMax M4) · review: Gemini Argon
    Commit subject: `docs(docs-01-context-pack-refresh): <summary>`

    {DEC}

    ## Why

    `docs/bark/context/BACKLOG.md` still ranks chart-UI work from 4 Dec, though the UI queue is paused (7 Dec 17:26 #4) and backend comes first. `{R}/research-06-backlog-grooming-proposal.md` contains a full proposed replacement (unified diff). The 8 Dec owner decisions (DECISIONS.md, PR #63) changed several of its rows.

    ## Steps

    1. Apply research-06's proposed BACKLOG.md, then update it with the 8 Dec decisions: #18/#20/#21 dispositions (N1-N3), prot-* released one at a time (N8), the #11/#12 fold (I8), gate redesign items (G1-G10), zero-fee spec (F-picks), the devnet rehearsal settings (R1-R11), the bark-queue repo (Q1). Rank direction only; the queue (`QUEUE.md`) holds items.
    2. `STATE.md`: trunk is `main` for BLOOM and `{TRUNK}` for bark-recon; list open PRs from `gh pr list` on both repos (numbers and titles only).
    3. `VISION.md`: fix "never stale main" / integration-branch wording to the new `main` (7 Dec 17:26 #2). Change nothing else in VISION.
    4. Do not touch `DECISIONS.md` (PR #63 owns it).

    {BLOOM_DOCS}

    ## DONE when

    The three files are consistent with DECISIONS.md (7-8 Dec), every claim of a PR state is dated, and `git status --porcelain` is empty.
    """)

item("spec-all-in-cost-disclosure", "BLOOM", "standard", ["docs/bark/engineering/cost-disclosure/"], ["backend-01-zero-fee-config-spec"], DOCS,
     "Spec: all-in cost disclosure on the consent screen (platform, protocol, priority, tip, MEV surcharge, slippage bounds) with 0% Bark fee", f"""
    # spec-all-in-cost-disclosure

    Repo: BLOOM · base: `main` · model: standard (Qwen4 Max) · review: Gemini Argon plus Opus 5.5 high (fee-adjacent)
    Commit subject: `docs(spec-all-in-cost-disclosure): <summary>`

    {DEC}

    ## Why

    `{R}/research-11-competitor-api-docs-survey.md` F5/F6/F8 and VISION's consent principle (show action, asset, recipient, total potential debit, costs, minimum receipt, expiry, cancellation/recovery before consent). Owner F2: venue, LP and network fees are disclosed, not zeroed; F5: an unreported venue fee shows "unknown", never 0 bps; F1 B: Bark's own fee is 0% by default.

    ## Deliverable: `docs/bark/engineering/cost-disclosure/SPEC.md`

    Itemized consent-screen rows per action (launch, buy, sell, claim, migrate), the source of each number, the unknown/unavailable/observed states, the pump fee schedule marked "unverified, observed 2026-12-08", preset caps (slippage ≤ 10,000 bps, owner N7), and how backend-01's fee configuration feeds it. Spec only; no code.

    {BLOOM_DOCS}

    ## DONE when

    Every row cites its source and `git status --porcelain` is empty.
    """)

# ================================================================= OPENCODE: research (reports only)
def research(id, repo, model, areas, title, body):
    item(id, repo, model, areas, [], "-", title, f"""
    # {id}: {title}

    Repo: {repo} · kind: research (report only) · model: {model} (OpenCode)

    {DEC}

    {textwrap.dedent(body).strip()}

    {RESEARCH}
    """, kind="research")

research("res-jupiter-v2-delta", "BLOOM", "standard", ["docs/research/", "docs/bark/"], "Jupiter Swap/Trigger V2: dated delta against Bark's October venue records", f"""
    ## Question

    What changed in Jupiter Swap V2 and Trigger V2 since BLOOM's October venue records (endpoints, fee schedule including the 50 bps <24 h tokens rule, custody model, integrator fees, USD-only triggers), and which Bark specs now cite stale facts? Start from `{R}/research-11-competitor-api-docs-survey.md` F1/F2/F3/F9 and search BLOOM `docs/` for Jupiter references (`git -C /home/bark/code/BLOOM grep -n -i jupiter origin/main -- docs`). Public docs only, with access dates; no sign-ups, no keys.
    """)
research("res-safety-data-coverage", "BLOOM", "standard", ["docs/research/", "docs/bark/"], "Token-safety data coverage: GoPlus Solana beta, DEX Screener boosts, unknown/unavailable/observed mapping", f"""
    ## Question

    For each risk flag Bark plans to show (mint/freeze authority, LP lock, holder concentration, honeypot simulation, dev wallet history, boosts/ads), which public source covers Solana tokens today, with what blind spots, and how should each map to Bark's **unknown / unavailable / observed** states (VISION: missing evidence never implies safety)? Start from `{R}/research-11-competitor-api-docs-survey.md` F7 and bark-recon `packages/simulate/`, `packages/venues/`. Separate paid boosts/ads from organic signals. Public docs only.
    """)
research("res-launchpad-readiness-gaps", "BLOOM", "standard", ["docs/bark/", "docs/research/"], "Launchpad backend readiness: gaps for alerts (Q14), appeals (Q07), private alpha (#21) and conduct enforcement (Q04)", f"""
    ## Question

    `{R}/research-06-backlog-grooming-proposal.md` names backend-02: for the first public product (VISION module A), which backend pieces exist in bark-recon (`git -C /home/bark/code/bark-recon ls-tree -r --name-only origin/{TRUNK} packages`) and which are missing for: first-party informational alerts (6 Dec #14), one free independent moderation appeal plus material-error correction (#12), private-alpha invite/waitlist measures (#21: note the measures are not written down in DECISIONS.md, owner D6 B), conduct-list enforcement with corroboration (#18), the support trail (module G). Output a gap table with proposed spec items; no code.
    """)
research("res-base-bnb-survey", "BLOOM", "standard", ["docs/research/", "docs/bark/"], "Base and BNB qualification survey: launchpads, venues, data sources (owner H09: Solana first, then Base/BNB)", f"""
    ## Question

    What does Bark need to qualify Base and BNB as its own work (owner 7 Dec 17:22 H09; AstraSol is not on the critical path)? Survey public docs for the main launchpad/bonding-curve venues and DEXes on each chain, their licences (6 Dec #6: programme-specific licence clearance), data sources, and which bark-recon abstractions (`packages/venues/`, `packages/solana/`) are Solana-specific. Output a qualification plan outline and open questions; public documentation only, no sign-ups.
    """)
research("res-import-licence-inventory", "BLOOM", "standard", ["docs/bark/recon-import/", "phase-a/", "engineering/"],
         "Import licence inventory: nested LICENSE/NOTICE files, package manifests and the MIT-at-root question for legal (owner I6)", f"""
    ## Question

    Owner I6 (8 Dec): take bark-recon's root README, package.json and MIT LICENSE unchanged, and ask the existing legal team now whether MIT at the root is fine next to BLOOM's retained research excerpts. Produce the evidence legal needs: every LICENSE*/NOTICE* file and licence field in both repos (BLOOM `origin/main`, bark-recon `origin/{TRUNK}`), `phase-a/package*.json`, `engineering/ae-pilot/package*.json`, `requirements-bark-control-app.txt`, retained third-party excerpts in BLOOM (e.g. paths containing `raydium-sdk-V2`, Meteora references: the Meteora DBC copy is held for legal, 6 Dec #6), and the exact questions for legal in plain English. Start from `{R}/research-10-bloom-import-readiness.md`. Change nothing.
    """)

# ---------------------------------------------------------------- write
os.makedirs(f"{HOME}/planner", exist_ok=True)
rows = []
for it in ITEMS:
    open(f"{HOME}/prompts/{it['id']}.md", "w").write(it["body"])
    rows.append("\t".join([it["id"], it["repo"], "@trunk", it["model"], it["id"] + ".md", it["areas"], it["depends"], it["subject"], it["title"], it["adopt"], it["kind"]]))
open(f"{HOME}/planner/batch2-2026-12-08.tsv", "w").write("\n".join(rows) + "\n")
print(len(ITEMS), "items")
from collections import Counter
print(Counter(it["model"] for it in ITEMS))
