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
