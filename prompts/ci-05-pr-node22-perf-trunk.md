# ci-05-pr-node22-perf-trunk: PRs run Node 22 without perf-budgets; the trunk keeps Node 22 + 24 and perf-budgets

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: Opus 5.5 · second reviewer: Fable (G10: gate change, two reviewers)
Commit subject: `ci(ci-05-pr-node22-perf-trunk): <summary>` (gate 11 accepts only this form). Draft PR only; Charlie merges.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (8 Dec G1–G10, all 9 Dec sections, and **9 Dec late Q3**). Hard rules: no fee, money, signing or mainnet changes; no secrets; never weaken a gate; no merge, approve or force-push.

## Why (owner pick Q3, 9 Dec late, A)

Every push to a bark-recon PR starts 8 jobs (build, unit, system, gates × Node 22 and 24) on Bark's self-hosted runners, and the server is CPU-bound; CI runs wait up to 4 hours. The gates job takes 17–20 min, 8.7 of them perf-budgets, which is report-only. Charlie decided: **pull requests run Node 22 only and skip the perf-budgets measurement; trunk runs keep Node 22 + 24 and perf-budgets. Every gate still runs on every PR.**

## Start

This worktree was created from the trunk before bark-recon #63 (ci-03, `concurrency: cancel-in-progress`) merged. The queue starts you only after #63 merged (same files). First `git fetch -q origin && git reset --hard origin/frontier/round3b-2026-12` (you have no commits yet), and keep #63's concurrency block exactly.

## What to do

1. `.github/workflows/ci.yml`:
   - A run is a **trunk run** when it is a `push` or `workflow_dispatch` event, or a `pull_request` whose head branch is the trunk (`frontier/round3b-2026-12`; that is PR #10, the trunk's own CI). Every other run is a **PR run**.
   - Keep the matrix `node: [22, 24]` and the job names, so the check names (`build (22)` … `gates (24)`) stay the same. That matters for I5, which makes them required checks after the import. On PR runs the Node 24 legs must report success **without doing the work**: for example a job-level `env` flag computed from `matrix.node` and the run kind, plus `if:` on every step. If you find a cleaner way that keeps the check names, report success and needs no runner time, use it and explain it.
   - `BARK_PERF_RUN` is `"1"` on trunk runs and `"0"` on PR runs, so perf-budgets prints "not-run" on PRs. Keep the artifact uploads working.
   - Add `workflow_dispatch:` so T3 can start a full run on any branch. Do **not** add a `schedule:` trigger: scheduled runs use the default branch (`main`, the old trunk), so they would test the wrong code. Say so in the PR text.
2. `scripts/ci-workflow-schema.mjs` and `scripts/ci-workflow-schema.synthetic.test.mjs`: update the expected workflow to exactly the new shape. Add tests showing that a workflow which drops a gate, drops Node 22 on PRs, or turns perf on/off the wrong way is rejected. The schema stays strict (deep-equal); do not loosen it.
3. Docs: `docs/ci.md` (replace "neither matrix leg substitutes for the other" with the owner rule and its date), `docs/env.md` (`BARK_PERF_RUN`), `docs/performance.md` if it says perf runs on every PR, and `docs/verification.md` / `docs/verification.json` only if a gate row changes.

## Done when

- `npm run build`, `node scripts/ci-workflow-schema.mjs` and its synthetic test pass, and `npm run check` passes apart from the trunk's known red line (P12: no new protected-regions line).
- The PR text shows, by event and branch, which legs and perf run, and estimates the CI time saved per PR push.
- The PR text lists what stays unverified. The real proof is this PR's own CI run: its Node 24 legs should finish within seconds.
