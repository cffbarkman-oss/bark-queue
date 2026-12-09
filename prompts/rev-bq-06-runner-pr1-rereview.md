# rev-bq-06-runner-pr1-rereview: re-review bark-queue PR #1 after the rev-bq-05 fixes

Repo: bark-queue · kind: research (report only) · model: Opus 5.5 (fresh session)
Report: the path the runner gives you.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 8 Dec and all 9 Dec sections first; P4, P12, the 8 Dec 23:10 "only a dated owner decision" rule and 9 Dec late Q1–Q5). Hard rules: report only, no push, no PR edits, no merges, no keys or secrets, never read `~/.config/bark/*.env` or token files.

## Why

rev-bq-05 (`/home/bark/code/bark-queue/reports/2026-12-09/rev-bq-05-runner-pr1-rereview.md`) left one must-fix open: bq4-003, the local later-gate run. On 9 Dec at 17:15 T3 committed `1cab78a` on `runner/2026-12-08-batch2` (pick Q1: urgent fixes first, review right after):
- `later_gates_cmd` / `later_gates_failures`: the later gates get the PR base as `BARK_COMMIT_SCOPE_BASE` and a pull_request event file (`GITHUB_EVENT_PATH`). They run on Node 22 and then on Node 24 (`/usr/local/lib/bark-node24/bin/node`, a copy of CI's tool), and each failure names its leg. An unknown PR base is inconclusive; a missing Node 24 is a conclusive "not verified".
- bq5-001: the P4 hold also checks the PR's real changed files (`pr_changed_files`, `gh pr diff --name-only`).
- HOWTO.md "Green-label safety" (bq5-011).
- Not done, and queued as queue-17 / queue-18: (d) a fresh detached checkout (the run still uses the item worktree, with tracked and untracked files required clean and only ignored build outputs present), and bq5-002 to bq5-010 and bq5-012.

Also in the tree since rev-bq-05: `hooks/pace.py` (the interim allowance pacer, owner Q5 A, running as `bark-pace.timer`) and new queue rows. Review `pace.py` too: can it oscillate, write a broken `settings.json`, or raise lanes past what the CPU load gate allows?

## Scope

`git fetch -q origin`, then `git log --oneline b9c2dc4..origin/runner/2026-12-08-batch2` and the diffs. Run `python3 -I tests/test_bqueue.py` in a scratch copy (`git archive` into your temp folder) with a scratch `BQ_HOME`. Never read the live `state/` or `logs/`.

## What to check

1. Is bq4-003 now closed well enough for the period it matters (until bark-recon #52 records the execution digest)? Does the shell command quote safely (base SHA, gate name), and does it run the same gates CI would on both Node versions? Can it record a pass for a head it did not check?
2. bq5-001: does `pr_changed_files` fail safe when `gh` fails, and is it called only where it should be?
3. `hooks/pace.py`: correctness, atomic write, bounds, behaviour across the weekly reset, and the K10 reboot.
4. Anything that labels a PR `ready-to-merge`, takes it out of draft, merges, approves, closes or force-pushes without a clean review or a dated owner decision.
5. Is PR #1 now safe to mark ready? Answer yes or no with the reason, and list anything that must still land first.

End with one line: `REREVIEW bark-queue#1 must-fix-open=<n> new-findings=<n> safe-to-mark-ready=<yes|no>`.
