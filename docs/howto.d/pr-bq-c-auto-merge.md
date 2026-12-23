# PR-BQ-C: opt-in safe auto-merge and merge-loop throughput (23 Dec 2026)

`auto_merge.enabled` is **false** by default. While it is omitted or not exactly `true`, the runner merges nothing and
existing label, review and CI behaviour is unchanged. Code: `bqlib/auto_merge.py`. Inspect with
`bqueue auto-merge-check --repo BLOOM` (or `--dry-run`); that command never merges.

## Eligibility (fail closed)

A PR is eligible only when every one of these holds. Any missing field, unknown answer or API error is `DENY(<reason>)`.

- Open, not draft, `mergeable == true`, labelled `ready-to-merge`.
- `main` (the repo trunk) is green: no `MAIN-RED`, and the latest finished trunk push runs succeeded.
- Every check on the PR head is completed and success (no pending, failed, cancelled or timed-out check). On a CI-policy
  repo the full-ci run at that head must also read `pass`.
- `stale_base_gate` is clean, and GitHub does not report the PR behind or conflicted.
- No blocking label: `needs-owner-decision`, `do-not-merge`, `experiment`, `exp-deepseek-1214`, `hold`, `protected`,
  `money-path`.
- Branch does not match `exp/deepseek-1214/*`; title does not start with `[EXP DeepSeek-1214]`.
- Changed files (and rename old paths) touch no money-path, fee, referral, custody, signing, authority, legal/compliance,
  workflow/CI or protected-region path. The deny list covers `programs/`, `.github/`, the P4 money paths, and the
  `docs/audit/protected-changes` register plus `docs/audit/protected-changes.d/`. When the file list or the register
  cannot be read, the PR is left for a manual merge.

The merge call is `gh pr merge <n> -R <slug> --merge --match-head-commit <verified head>`. Squash, rebase, admin merge
and force-push are never used. The head is read again immediately before the merge; a moved head is `DENY(HEAD_RACE)`.

Caps: `max_per_poll` (default 1), `max_per_day` (default 8), `cooldown_sec` (default 300). Every allow and deny is logged
in `logs/runner.log` and kept in `state/auto-merge.json`. STATUS.md shows whether auto-merge is on and the last decisions.

Only the runner process merges. Queue agents still cannot run `gh pr merge`.

## Merge-main review binding

When a reviewed PR head moves only by a clean `merge main` (queue-40 `rebind_checks`: merges of main only, git's own
merge tree, PR diff unchanged), the runner's `am_rebind_tick` carries `reviewed-sha`, `ready-sha` and
`fable-reviewed-sha` forward. Any ordinary commit, hand-resolved conflict or changed PR diff still needs a fresh review.

## Merge-loop retry

`t3-mm-batch.sh` and `t3-merge-loop.sh` are not in this repository; they live on the T3 host. The in-repo helper is
`hooks/t3-merge-loop.sh`. `bqueue rebind --all --skip-tried` no longer records a transient GitHub/git failure as tried,
so a one-shot marker cannot stall the row forever. Transient auto-rebind failures retry with backoff and raise an alert
after three tries (`state/auto-rebind.json`).

## Rollout

1. Deploy with `auto_merge.enabled` false. Nothing merges.
2. Run `bqueue auto-merge-check --repo BLOOM --dry-run` and read every `DENY` / `ELIGIBLE` line.
3. Set `auto_merge.enabled` to true only after that inspect pass looks right. Settings are re-read each loop.

Rollback: set `auto_merge.enabled` false. The next pass merges nothing.
