# queue-09-retry-cleanup-docs

Repo: bark-queue · base: `main` · model: simple (MiniMax M4) · review: Gemini Argon
Commit subject: `queue(queue-09-retry-cleanup-docs): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

Owner Q3 (8 Dec): add `bqueue retry <id>` for transient failures; no automatic retries. `/home/bark/code/bark-queue/reports/2026-12-08/research-12-queue-throughput-review.md` F10, F12, F13, F15, F16, F17.

## Required behaviour

1. `bqueue retry <id>`: only for `failed` or `no-changes`; archives `state/<id>/status` and `note` to `state/<id>/history/` with a timestamp, logs who/when, and leaves branch/PR state so the item resumes. Refuses for any other status.
2. Remove worktrees of items that are `done` and whose PR is merged or closed (`--keep` setting to opt out); never remove a worktree with uncommitted changes.
3. Rotate `logs/runner.log` at 20 MB (keep 5).
4. HOWTO.md: current model routing (owner 8 Dec 10:30 and 19:10), `bqueue pause` scope, the drain-then-restart rule, delete dead settings `max_parallel` and `opencode_usage_pause_pct` from code and docs.
5. Dry-run tests for 1 and 2.

## Repository rules (bark-queue)

- Repo `cffbarkman-oss/bark-queue` (private), trunk `main`. The live runner runs from `/home/bark/code/bark-queue` (the `main` checkout): **never edit files there**; work only in your worktree. Charlie merges; T3 pulls `main` into the live checkout and restarts the runner by draining first.
- Never read or print `~/.config/bark/*.env`, tokens or keys; never add them to the repo. Runtime dirs (`logs/`, `state/`, `costs/`, `reviews/`, `reports/`) stay untracked.
- Test with a dry run in a scratch home, never the live one: `BQ_HOME=<tmpdir> BQ_DRY=1 BQ_QUEUE_MD=<tmpdir>/Q.md python3 bqueue.py ...` (copy `models.json`, `templates/`, a minimal `settings.json`, `repos.json` and a prompt into the tmpdir). Add your checks to `tests/` as plain `python3 -I tests/<name>.py` scripts that exit non-zero on failure (create `tests/` if missing).
- Keep every existing owner rule in the code (comments citing owner dates). Commit subject: `queue(<id>): <summary>`.

## DONE when

```
python3 -m py_compile bqueue.py
for t in tests/*.py; do python3 -I "$t" || exit 1; done
```
pass, your new dry-run test proves the behaviour, `git status --porcelain` is empty, and HOWTO.md describes any changed behaviour.
