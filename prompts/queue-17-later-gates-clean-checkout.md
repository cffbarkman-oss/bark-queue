# queue-17-later-gates-clean-checkout: later gates in a fresh detached checkout on Node 22 and 24

Repo: bark-queue · kind: code · model: Opus 5.5 (second reviewer: Fable via settings.second_review queue-*)
Commit subject: `queue(queue-17-later-gates-clean-checkout): <summary>`. Draft PR only; Charlie merges. Runner changes go through a draft PR and a fresh review (pick Q1, 8 Dec).

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (8 Dec and all 9 Dec sections; P4, P12 and the 8 Dec 23:10 "only a dated owner decision" rule). Never read `~/.config/bark/*.env` or token files. Do not change fee code, merge, approve or force-push.

## Source

rev-bq-04 report: `/home/bark/code/bark-queue/reports/2026-12-09/rev-bq-04-runner-pr1-rereview.md` (findings named below; line numbers there are for `81c00d8`). T3's urgent fixes `b9c2dc4` already closed bq1-002 (c), bq4-002, bq4-004, bq4-007 and the untracked-file part of bq4-003; read them first and do not redo them.

## Task

Update 9 Dec 17:15: T3 already did bq4-003 (b) Node 24 and (c) the PR base and event file (`later_gates_cmd`, `NODE24`). What remains is (d) the fresh detached checkout, plus the rev-bq-05 file-level findings bq5-002 to bq5-012 that are not in queue-18 (`reports/2026-12-09/rev-bq-05-runner-pr1-rereview.md`). bq5-003 needs care: BLOOM tests leave untracked `__pycache__/` folders, so treating every untracked file as dirty would block every BLOOM PR.


bq4-003 (rest): `verify_later_gates` must never run in the item worktree. Run it in a fresh detached checkout of the PR head (`git worktree add --detach` under the item's temp folder, removed afterwards), with the PR base passed in, once per Node version that CI uses (Node 22 is `/usr/bin/node`; Node 24 exists read-only under `/srv/actions-runners/*/_work/_tool/node/24.*`; pick it by glob, fail inconclusive if missing). Record a pass only when every version passes.

## Done when

- Each finding above is fixed or explicitly answered, with a probe test in `tests/test_bqueue.py`; `python3 -I tests/test_bqueue.py` prints "all probes pass".
- HOWTO.md says what changed for T3.
- The PR text lists what stays unverified.
