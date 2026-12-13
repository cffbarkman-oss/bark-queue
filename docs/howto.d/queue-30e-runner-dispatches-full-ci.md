# The runner dispatches the full run on an old-ci.yml PR (queue-30e)

Source: T3, 12 Dec 2026 17:40 CET. Code: `ci_dispatch_full_once`, `gh_dispatch_ok`, `ci_head_yml` and `ci_yml_has_dispatch` in
`bqlib/github.py`; the request step in `ci_policy_gate` (`bqlib/models.py`). Details: `docs/ci-policy.md`, section "queue-30e".
Probes: `tests/test_ci_policy.py`, "30e".

What changed for T3:

- A plan-A full-ci PR whose own ci.yml predates #144 (no `labeled` trigger) no longer waits for a hand dispatch. On a label
  sync at least 3 minutes after the label (`settings.ci_dispatch_delay_s`, default 120 s, plus the 60 s slack of `ci-full-at`),
  the runner dispatches `ci.yml` once on the PR branch, unless a CI run on the head newer than the label time already exists.
  It does nothing while MAIN-RED exists.
- Per head: `state/<id>/ci-full-dispatched` (the head, written before the call) and `state/<id>/ci-full-dispatch-result`
  (`ok <UTC time>` or `failed: <reason>`). The runner never sends a second dispatch for the same head. After a failure, do it by
  hand: `gh workflow run ci.yml -R <slug> --ref <branch>`.
- The note says what to do when the runner cannot dispatch. If the branch's ci.yml has no `workflow_dispatch`, a dispatch is
  impossible, and the note says "merge main into the branch" (a normal merge commit; the new head needs a new review round).
- Every other dispatch and every cancel is still refused by `sh()`. Agents still cannot dispatch at all.
- Rollback: set `ci_dispatch_delay_s` very high (for example 10^9). The runner then never reaches the dispatch time, and the
  note keeps saying it will dispatch after that time. The queue-30d T3 step still works by hand: `ci_run_since` sees the hand
  dispatch, and the note moves on.
