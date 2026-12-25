# ci-30: hooks/regstale.py accepts BLOOM's gate shards (Charlie, 25 Dec 2026)

BLOOM's ci-30 pull request runs the gates in parallel jobs named `shards (<node>, <shard>)`. The jobs `gates (22)` and
`gates (24)` read their results and print what one `npm run check` prints, in a step of the same name. A shard with a failed
gate is red itself, so that "Re-run failed jobs" runs it again.

Without this change `regstale` answers `not` ("other failed jobs: shards ...") for every run with stale registers, because
it knew only red `gates` jobs. That fails closed, but the runner then starts an agent fix instead of merging main, and
main-watch writes MAIN-RED instead of REGISTERS-STALE.

A failed shard job is now accepted when all of this holds:

- its only failed step is its own gate step, `Run node scripts/gate-shards.mjs run <shard>`; every other step passed, except
  artifact uploads that belong to another shard and are skipped;
- the `gates` job of its Node version failed too. That job still decides, with the unchanged rules: nothing but aggregate
  staleness in its output. A shard that crashed leaves no result, which fails its gates there and is not staleness.

Runs without shards read as before. Merge and deploy this before BLOOM's ci-30 pull request. Undo: revert the commit.
Test: `python3 -I tests/test_regstale_gate_shards.py`.
