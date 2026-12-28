# T3 merge scripts: in the repo, and quiet while nothing changes (25 Dec 2026)

`tools/t3/` holds the scripts the merge loop runs from `~/bin`: `t3-merge-loop.sh`, `t3-merge-pattern.py` and `t3-prep.sh`. Edit them here, then deploy. `hooks/t3-merge-loop.sh` is another tool (rebind retry and the auto-merge check, `pr-bq-c-auto-merge.md`) and does not merge.

What changed on 25 Dec:

- **Pattern.** Before a merge the full pattern runs, with everything about the PR read fresh. When a condition has already failed, the node checks are skipped, and the git checks too unless GitHub reports the merge state as something other than `CLEAN` or `UNSTABLE`.
- **Backoff.** With `--merge`, a refusal is repeated for up to 15 minutes while everything it was read from is the same: head, draft state, labels, merge state, title, all CI runs of the head, MAIN-RED, the queue status, the review binding and the review files. Any change means a full check at once. Reasons that depend on something else (a missing required check, check-protected, a merge-tree conflict that GitHub does not report) never back off on their own. `--fresh` turns it off, and so does a run without `--merge`.
- **Main check.** A pass of check-protected on `origin/main` itself is remembered for that main commit, node version and installed packages. A failure is not. The trial merge is always checked.
- **Prep.** A PR whose newest completed CI run on its head failed (job `CI result`) is not made ready or labelled. "Already prepped" works again, so the labels are not edited on every pass. A review that is already bound to the head is not bound again.
- Memory: `~/.cache/bark/t3-merge/*.json`. Deleting it is safe.

Deploy (T3). `install -b` keeps the old file and does not write into the script a running loop still reads:

```
cd <checkout of main>
S=.bak-$(date +%Y%m%d-%H%M%S)
install -m 755 -b -S "$S" tools/t3/t3-merge-pattern.py ~/bin/t3-merge-pattern.py
install -m 775 -b -S "$S" tools/t3/t3-prep.sh ~/bin/t3-prep.sh
install -m 775 -b -S "$S" tools/t3/t3-merge-loop.sh ~/bin/t3-merge-loop.sh
```

The pattern and the prep are used from the next pass. The loop script is used when the running loop ends (at most 8 hours) and cron starts a new one. Undo: `mv ~/bin/<file>$S ~/bin/<file>`.
