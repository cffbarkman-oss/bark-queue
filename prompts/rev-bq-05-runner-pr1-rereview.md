# rev-bq-05-runner-pr1-rereview: re-review bark-queue PR #1 after the rev-bq-04 urgent fixes

Repo: bark-queue · kind: research (report only) · model: Opus 5.5 (fresh session)
Report: the path the runner gives you.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 8 Dec and all 9 Dec sections first; P4, P12 and the 8 Dec 23:10 "only a dated owner decision" rule matter most). Hard rules: report only, no push, no PR edits, no merges, no keys or secrets, never read `~/.config/bark/*.env` or token files.

## Why

rev-bq-04 (`/home/bark/code/bark-queue/reports/2026-12-09/rev-bq-04-runner-pr1-rereview.md`) listed a minimum set before PR #1 can be marked ready. T3 committed urgent fixes on 9 Dec 16:33 as `b9c2dc4` on `runner/2026-12-08-batch2` (pick Q1: urgent fixes first, review right after):
- bq1-002 (c): each review round records `reviewed-sha` (prefix `dirty:` when the tree had tracked changes); `sync_merge_label` refuses `ready-to-merge` before reading CI when the PR head differs; before the label is bound, `pushed-sha` is the fallback.
- bq4-002 (P12): a known red gate is masked only when every `protected-regions` error line is in `settings.known_trunk_red_lines`; no readable line fails closed.
- bq4-004: P4 regex extended (txbuilder/signer, Jupiter swap, Solana ws/rpc, chain evidence, recovery, devnet, simulation).
- bq4-007: `owner-approved` counts only when it starts with `owner YYYY-MM-DD`.
- bq4-003 partial: no local later-gate pass when the item worktree has untracked (not ignored) files. The fresh detached checkout on Node 22 and 24 is NOT done (queued as queue-17).

## Scope

`git fetch -q origin`, then `git show b9c2dc4` and the code it touches in `bqueue.py`, `tests/test_bqueue.py` and `settings.json`. Run `python3 -I tests/test_bqueue.py` in a scratch copy (`git archive` into your temp folder), with a scratch `BQ_HOME`. Never read the live `state/` or `logs/`.

## What to check

1. Each of the five fixes: does it close the finding? Give the line and a probe where cheap. Can the `reviewed-sha` check wrongly block a PR the runner itself pushed after a clean review, or wrongly pass one it should block (resume paths, fix round interrupted, adopted PRs, T3's `cleared`)?
2. P12: is the log parse robust to check-all's output (the failing gate's last 25 lines, several errors, both matrix jobs)? Can a new protected line still be masked?
3. Is the P4 regex now complete for every Fable-routed code row in `queue.tsv` and `queue-held.tsv`, and does it still leave gate, runner and docs items out (P4: those count clean on Opus + Opus)?
4. Anything in `b9c2dc4` that labels a PR `ready-to-merge`, takes it out of draft, merges, approves, closes or force-pushes without a clean review or a dated owner decision.
5. With bq4-003 only partly fixed and bq4-001/005/006/008/009 open: is PR #1 now safe to mark ready, given that the later-gate path is only used until bark-recon #52 records the execution digest? Answer yes or no with the reason, and list what must still land first.

End with one line: `REREVIEW bark-queue#1 must-fix-open=<n> new-findings=<n> safe-to-mark-ready=<yes|no>`.
