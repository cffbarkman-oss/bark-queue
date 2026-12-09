# queue-18-ci-state-hygiene: CI state hygiene: repos without CI, local setup failures, log re-fetches, stray later-gate runs

Repo: bark-queue · kind: code · model: Opus 5.5 (second reviewer: Fable via settings.second_review queue-*)
Commit subject: `queue(queue-18-ci-state-hygiene): <summary>`. Draft PR only; Charlie merges. Runner changes go through a draft PR and a fresh review (pick Q1, 8 Dec).

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (8 Dec and all 9 Dec sections; P4, P12 and the 8 Dec 23:10 "only a dated owner decision" rule). Never read `~/.config/bark/*.env` or token files. Do not change fee code, merge, approve or force-push.

## Source

rev-bq-04 report: `/home/bark/code/bark-queue/reports/2026-12-09/rev-bq-04-runner-pr1-rereview.md` (findings named below; line numbers there are for `81c00d8`). T3's urgent fixes `b9c2dc4` already closed bq1-002 (c), bq4-002, bq4-004, bq4-007 and the untracked-file part of bq4-003; read them first and do not redo them.

## Task

bq4-001: a per-repo setting in repos.json (`"ci": "none"`) so a repo without workflows (bark-queue) is judged by its clean review alone instead of staying `in-progress` forever. bq4-006: a local environment failure (npm registry down, setup rc) is inconclusive and retried, never cached as a failure; add `bqueue recheck <id>`. bq4-008: cache parsed gate names per job so a pending later-gate run does not re-download logs every resync. bq4-009: later gates always run in a `bqv-` unit (or with a recorded pid group that a restart kills) so a restart cannot leave a stray or double run. File-only: bq4-010 (un-draft also when the label was something else) and bq4-011 (remove `/srv/bark-work/tmp/<id>` after later gates).

## Done when

- Each finding above is fixed or explicitly answered, with a probe test in `tests/test_bqueue.py`; `python3 -I tests/test_bqueue.py` prints "all probes pass".
- HOWTO.md says what changed for T3.
- The PR text lists what stays unverified.
