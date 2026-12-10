# queue-03-routing-status-costs

Repo: bark-queue · base: `main` · model: simple (MiniMax M4) · review: Gemini Argon
Commit subject: `queue(queue-03-routing-status-costs): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

`/home/bark/code/bark-queue/reports/2026-12-08/research-12-queue-throughput-review.md` F2, F4, F7, F8. Owner 8 Dec 19:10: OpenCode items touching money, wallet, on-chain or auth get Argon **plus** an extra Opus 5.5 high review (already implemented in `reviewers_for`; keep it).

## Required behaviour

1. `MONEY_RE` matches **declared areas** only (not the title), plus an optional `review_model` override column read from the TSV if present; document it in HOWTO.md. Keep `protected-changes` and every current keyword.
2. A reviewer from a paused pool must not stall an item whose implementer is in the other pool: wait for that pool (as today) but show the reason in status.
3. `bqueue status` shows the waiting reason and current phase/reviewer for every non-terminal status.
4. `costs/all.tsv`: record the effective model and effort (the Fable→Opus fallback included), skip rows for limit errors, and `bqueue costs` prints per-item and per-pool totals.
5. Dry-run tests for 1, 3, 4.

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
