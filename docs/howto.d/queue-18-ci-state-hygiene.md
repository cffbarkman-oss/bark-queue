# queue-18-ci-state-hygiene: CI state for T3

Source: rev-bq-04 (`reports/2026-12-09/rev-bq-04-runner-pr1-rereview.md`), findings bq4-001, bq4-006, bq4-008, bq4-009,
bq4-010 and bq4-011. Probes: `python3 -I tests/test_ci_state.py`. This note is newer than the HOWTO.md lines it names.

## What changed

| Finding | Before | Now | Probe group |
|---|---|---|---|
| bq4-001 | `gh pr checks` with no check at all left the PR `in-progress` for good. | A repos.json entry may set `"ci": "none"`. For such a repo a PR head with no check is judged by its clean review alone. That answer is never cached, so a check that shows up later is read. | A |
| bq4-006 | A later-gates run that failed in setup or timed out was kept as red for the head. HOWTO.md said "delete both state files". | Such a run is a host fault. Its text stays in `later-gates-<head12>` and its count goes in `later-gates-<head12>.env`. The PR waits `in-progress` and the run is tried again after a backoff. After the last try the PR is `needs-attention`. That answer is not kept in `ci-<head12>`, so a fixed host turns it green. | C |
| bq4-006 | No command cleared an item's CI answers. | `bqueue recheck <id>` removes them (see below). | D |
| bq4-008 | While the later gates of a head ran, each label sync downloaded every failed job log again. | A failed job's log is read once. The gate names and red lines are kept in `state/<id>/ci-job-<run>-<job>`. | B |
| bq4-009 | A run outside the sandbox was a bare process group. A restart left it running, and a second run could start next to it. Two threads could both decide to start a run. | A lock lets one thread at a time decide. The group carries `BQ_LATER_RUN=<id>:<mark>`, and `state/<id>/later-gates.run` names its folder. At start, `kill_leftover_agents` stops that group and removes the folder. A sandboxed run's unit `bqv-later-<id>` is stopped there, as before. | E |
| bq4-010 | A PR went back to draft only if it carried `ready-to-merge`. | It goes back to draft under any other label too. In trunk mode or an unknown CI mode it does not, since leaving draft there starts a full run. | F |
| bq4-011 | A killed runner left `/tmp/bq-later-<id>-*` or `/srv/bark-work/tmp/later-<id>` behind. | The restart removes the folder named in `later-gates.run`. Since queue-17 every finished run removes its own folder. | E |

## Commands and settings

- `bqueue recheck <id>`: run it after you fix a host fault, or after re-running a CI job by hand. It removes
  `state/<id>/ci-<head12>*`, `later-gates-<head12>*` and `ci-job-*`, plus an `attention-reason` of the form `ci-<head>`.
  It writes `ci-recheck`, so the runner also tries a head again that it gave up on (wrong node, changed checkout).
  It changes nothing else: `ci-full-*`, `ci-rerun-*`, `reviewed-sha`, `ready-sha` and the note all stay. The label follows at the next
  resync, or at once with `bqueue labels`. It exits 2 for an id that is a path, and 1 for an item with no state folder.
- `later_gates_env_tries` (default 3, from 1 to 10): host-fault runs of one head and stop before `needs-attention`.
- `later_gates_env_backoff_s` (default 900): the wait after the first host-fault run. It doubles after each run, up to 6 hours.
  A value that is not a whole number in range uses the default.
- A host fault is a run that timed out (rc 124), or one that exited non-zero with no `failed: <gates>` line from check-all.
  A `failed:` line is a gate's answer about the head and is kept for good, as before.
- No worktree and no agent clone for an item is a host fault too. The PR is `needs-attention` until the clone is back, and
  nothing is cached.

## repos.json

No repo sets `"ci": "none"` today. bark-queue has run `runner-tests` on GitHub-hosted runners since PR #39
(`docs/howto.d/bq-hosted-ci.md`), so its CI is read. Set `"ci": "none"` only for a repo with no workflow at all, and remove it
when the repo gets one. The exact string `none` counts. Any other value is ignored.
On a CI-policy repo (`settings.ci_policy_repos`, BLOOM by default) the setting is ignored too.

## Unverified

- The `gh pr checks --json` text for "no checks" is taken from gh 2.106.0 (rev-bq-04: exit 1, `no checks reported`). An empty
  JSON list with exit 0 counts too. Another gh version may word it differently; then the PR just waits, as before.
- The restart cleanup was probed with scratch process groups and folders, not with a real runner restart on the host.
- Log sizes of real failed jobs were not measured. A parse over 256 KiB is not kept; it is read again each time.
- A run started before this change has no `later-gates.run` record, so a restart does not clean up after it. After the
  deploy, T3 can run `ls -d /srv/bark-work/tmp/later-* /tmp/bq-later-* 2>/dev/null` once to check.
