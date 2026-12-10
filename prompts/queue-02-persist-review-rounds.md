# queue-02-persist-review-rounds: keep the two-fix-round rule across restarts, and fail closed on GitHub errors

Repo: bark-queue · base: `main` · model: standard (Qwen4 Max) · review: Gemini Argon
Commit subject: `queue(queue-02-persist-review-rounds): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

`/home/bark/code/bark-queue/reports/2026-12-08/research-12-queue-throughput-review.md` F1, F5, F6 (owner Q2: queue-02 and queue-06 first; queue-06 is merged into this item):
- A restart re-runs the review from round 0, so an item can get more than two fix rounds and already-paid reviews are redone.
- `pr_merged` is not cached; an unknown PR list must stop new starts (fail closed), not count as "no overlap".

## Required behaviour

1. Persist `round`, each reviewer's verdict and the fix-round count in `state/<id>/`; on resume continue at the recorded round; never overwrite an existing `reviews/<id>.roundN*.md`; total fix rounds per item ≤ `max_fix_rounds` across restarts.
2. TTL-cache `pr_merged` (120 s), bound `gh` calls per poll, and when the open-PR list for a repo is unknown start nothing in that repo (reason logged once per minute).
3. Dry-run tests: restart between review and fix keeps the round; unknown PR list blocks starts.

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
