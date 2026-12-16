# queue-51: stale registers on main are not a red main (Charlie t253u, 16 Dec 2026)

BLOOM #283 (docs-registers-conflict-free) moves the package-derived parts of the generated registers into per-package
fragments (`docs/registers.d/<pkg>.json`). Pull requests commit only their fragments, so two PRs on different packages no
longer conflict on README.md, docs/package-index.md or the counts files, and merges stop needing a merge-main and a new full
CI run each. On main the index and counts gates still require the five aggregates to equal the rendering of the fragments
(nothing is loosened in BLOOM), so after a merge that adds tests main's CI fails exactly those two gates until a
`ci(docs-registers-refresh)` pull request lands.

`hooks/main-watch.sh` (t248) used to write MAIN-RED for that, which stops every ready-to-merge label and full-CI request. Now,
when the only red workflow on main is CI, it asks `hooks/registers-stale.sh <run> <sha>`:

1. `hooks/regstale.py`: the failed jobs are only `gates (22)` / `gates (24)` (and `CI result`); every other job passed or
   skipped; check-all's final `failed: ...` line names only `index`, `counts`, `map`, `selftest` and `unit tests` (index
   always among them), and every detail line check-all printed for each of those gates is an aggregate staleness form
   (queue-51b, see `queue-51b-registers-stale-selftest.md`).
2. A detached checkout of that commit (the authority): `node scripts/registers-refresh.mjs --check` reports stale; the
   rendering changes only the five aggregates; after it `index.mjs --check --mode=main`, `counts.mjs --check --mode=main` and
   `map-check.mjs` (main mode: the commit is on origin/main) pass; then, after `npm run build` as in CI,
   `node scripts/selftest.mjs` and `npm test` pass. Each step has at most what is left of `REGSTALE_BUDGET_S` (1740 s, under
   main-watch's 1800 s); a failure or a time-out there is a cached `not`.

main-watch only reads the cached verdict of the exact sha it judges (`registers-stale/<sha>.verdict`) and starts the check in
the background when there is none, so a cron tick never waits on it. Only `stale-only` writes `REGISTERS-STALE` (since, verdict,
run) instead of MAIN-RED; STATUS.md shows it and T3 opens the refresh PR with `~/bin/t3-registers-refresh.sh`. No verdict yet,
`not`, `unknown` (a transient gh/git/npm failure, never cached), more than one red run or workflow, or staleness older than
`REGSTALE_MAX_S` (6 h) stays MAIN-RED. The check-out is a private `mktemp -d` folder under the queue home. Every other workflow
and every other gate keeps the t248 rule.

Each failed `gates` job must itself print exactly one check-all `failed: ...` line (the line that is `failed: ` right after
the timestamp; selftest's `selftest failed: 1 check(s)` is not it) whose gates match its `FAIL <gate>` lines; a gates job that
died before check-all is `not`. Every other job must have passed (only `light`, which skips on every push, may be skipped).
A stale fragment (main 28238a8e: `docs/registers.d/venues.json is stale`) is a real red and stays `not`, in the log check and
again in the local check, where index still fails after the refresh.

Owner decision (review t3rev-bq35 item 5): this narrows t248's "every push to main must be fully green" to "fully green except
verified register staleness for at most 6 h". T3 took it under Charlie's t253u delegation (high-quality output at speed and
volume): BLOOM's gates are unchanged, each stale main commit is still checked in full, and the refresh is bounded.
