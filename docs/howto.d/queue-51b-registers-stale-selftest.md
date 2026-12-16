# queue-51b: REGISTERS-STALE reads selftest, map and unit tests (T3, Charlie t253u, 16 Dec 2026)

queue-51's first verdicts showed that a pure aggregate staleness on BLOOM main fails more check-all gates than `index` and
`counts`. Main 160a0bed (CI run 49713948386) failed `index, counts, selftest, map, unit tests` in both gates legs, and queue-51
read selftest's own `selftest failed: 1 check(s)` as a gate named `1 check(s)`. So it could only ever say `not`.

## What hooks/regstale.py accepts now

Gate names come only from check-all's final per-job line, the one that is `failed: a, b` right after the timestamp. There must
be exactly one such line per failed gates job, its gates must equal the job's `FAIL <gate> (Nms)` lines, and `index` must be
among them. Between passing gates only perf-budgets' report lines may appear. Each failed gate's detail lines (blank lines
ignored) must be:

| gate | detail lines |
|---|---|
| index | `package index failed (main mode):`, then only aggregate problems |
| counts | `counts failed:`, then only aggregate problems |
| map | `map references failed:`, then only aggregate problems |
| unit tests | `> <pkg> pretest`, `> node scripts/index.mjs --check`, then the index form. npm's pretest stopped the tests |
| selftest | `  ok   ...` mutation lines, one `  FAIL the real tree does not pass: ...` line that is nonzero only in index, map and/or counts, and then `selftest failed: 1 check(s)` |

An aggregate problem is `  - <aggregate> has stale counts; run node scripts/counts.mjs --write`, or
`  - docs/package-index.md is stale; ...` / `  - README.md package table is stale; ...` with BLOOM's
`run node scripts/index.mjs (on main) or node scripts/registers-refresh.mjs`. The aggregates are README.md,
docs/package-index.md, docs/architecture.md, docs/state-of-the-project.md and docs/research/bark-map.md. A header that is
missing or not first means check-all's 25-line tail cut the output, so the gate is `not`. For selftest the count `1 check(s)`
covers the cut part: any failed mutation makes it 2 or more.

Everything else is `not`. That includes a fragment (`docs/registers.d/<pkg>.json is stale`, main 28238a8e), `(pr mode)`,
`matrix distribution is stale`, map's `the map and generated package index disagree ...` (deliberately left out),
`gate process error:`, a TAP failure, a stack trace, any other gate, and any other job.

## Why the local verification also builds and runs npm test

On a push to main BLOOM's `unit` jobs skip their steps, so main's unit tests run only in the gates job's `unit tests` gate. In
a stale commit that gate fails in `npm test`'s pretest (`index.mjs --check`) before any test runs. hooks/registers-stale.sh
stays the authority. After the refresh it requires `index.mjs --check --mode=main`, `counts.mjs --check --mode=main` and
`map-check.mjs` to pass, then `npm run build`, then `node scripts/selftest.mjs` (the real tree passes all eleven checks and
every mutation is caught) and `npm test`, all in main mode. Main mode holds because the commit must be on origin/main, as in
CI. Each step gets at most what is left of `REGSTALE_BUDGET_S` (1740 s; main-watch kills the check after 1800 s). A failing
or timed-out step is a cached `not <step> ...`, so a slow host gives MAIN-RED rather than a check that restarts on every tick.

Tests: `tests/test_regstale.py` embeds check-all's real output from run 49713948386 (gates (22), both legs) and the queue-51b
excerpt of run 49707948737. It drives `hooks/registers-stale.sh` against a stub BLOOM checkout with a fake gh and npm.

## queue-51c: job steps, log edges and BLOOM's environment (T3 review t3rev-bq36-50026cae)

- **Job steps.** `gh run view --json jobs` lists each job's steps. In each failed gates job exactly one step may fail, and
  it must be the only step named `Run npm run check`. Every other step that is not a `Post ...` step must be completed with
  success. A later `if: always()` step that fails for a real reason, or a normal step that the failure skipped, is `not`.
  In run 49713948386 the five upload-artifact steps passed and only setup-node's post step was skipped.
- **Log edges.** Before the first gate line the log may hold only the runner's `##[group]Run npm run check` … `##[endgroup]`
  echo (as the first lines), npm's `> <pkg> check` / `> node scripts/check-all.mjs` and blank lines. After check-all's
  final `failed:` line it may hold only the runner's `##[error]Process completed with exit code N.` and blank lines. Any
  other line is `not`.
- **Selftest's real-tree line.** A check named twice, or keys run together (`index=1map=1`), is `not`.
- **BLOOM's environment** (owner decision by T3 under Charlie's delegation). `npm ci`, every `node scripts/...`,
  `npm run build` and `npm test` run as
  `env -i PATH=$PATH HOME=<mktemp -d in the private directory> LANG=C.UTF-8 TZ=UTC CI=1`. GH_TOKEN, GITHUB_TOKEN,
  GH_CONFIG_DIR and the queue's HOME do not reach BLOOM code. This hides credentials from the environment and from `$HOME`.
  It is not a sandbox: BLOOM code still runs as the queue user and could read files by absolute path. npm's cache sits in
  the throwaway HOME, so `npm ci` downloads the dependencies again for each verified sha.
- **Layout.** The private directory `registers-stale/wt.XXXXXX` holds the checkout in `src` and the HOME next to it, so the
  refresh's `git status` sees neither. A directory left by a run killed with SIGKILL is removed by the next run, under the
  lock.
- **Time.** Every BLOOM command, the `git fetch` and `regstale.py` get at most what is left of `REGSTALE_BUDGET_S`. A
  budget of 0 is `not out of time`, never `timeout 0` (no limit). Each runs under `timeout -k 30`. main-watch starts the
  verification under `timeout -k 60 1800`. On TERM, registers-stale.sh kills the running step's process group (timeout
  leads its own group, so the TERM would not reach a step that ignores it). It then exits, and the checkout is removed.
- **Known limit.** The local `npm test` runs on the host's single Node version, while CI's gates use 22 and 24.

Tests: `tests/test_regstale.py` covers each failed, skipped or incomplete step, including a later failing `if: always()`
upload step; lines before the first gate and after the final line; the real-tree parse; which variables reach every stub
(GH_TOKEN, GITHUB_TOKEN and the caller's HOME do not); a cached `not` for budget 0 and for a hanging step; TERM against a
step that ignores it (it returns at once, removes the checkout and kills the step); and removal of a killed run's leftover
checkout.
