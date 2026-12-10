# rev-fable-bq-07-runner-m10-m11-ci: review the M10, M11 and M12 runner changes on bark-queue PR #1

Repo: bark-queue · kind: research (report only) · model: Fable 5.2 (the second reviewer from a different Claude model; owner M12 and 8 Dec C), fresh session
Report: the path the runner gives you.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 8 Dec and all 9 Dec sections first, especially P4, P12, the 8 Dec 23:10 "only a dated owner decision" rule, Q1–Q5 of 9 Dec late and **M10–M12 of 9 Dec night**). Hard rules: report only, no push, no PR edits, no merges, no keys or secrets, never read `~/.config/bark/*.env` or token files.

## Why

On 9 Dec at about 17:40 T3 committed three changes on `runner/2026-12-08-batch2` (pick Q1 of 8 Dec: urgent fixes first, review right after), to be live before the Fable reset on 10 Dec at 07:00:
- `2324a76` and `fad44f6`, owner **M10**: `reviewers_for` adds a Fable reviewer to any item without one whose areas or real PR files match `P4_RE` (now also `packages/quote/`, `packages/pnl/`, `money-` review tests). While Fable is out it sets the P4 hold instead of running an Opus stand-in. Owner **M11**: `hooks/pace.py` reads `Current week (Fable)` and writes `settings.fable_pace.mode`; in `priority` mode `run_agent` sends non-money Fable work (not `fable_only`, not `money_item`) to Opus high with `fallback="fable-pace"`, which must not set the P4 hold. HOWTO.md documents both.
- `da7c658`, owner **M12**: `.github/workflows/ci.yml` runs `tests/test_bqueue.py` on the self-hosted runner `netcup-queue` (label `bark-queue`, user `bark-ci`). bark-queue `main` now has a ruleset (no force-push, no deletion, PR only).

Also in scope: the 9 Dec 20:00 pacer fix in `hooks/pace.py` (the burn rate is treated as known only to +-1 point per window, so lanes move only when the burn is out of band even after that rounding error; it stopped a 9 -> 6 -> 5 -> 8 -> 5 swing). Can it still oscillate, or now react too slowly near the reset?

## Scope

`git fetch -q origin`, then `git log --oneline 7032ef7..origin/runner/2026-12-08-batch2` and the diffs. Run `python3 -I tests/test_bqueue.py` in a scratch copy (`git archive` into your temp folder) with a scratch `BQ_HOME`. Never read the live `state/` or `logs/`.

## What to check

1. M10: can a money PR still reach `ready-to-merge` with no real Fable review (any routing: Opus, Haiku, OpenCode, adopted, fold, research)? Can a non-money PR be held by mistake? Does `pr_changed_files` add calls in a hot loop or fail open?
2. M11: is the Fable line right across the weekly reset and the reserve rule (`pace.fable_mode`)? Can priority mode starve a `fable_only` or money item, or demote one? Is `settings.json` written atomically and only on change?
3. M12: is the workflow safe on a self-hosted runner for a private repo (pinned action, `persist-credentials: false`, read-only permissions, untrusted PR code as `bark-ci`)? Does it test the same thing the runner runs?
4. Anything that labels a PR `ready-to-merge`, takes it out of draft, merges, approves, closes or force-pushes without a clean review or a dated owner decision.
5. Is PR #1 now safe to mark ready, together with rev-bq-06's verdict? Answer yes or no with the reason.

End with one line: `REREVIEW bark-queue#1 must-fix-open=<n> new-findings=<n> safe-to-mark-ready=<yes|no>`.
