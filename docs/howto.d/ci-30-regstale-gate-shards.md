# ci-30: hooks/regstale.py accepts BLOOM's gate shards (Charlie, 25 Dec 2026)

BLOOM's ci-30 pull request runs the gates in parallel jobs named `shards (<node>, <shard>)`. The jobs `gates (22)` and
`gates (24)` read their results and print what one `npm run check` prints, in a step of the same name. A shard with a failed
gate is red itself, so that "Re-run failed jobs" runs it again.

Without this change `regstale` answers `not` ("other failed jobs: shards ...") for every run with stale registers, because
it knew only red `gates` jobs. That fails closed, but the runner then starts an agent fix instead of merging main.

A failed shard job is now accepted when all of this holds:

- its shard name is one of the known stale-capable shards (`pool`, `selftest`, `unit-1`..`unit-4`; `audit`, `cli`, `perf`,
  and unknown shard names are always rejected);
- its only failed step is its own gate step, `Run node scripts/gate-shards.mjs run <shard>`; the mandatory first artifact
  upload after that step succeeded; and every other non-`Post ...` step passed (only subsequent conditional artifact uploads
  for other shards may be skipped);
- the `gates` job of its Node version failed too, on aggregate staleness alone (accepting both BLOOM's historical per-PR
  fragment diagnostic and its current nightly-refresh PR-mode diagnostic), AND reported at least one failed stale gate owned
  by that shard (`pool` -> `index`/`counts`/`map`, `selftest` -> `selftest`, `unit-1..4` -> `unit tests`);
- tier-expected skipped jobs are accepted narrowly: `light` (legacy) or `matrix.check` (ci-30), plus unparameterized `unit`
  and `system` only on heavy sharded PR runs (Node 22 shards, no `perf` shard, no parameterized `unit (22)`/`system (22)`).
- the `CI result` job failed only in its evaluate step, and that step's log is exactly BLOOM's evaluator output for a
  stale gates/shards failure: it opens with the runner's echo of the same command, its stdout and stderr lines are each
  complete and in order (the two streams may interleave), and it ends with one exit-code-1 completion. A log that gh
  attributes to another step, or to `UNKNOWN STEP`, is `not`.
- each failed shard's own log shows exactly the stale gates it owns that its gates job reports, with the same details and
  one exit-code-1 completion, and every stale gate of a gates job comes from a failed shard.
- every failed log belongs to a failed job, and selftest's real-tree line names only exit code 1 of stale gates of the same
  Node version. check-all's `failed:` line goes to stderr, so it may arrive before the gate output, but only inside the
  command's own output. Each failed gates and shard log must open with the runner's header for that exact command.
- every job and step of a sharded run completed, and no step contradicts its job: a successful job has only successful or
  skipped steps, a cleanup step is successful or skipped, and every shard and gates job that ran has its own gate step.

A sharded pull request run is `stale-only` only when the PR's own diff leaves the five aggregates untouched, also when its
diagnostics are in main mode. The event comes from `BARK_SECRET_SCAN_EVENT` in each failed shard's runner header.

A run without shard jobs whose CI result names shards, or whose jobs, steps or log show BLOOM's gate-shards runner (colour codes included), is `not`. The nightly PR-mode diagnostic is read only on a
sharded run.

Runs without shards read as before. Merge and deploy this before BLOOM's ci-30 pull request. Undo: revert the commit.
Test: `python3 -I tests/test_regstale_gate_shards.py`.
