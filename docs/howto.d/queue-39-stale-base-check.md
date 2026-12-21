# queue-39: a trial merge with current main before ready-to-merge (rev-fable-mig-14 H1)

Sources: rev-fable-mig-14 H1 (`reports/2026-12-10/rev-fable-mig-14-1473daf8.md`, lines 27-45), merge-pattern rule 4
(`reports/2026-12-12/merge-pattern.md`), and DECISIONS O1, t239, t240 and t248. Code: `bqlib/models.py` (`stale_base_gate` and the
`sb_*` helpers, called from `sync_merge_label`) and `bqlib/scheduler.py` (`host_starts_held`). Probes: `tests/test_stale_base.py`.

## Why

Two BLOOM PRs were each green alone, yet together they broke main's secret-scan gate. CI runs on `pull_request` only. So the
PR merged second still showed its old green run. Merge-pattern rule 4 ("up to date with main, or a clean trial merge") was a
manual check. MAIN-RED (t248) sees such a break only after the merge.

## What the runner does now (once T3 turns it on)

When a BLOOM PR's label would turn `ready-to-merge`, the runner first asks one question: is main in the PR head?

1. It fetches `origin/main` into its own ref `refs/bark-stale-base/main` in the BLOOM agent clone. It never writes
   `refs/remotes/origin/main` or `FETCH_HEAD`, and it never uses an item's worktree. One fetch serves 60 seconds.
2. **Up to date** (main is an ancestor of the head): nothing else runs. The label goes green as before.
3. **Main moved:** `git merge-tree --write-tree <main> <head>` runs in the BLOOM agent clone.
   - A conflict gives `needs-attention` with the note "conflicts with main <sha8>: merge main into the branch" and the files.
   - A clean merge is checked out in a fresh detached worktree, in the later gates' temp folder (`bqv-later-<id>` unit in
     the sandbox). There `settings.stale_base_setup` runs, then each command of `settings.stale_base_checks`, with
     `BARK_BASE_REF` and `BARK_COMMIT_SCOPE_BASE` pinned to that main. The worktree is always removed afterwards.
   - A failing check gives `needs-attention` with its first lines. A pass lets the label go green as before.
4. In trunk mode this runs before the full-CI request, so a head that conflicts never starts its full run (t240).
5. A green label holds for the main it was checked against, until the next resync (`label_resync_seconds`). So after T3
   merges one BLOOM PR, the next one's `ready-to-merge` may still be the answer for the old main. That is the
   rev-fable-mig-14 H1 order. Before T3 merges the next PR, T3 runs `bqueue labels` first, or waits for the next resync.
   `bqueue labels` fetches main afresh, since it is its own process. With main moved and no kept answer, the label turns
   `in-progress` until the runner's trial merge answers. Probe (7) in `tests/test_stale_base.py` shows this.

The answer is kept in `state/<id>/stale-base` (JSON) per head, main and set of commands. A new head, a new main or new
commands make it run again. The run log is `logs/<id>/stale-base-<head12>-<main12>.log`.

## When there is no answer yet

These cases are inconclusive. The label stays `in-progress` with a note that starts `waiting:`. Nothing is kept, no PR
comment is posted, and a later resync tries again. A PR that is out of draft stays out of draft while it waits, since
leaving draft again would start one more CI run (t240). The cases:

- the run is still going, or another trial merge or later-gates run is going (one at a time, in the later gates' slot);
- the host load guard holds starts (`host_starts_held`: the claude or memory hold; no trickle start passes);
- the PR ran at most once in this resync period (`label_resync_seconds` x 0.8);
- the sync comes from another process (`bqueue labels`): only the runner runs it; the others only read a kept answer;
- the fetch, the agent clone, the head, `merge-tree` or the fresh checkout failed;
- the setup failed (npm missing, the registry down) or the run timed out;
- node could not load a module (`ERR_MODULE_NOT_FOUND`): the setup did not build what the check imports;
- the checkout changed during the run (a tracked change or an untracked file that is not ignored);
- a `stale_base_*` setting has the wrong type (fail closed: the note names it).

## Settings

| key | default | meaning |
|---|---|---|
| `stale_base_enabled` | off | `true` turns the check on |
| `stale_base_repos` | `["BLOOM"]` | repos whose PRs on their trunk get the check |
| `stale_base_setup` | `npm ci --no-audit --no-fund && npx --no-install tsc -b packages/support` | runs before the checks; `""` for none |
| `stale_base_checks` | `["node scripts/secret-scan.mjs --check"]` | each must exit 0; `[]` checks conflicts only |
| `stale_base_timeout_s` | 1800 | the whole run; then it counts as inconclusive |

## Why it ships off, and how T3 turns it on

It ships off for two reasons:

- `tests/test_ci_policy.py` drives BLOOM PRs to green with real git. On this host the BLOOM agent clone exists, so with the
  check on, that test would fetch from GitHub as bark-agent; in CI it would wait for a clone. That file is outside this
  item's areas. It needs one stub line (`bq.stale_base_gate = lambda id, it, head: ("ready-to-merge", None, None)`).
- Each check costs an `npm ci` and a partial build per head and main on this host. T3 should see the measured time first.

To turn it on, add `"stale_base_enabled": true` to `settings.json`. The runner reads it at its next settings reload. To
turn it off again, remove the key or set it to `false`. Nothing else changes, and kept answers stay harmless.

## Measured on a real BLOOM PR (read-only)

21 Dec 2026, BLOOM #570 (head `7a5dec53`) against main `26f5bcb2`. Scratch clone, nothing pushed, no label changed:

- fetch of main 0.5 s; merge-tree clean;
- setup plus scan: **78 s**, pass. The checkout was clean afterwards, so `node_modules/` and the build output are ignored;
- with `stale_base_setup` empty, the scan fails at once with node's `ERR_MODULE_NOT_FOUND` for
  `packages/support/dist/src/secrets.js`. So `secret-scan.mjs` does need `npm ci` and a build of `packages/support`.

## Not verified here

- The run inside a real `bqv-later-<id>` unit. The measured run was outside the sandbox, as bark-agent, with a warm npm
  cache. A unit starts with an empty npm cache in its own `/tmp`, so expect a longer first `npm ci`.
- That `npx --no-install tsc -b packages/support` keeps building everything the scan imports, even as BLOOM changes. If it stops,
  the check turns inconclusive (`ERR_MODULE_NOT_FOUND`), never green.
- A PR on another base than main is skipped, as merge-pattern rule 4 is about main.
