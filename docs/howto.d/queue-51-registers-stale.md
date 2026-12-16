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
   skipped; check-all's final `failed: ...` line names only `index` and `counts`.
2. A detached checkout of that commit: `node scripts/registers-refresh.mjs --check` reports stale; after rendering,
   `index.mjs --check --mode=main` and `counts.mjs --check --mode=main` pass; the rendering changed only the five aggregates.

main-watch only reads the cached verdict of the exact sha it judges (`registers-stale/<sha>.verdict`) and starts the check in
the background when there is none, so a cron tick never waits on it. Only `stale-only` writes `REGISTERS-STALE` (since, verdict,
run) instead of MAIN-RED; STATUS.md shows it and T3 opens the refresh PR with `~/bin/t3-registers-refresh.sh`. No verdict yet,
`not`, `unknown` (a transient gh/git/npm failure, never cached), more than one red run or workflow, or staleness older than
`REGSTALE_MAX_S` (6 h) stays MAIN-RED. The check-out is a private `mktemp -d` folder under the queue home. Every other workflow
and every other gate keeps the t248 rule.

Each failed `gates` job must itself print check-all's `failed: ...` line naming only `index` / `counts` (a gates job that died
before check-all is `not`), and every other job must have passed (only `light`, which skips on every push, may be skipped).

Owner decision (review t3rev-bq35 item 5): this narrows t248's "every push to main must be fully green" to "fully green except
verified register staleness for at most 6 h". T3 took it under Charlie's t253u delegation (high-quality output at speed and
volume): BLOOM's gates are unchanged, each stale main commit is still checked in full, and the refresh is bounded.
