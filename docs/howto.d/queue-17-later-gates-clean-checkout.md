# Later gates in a fresh checkout (queue-17)

**Sources:** rev-bq-04 bq4-003 (d); rev-bq-05 bq5-002 to bq5-012.

**Reports:** `reports/2026-12-09/` in the bark-queue home.

**Code:** `bqlib/models.py`, `bqlib/github.py` and `bqlib/status.py`.

**Probes:** `tests/test_later_gates.py`.

## Where the later gates run now

CI can stop at a known red gate, or at an owner-waived one.
The runner then runs `check-all.mjs --from <next gate>` itself.

- It never runs in the item worktree.
- Each run gets a fresh detached checkout of the head.
- The checkout is made with `git worktree add --detach`.
- After the run, the runner checks the checkout again.
- It removes the checkout afterwards, even after errors and timeouts.
- A checkout left by a killed runner goes first.

**Agent items:**

- The checkout is `/srv/bark-work/tmp/later-<id>/wt`.
- It runs as bark-agent in unit `bqv-later-<id>`.
- Inside that unit, the checkout is `/tmp/wt`.
- The folder has mode 700. Only that unit binds it.
- Runner start stops a leftover unit, like all `bqv-*` units.

**Why not the item's temp folder** (`/srv/bark-work/tmp/<id>`):

- The item's own sandbox binds that folder.
- So a fix round could change the checkout.
- And the end of an item run deletes that folder.

**Adopted worktrees** outside `/srv/bark-work` use a private `mkdtemp` folder.
They run as the runner's user, as before.

**Where the checkout comes from:**

- `git worktree add` runs with the item worktree's git.
- The worktree's files, index and HEAD stay untouched.
- With no item worktree, it uses the repo's agent clone.
- A missing head or PR base is fetched by SHA.
- That fetch writes no ref and no `FETCH_HEAD`.

## Node 22 and Node 24

`later_gates_cmd` first runs the lockfile check, `npm ci` and the build.
All three run on Node 22.
Then check-all runs on Node 22, then on Node 24.
Node 24 is `/usr/local/lib/bark-node24/bin/node`.

- Each leg first checks `node --version`.
- A wrong major version prints a marker and exits 97.
- Marker: `=== later gates: node vX is not N ===`.
- Nothing is recorded then; the next label sync tries again.
- A missing Node 24 is inconclusive: logged once, never recorded.
- A pass needs both legs.
- The gate name is shell-quoted now (bq6-007).

## What the runner records

- `state/<id>/later-gates-<head12>`: empty for a pass, else the failures.
- `state/<id>/later-gates-<head12>.at`: the stop the answer is for.

A new stop runs the gates again.
Examples are a changed `known_trunk_red_gates` or a new owner waiver.

**Guard (i):** after the run, the checkout must be the head.
It may hold no changed file and no untracked file.
Python caches do not count. Otherwise the result is discarded.

**Guard (ii)** is unchanged: a head without its PR base gets "not verified".

**No answer:** a run can end without one.
Causes are no checkout, a wrong node, or a changed checkout.

- A head is tried at most twice per runner process.
- Then the log says `gave up after 2 runs`.
- The PR stays `in-progress` until a runner restart.

**To rerun the gates by hand:** delete both sets of files.

- `state/<id>/later-gates-<head12>*`
- `state/<id>/ci-<head12>*` (the CI answer holds the later-gates answer)

**Log lines to look for:**

```text
<id>: stopped at <gates>; later gates from <gate>, head=<sha8> base=<sha8>
<id>: running on node22 and node24 in a fresh checkout
<id>: later gates from <gate>, head=<sha8>: pass on node22 and node24
<id>: later gates, head=<sha8>: <why>; nothing recorded, try=1/2
```

## The rev-bq-05 findings

| finding | what this item did |
|---|---|
| bq5-002 | Answered, not fixed: the fix breaks check 5 of `tests/test_shared_pr_label.py`, outside this item's areas. |
| bq5-003 | Fixed: `is_dirty` counts untracked files, except ignored ones and `__pycache__` folders. A failed `git status` also counts as dirty. |
| bq5-004 | Head binding came with queue-23 (`0faf1e5`). New: `owner_ok` needs a real date, at most one day ahead. |
| bq5-005 | The note gives the whole HOWTO recipe now. It is rewritten when the check falls back to `pushed-sha`. `bqueue rereview` needs `bqlib/cli.py`, so it is not done. |
| bq5-006 | Fixed by the fresh checkout. The item worktree no longer matters. |
| bq5-007 | Answered, not fixed: the fix belongs in `bqlib/agents.py`, outside the areas. |
| bq5-008 | Fixed. A blank line no longer ends the protected-regions block. |
| bq5-009 | Fixed. Each known gate is compared line by line. |
| bq5-010 | Fixed. STATUS.md uses `owner_ok`, as the label does. |
| bq5-011 | Done by T3 in `1cab78a` (HOWTO, Green-label safety). |
| bq5-012 | Fixed. A CI answer is read again after the known-red lists change. The tag is in `state/<id>/ci-<head12>.known`. |

After this deploys, each cached CI answer is read again once.

**Side effects of bq5-003**

Three callers in `bqlib/agents.py` now see untracked files:

- A review with an untracked file records `dirty:` in `reviewed-sha`.
- The warning after implement fires for untracked files too.
- That warning text still says "tracked".
- With no commit but an untracked file, implement ends `failed`.
- Before, it ended `no-changes`.

## Not verified here

The probes run offline, with fakes for sudo, systemd-run, gh, node and npm.

- A real `bqv-later-<id>` unit on the host.
- Its sudo `install` and `rm` calls.
- Git inside the unit, via the checkout's `.git` file.
- That file points into `/srv/bark-work/repos/<repo>`.
- The queue-51 verify cache works the same way.
- The fetch by SHA from GitHub through `bark-agent-git`.
- A real `npm ci` and build inside the unit.
- Real BLOOM `check-all` logs beyond the samples in the probes.
