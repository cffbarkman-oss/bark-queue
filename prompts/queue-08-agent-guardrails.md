# queue-08-agent-guardrails: least privilege for queue agents

Repo: bark-queue · base: `main` · model: Opus 5.5 high · risk: HIGH (secret exposure, runner authority)
Commit subject: `queue(queue-08-agent-guardrails): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

`/home/bark/code/bark-queue/reports/2026-12-08/research-12-queue-throughput-review.md` F11 and owner Q2 (queue-08 first): Claude agents get `--add-dir` on the live queue home and the context pack even for code items, so an implement session could edit the live runner; `gh api`, `env`, `printenv` and secret-path reads are not denied; OpenCode relies on a PATH shim (`guard/`). Nothing scans `logs/` and `reports/` for leaked secrets.

## Required behaviour

1. Code items: `--add-dir` only the context pack read-only and the item's report dir if needed; never the live queue home. Research items: only the reports dir. If Claude CLI cannot make an added dir read-only, deny `Edit`/`Write` on those paths with `--disallowedTools` patterns and test it.
2. Deny for every role: `gh api`, `gh auth`, `env`, `printenv`, `cat`/`Read` of `~/.config/bark/`, `~/.ssh/`, `~/.config/gh/`, `*.env`; keep the existing denies.
3. OpenCode: replace the PATH shim with OpenCode's permission configuration (`opencode-permissions.json`, loaded the documented way; check `~/.opencode/bin/opencode --help` and its docs offline) with the same denies; keep the shim as a second layer.
4. After each item: scan that item's `logs/<id>/`, review files and report with the secret patterns from bark-recon `scripts/secret-scan.mjs` (copy the regexes, do not import); on a hit, redact the file in place, log "secret redacted in <file>" without the value, set the item `done-blocked` with note "possible secret in transcript", and never post that review to GitHub.
5. Dry-run tests for 1, 2 and 4 (fake transcript containing a fake key shape).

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
