# queue-62: settled rows leave their implicit registers out of the areas file (T3, 18 Dec 2026)

**Why.** BLOOM's commit-scope gate refuses an areas file over 1 MiB (`scripts/check-commit-scope.mjs`). queue-49 adds about 70
generated-register paths (`docs/registers.d/*.json` and the six aggregates) to every BLOOM code row. On 17 Dec 23:14 the signed file
reached 1,052,265 bytes, and every CI run, on main and on every PR, failed commit scope.

**Rule.** CI checks only a PR's own commits or one push's commits. So `write_areas_file` leaves a row's implicit areas out only when
the row is settled: its status is terminal, it finished more than `implicit_areas_settled_days` ago (default 3, so a merge's push run
still finds them), and its PR is not open in the last saved open-PR list (`state/open-prs-<repo>.json`, written by
`bqlib.github.open_prs` after each full read; a copy over an hour old, missing or unreadable keeps every row's implicit areas).
Declared areas, waivers and fragments never change. The runner logs a WARNING when the file passes 900,000 bytes.

**Undo.** `"implicit_areas_settled_days": 0` in settings.json restores the old file.
