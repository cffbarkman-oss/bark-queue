# queue-51: stale registers on main are not a red main (Charlie t253u, 16 Dec 2026)

BLOOM #283 (docs-registers-conflict-free) moves the package-derived parts of the generated registers into per-package
fragments (`docs/registers.d/<pkg>.json`). Pull requests commit only their fragments, so two PRs on different packages no
longer conflict on README.md, docs/package-index.md or the counts files, and merges stop needing a merge-main and a new full
CI run each. On main the index and counts gates still require the five aggregates to equal the rendering of the fragments
(nothing is loosened in BLOOM), so after a merge that adds tests main's CI fails exactly those two gates until a
`ci(docs-registers-refresh)` pull request lands.

`hooks/main-watch.sh` (t248) used to write MAIN-RED for that, which stops every ready-to-merge label and full-CI request. Now,
when the only red workflow on main is CI, it asks `hooks/registers-stale.sh <run> <sha>`:

1. `bqlib/regstale.py`: the failed jobs are only `gates (22)` / `gates (24)` (and `CI result`); every other job passed or
   skipped; check-all's final `failed: ...` line names only `index` and `counts`.
2. A detached checkout of that commit: `node scripts/registers-refresh.mjs --check` reports stale; after rendering,
   `index.mjs --check --mode=main` and `counts.mjs --check --mode=main` pass; the rendering changed only the five aggregates.

Both hold: `REGISTERS-STALE` is written (sha, run, verdict) instead of MAIN-RED, and T3 opens the refresh PR. Anything else,
any gh error: MAIN-RED as before. While a verdict is still being computed MAIN-RED is left as it is (the UNKNOWN rule). The
verdict is cached per commit in `registers-stale/<sha>.verdict`. Every other workflow and every other gate keeps the t248 rule.
