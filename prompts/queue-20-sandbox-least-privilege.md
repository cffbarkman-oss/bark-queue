# queue-20-sandbox-least-privilege: sandbox least privilege for setup and later-gate units

Repo: bark-queue · kind: code · model: Opus 5.5 (second reviewer: Fable via settings.second_review queue-*)
Commit subject: `queue(queue-20-sandbox-least-privilege): <summary>`. Draft PR only; Charlie merges. Runner changes go through a draft PR and a fresh review (pick Q1, 8 Dec).

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (8 Dec and all 9 Dec sections; P4, P12 and the 8 Dec 23:10 "only a dated owner decision" rule). Never read `~/.config/bark/*.env` or token files. Do not change fee code, merge, approve or force-push.

## Source

rev-bq-04 report: `/home/bark/code/bark-queue/reports/2026-12-09/rev-bq-04-runner-pr1-rereview.md` (findings named below; line numbers there are for `81c00d8`). T3's urgent fixes `b9c2dc4` already closed bq1-002 (c), bq4-002, bq4-004, bq4-007 and the untracked-file part of bq4-003; read them first and do not redo them.

## Task

bq4-005 (b)/(c): `bqs-` (setup) and `bqv-` (later gates) units get no GitHub or Claude token files (only `bqa-` agent units that must push need the GitHub token), and each unit binds only its own item's worktree read-write. Keep the B1 rollback setting working. Explain in HOWTO.md which unit gets which credential and why.

## Done when

- Each finding above is fixed or explicitly answered, with a probe test in `tests/test_bqueue.py`; `python3 -I tests/test_bqueue.py` prints "all probes pass".
- HOWTO.md says what changed for T3.
- The PR text lists what stays unverified.
