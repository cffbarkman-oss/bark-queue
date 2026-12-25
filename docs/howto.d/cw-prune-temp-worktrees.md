# Leftover temp folders and review checkouts (25 Dec 2026)

The hourly worktree prune (`bqueue worktrees`, HOWTO.md "Worktrees") also covers two kinds of folder that no queue row points to.

- `/srv/bark-work/tmp/verify-<id>`: temp files of an item's runner check. Removed once the item has ended (10 minutes after its last status change). The check results are stored elsewhere. A folder of an item without state in this queue home is kept.
- `/srv/bark-work/wt/t3rev-<pr>-<head8>` and its temp folder: the checkout of a T3 review. Removed when the report exists and is older than `worktree_keep_days` (7, unchanged), no review of it is running, no process works in it, `git status` is clean and its commit is on a remote branch or PR ref. Any doubt keeps it.
- `bqueue worktrees` lists both without removing anything (`remove`, `remove-temp`; `--all` also shows what is kept and why). `bqueue worktrees --apply` removes everything that is due. The hourly pass stops after 60 seconds and goes on the next hour.
- `worktree_keep` globs also match `t3rev-...` names and the item ids of check folders.
- A worktree is now removed through the clone it was made from. Three rows had moved from bark-recon to BLOOM, so the removal asked the wrong clone and failed every hour. A removal that keeps failing is logged once.
