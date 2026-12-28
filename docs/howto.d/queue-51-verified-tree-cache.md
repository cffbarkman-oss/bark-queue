# queue-51-verified-tree-cache: one runner-owned full check per tree (T3 t321, load t320, 16 Dec 2026)

Before this item, a BLOOM item ran the same `npm run check` (25-30 min here) on the same tree several times: once by the
implementer at the end, once by each reviewer, and again in each fix round. Same inputs, same verdict, several times the CPU.
Now the runner runs it once per key and every agent reads that one result.

## What the runner does

- **Key** = sha256 of (repo, `git rev-parse HEAD`, `git rev-parse HEAD^{tree}`, base, node major, command,
  `settings.verified_cache.version`).
  - The *commit* is part of the key, not only the tree, because some gates read history. BLOOM gate 11 (`commit scope`) reads
    each commit's subject, trailers and files from base to HEAD, and the secret scan reads every commit's blobs. A subject-only
    amend, an add-then-revert pair, or the runner's own re-commit in `push()` keeps the tree but is a new key with no result.
  - *base* is the SHA `refs/remotes/origin/<trunk>` points at when the key is computed. That is what an unpinned
    `npm run check` resolves `origin/main` to at that moment, and what CI pins (`BARK_COMMIT_SCOPE_BASE` = the PR base tip).
    Every step runs with `BARK_BASE_REF` and `BARK_COMMIT_SCOPE_BASE` set to that SHA, as the trunk baseline pins its SHA
    (queue-10b), so a fetch by another lane during the run cannot move it.
  - **One check per head** (review fix round 2). `origin/main` moves about every 20 min, and a check takes about 28 min. So a
    result stays pinned to the base read when its check started, the way CI pins a PR's base when its run starts. A published
    or running check for the same commit and tree is that head's check while its base is still on `origin/<trunk>` (the trunk
    was not rewritten) and at or after the head's fork point (`vc_find`, `vc_base_ok`). A moved tip never cancels, repeats or
    discards a head's check. Every reader names the base it used.
  - *node major* is the major version of the node the sandbox runs (`/usr/local/bin`, `/usr/bin`). The run prints `node --version`
    first and publishes nothing if the major differs.
  - *command* is `install && build && check` (BLOOM: `npm ci --no-audit --no-fund && npm run build && npm run check`). That is a
    fresh install and build, as CI does before the check, so a stale `dist/` in an agent worktree can never change the verdict.
- **Where it runs**: unit `bqv-verify-<id>`, as bark-agent in the existing bqv sandbox, in a fresh detached worktree at the key's
  commit inside that unit's private tmp. No agent can change that tree during the run. The runner (bark) only starts the unit and
  publishes the result.
- **Result folder** `/srv/bark-queue/verified/<repo>/<key>/` holds `check.txt` (stdout, stderr, the inputs and the exit code),
  `gate-summary.json` (check-all's `dist/gate-summary.json`), `exit-code`, `inputs.json`, and `done`, which is written last.
  - Folders are 0755 and files 0644, all owned by bark. bark-agent and bark-ci cannot write there.
  - A reader counts a folder only if it has `done` and every folder from the root down, and every file in it, is owned by the
    runner's user and closed to writes by others. A symlink or a group-writable entry is never a result.
  - `status/<key>.json` says `queued`, `running`, `published`, `not-published` (with the reason) or `superseded`.
  - On runner start, after the leftover `bqv-verify-*` units are stopped, every `queued` or `running` status is removed
    (`vc_sweep_stale`): that run is gone. A `running` status older than `timeout_s` + 900 s is never reported as running.
- **Publish rules** are the baseline's. After the run, the worktree must still be at the commit and tree, with no tracked change
  and no untracked file that is not ignored. Secret-shaped output (ss_redact) is withheld and never retried. A failed install or
  build, a time-out (`verified_cache.timeout_s`, default `later_gates_timeout_s` 5400 s), a node mismatch or a missing or
  unparsable gate summary publishes nothing. A red check *is* published: its verdict is the same as anyone else's.
- **When it runs**:
  - During an implement or fix agent run, a watch (every `poll_s`, 20 s; `git --no-optional-locks status`, so it never takes the
    agent's index lock) starts the check once the worktree is clean at a new commit and HEAD has not moved for `settle_s` (60 s).
    - A run that resumes on the agent's own commit (after a runner restart) checks that head too. A fresh implement (HEAD is the
      trunk tip) and a fresh fix round (HEAD is the head the reviewers just read, `reviewed-sha`) do not.
    - The watch starts at most one check per head per agent run. When only `origin/<trunk>` moves, it neither restarts nor
      repeats the check.
  - After the agent run ends, and again after the push, the runner starts it if needed (`vc_kick`; a no-op when the result is
    done or running). The second kick covers `push()` re-committing the tree as a new commit.
  - A newer head of the same item cancels the older run, whose unit stops within seconds. A run of the same head at another
    base is never cancelled: it finishes and is the head's check. An item that ends cancels its run.
  - At most `max_running` (4) checks run at once, and the same head runs at most `max_attempts` (2) times per runner process.
  - Only agent worktrees (`/srv/bark-work`) of a repo in `verified_cache.repos` (default BLOOM only) get a runner check.

## What the agents do

- **Reviewers**: before the first reviewer of a round, the runner looks up the reviewed head's check (a new one only if the head has
  none) and waits for it (the phase shows `runner check (queue-51) ... waiting`). If it is published, every reviewer of the round
  gets one runner line (`Runner note (queue-51)`) after the review template. A tip that moves before or during the wait, or
  between the reviewers, does not change the line. The line names the folder and its inputs, including the base `B` the check
  was pinned to, and says to read `check.txt`, `exit-code` and `gate-summary.json` instead of re-running the branch's full check.
  - The line holds only while `git status --porcelain` is empty and `git rev-parse HEAD` prints the check's commit. Otherwise
    the reviewer runs the check itself (fail closed).
  - The result is the branch against `B`. A reviewer that re-runs a gate to compare pins it the same way
    (`BARK_BASE_REF=B BARK_COMMIT_SCOPE_BASE=B`). For the trunk side of review.md point 4 it uses `<sha>` = `B` when
    `<baseline>/<repo>/B/done` exists; otherwise point 4 applies as written. Targeted tests are unchanged.
  - The review template is not edited, and the queue-48 sentence stays as queue-48 owns it. With no published result there is
    no line, and the template's old rule applies.
- **Implementer and fix rounds**: their prompts get one runner line. For the final full check, commit everything, then run
  `python3 /home/bark/code/bark-queue/bqueue.py verified <id> --wt <worktree> --wait 540`.
  - It prints `done <folder>` (exit 0): read the result there. The line names the base the check was pinned to (and the
    current tip when that has moved since).
  - Or `running|queued <folder>` (exit 3): run it again to keep waiting.
  - Or `none: <why>` (exit 1): leave the full check to the runner; do not run it yourself. Run the affected tests and `npm run typecheck`.
  - The helper is read-only and looks up the head's check exactly as the runner does (`vc_find`), so a tip that moves while
    the check runs still reports `running`, then `done`. It works inside the sandbox, where `state/` is
    hidden. It also waits through the short `settle_s` window before the watch has picked up a fresh commit.
- T3 can run the same command on the host: `bqueue verified <id>`.

## Settings

`settings.json` → `verified_cache`:

| key | default | meaning |
|---|---|---|
| `enabled` | `true` | `false` = the old flow: no runner check, no prompt lines, every agent runs the check itself |
| `version` | `1` | part of the key; bump it to invalidate every result |
| `keep` | `200` | newest result folders kept per repo (by the time of `done`) |
| `repos` | BLOOM | `{repo: {install, build, check, summary}}`; a repo without all three commands gets no runner check |
| `root` | `/srv/bark-queue/verified` | result root |
| `timeout_s`, `settle_s`, `poll_s`, `max_running`, `max_attempts` | 5400, 60, 20, 4, 2 | as above |
| `order` | `fifo` | TCW: checks waiting for one of the `max_running` slots run in the order they were queued; `any` = the old loop (whichever waiting thread woke first) |
| `review_wait_from_start` | `true` | TCW: the review's `timeout_s + 900` s wait starts when the check gets its slot (hard cap four times that), so a long queue no longer sends reviewers back to running the check themselves; `false` = the clock starts when the review asks |
| `green_answers_point4` | `false` | TCW (needs Charlie's call on the 9 Dec P12 rule before it is turned on): the reviewer note says a green published check (exit code 0) answers review point 4 (no trunk clone, no trunk `check-protected` / `check-all --from audit-status`, no second branch run); a red one limits the trunk comparison to the gates that are not `pass`, at the check's own base; `false` = the old note |
| `handoff` | `false` | TCW: `true` = implement and fix agents commit and end instead of waiting in `bqueue verified --wait`; before each review round the runner waits for the check with no agent session and, when it is red, runs up to `handoff_fixes` fix sessions (`checkfix<round>[-n]`, not review fix rounds) that get the folder and the failing gates, then pushes |
| `handoff_fixes` | `1` | TCW: 0 to 3 check-fix sessions per review round in hand-off mode; 0 = a red check goes to the reviewers |
| `cpus` | unset | TCW: unset = the check unit's CPU list is `agent_cpus` of `verify-<id>` (a crc32 window, so two checks can share CPUs); `0` = no pin; `n` = n CPUs from the check's slot, disjoint between the checks that run at once |
| `cpu_weight`, `nice` | unset | TCW: `CPUWeight` (1-10000) and `Nice` (0-19) of the check unit, applied after every other property; unset = the unit's properties as before (PR-BQ-A box props, then `agent_user.extra_properties`) |
| `env` | `{}` | TCW: `BARK_GATE_JOBS` and/or `BARK_TEST_CONCURRENCY` (1-99) exported for every step next to the pinned base; a non-empty `env` joins the key through the version (`1+env:...`), so a result made with other settings is never read as this one |

`inputs.json` of a published result also has `step_seconds` (node, install, build, check, summary), `queued_seconds` (from
`vc_start` to the slot) and `cpus` (the unit's CPU list, "" for none) since TCW.

Old status files of pruned keys go after two time-outs. Only 64-hex folder names are ever removed.

## Identical verdicts

No gate, command or blocking rule changes. The cached run is the repo's own full check on exactly the commit, base and node the
key names. A different commit (even with the same tree), node, command or version is a different key with no result. A
dirty tree has no key. The base is the one input a reader does not recompute: it reads the head's check at the base that check
was pinned to and is told that base, so a re-run pinned to it gives the same verdict.

The base is the tip of `origin/<trunk>` when the head's check starts, the same SHA an unpinned run in that worktree resolves at
that moment, and later readers keep it (the CI rule: a run's base is pinned when it starts). It is never older than the fork point. Pinning the fork point would change what some BLOOM gates accept. For example, `counts.mjs`
accepts generated register parts that match the merge base *or* the base tip, and the OpenAPI and secret-scan gates compare
against `resolveBaseRef()` (review fix round 1). The base is printed in `check.txt`, in `bqueue verified` and in the reviewer line.

Why per head: the shared agent clone's `origin/main` moves whenever any lane fetches a newer trunk. Its reflog for 15-16 Dec
shows a move every 20 min (median of the last 39 moves), and a BLOOM check takes about 28 min. Round 1 keyed every reader on the
*current* tip. So a move during the check or between reviewers sent the reviewers, and the implementer's helper, back to their
own runs, and the watch and the review round started extra runner checks at the new tip. Per head was more checks than before.
Since round 2, the tip read when the head's check started stays that head's base for every reader.

## Measured (success metric)

Before. These counts come from the saved reviews (`reviews/<id>.round*.md`, files written 14-16 Dec 2026). They cover the 131
BLOOM items reviewed in that window: 183 review files on 166 reviewed heads. Every review template asks the reviewer to run every
branch check itself, and each head was made by an implement or fix round whose prompt asks for `{check}` once. So the floor is:

| | full checks on branch heads | per head | per item |
|---|---|---|---|
| before (implementer/fix + reviewers) | 166 + 183 = 349 | 2.10 | 2.66 |
| after (one runner check per head; expected, not yet measured) | 166 | 1.00 | 1.27 |

That is up to 183 fewer full checks (52%) for those items. Trunk moves no longer change this. The *after* row assumes every
runner check publishes. A head whose check publishes nothing falls back to the old flow for that head: the implementer and both
reviewers each run the check, on top of the runner's attempt. That happens on a failed install or build, a time-out, a node
mismatch, a changed tree or withheld output. The *after* row is projected, not measured: the only measured "after" figure will
be the Done-when log count on a live item after deploy. This counts only the floor: an implementer that ran the check more than once,
or a reviewer that re-ran it after a failure, adds to *before* only. The trunk side is not counted (queue-10/queue-50 cover it).

Each check costs this much on this box. The 20 trunk-baseline runs of 14-15 Dec
(`/srv/bark-queue/baseline/BLOOM/*/exit-codes.json`, setup + check-protected + check-all from audit-status, the closest
runner-measured full check) took a median of 1662 s wall (min 1383, max 1830). At that cost the 183 saved runs are about 84 h of
check wall time over 2.5 days. CPU seconds per check were not measured: `/usr/bin/time` is not installed on this host, and a
BLOOM full check run only to measure it would add the very load this item removes.

The runner's own overhead per active lane, measured here under `nice -n 10` on BLOOM's checkout (7159 tracked files, median of 5,
load5 3.6 at the time): `git --no-optional-locks status` 0.036 s wall / 0.054 s CPU; the `rev-parse` calls (measured with
`merge-base` in place of the third, which round 1 replaced by a cheaper `rev-parse`) together 0.058 s / 0.058 s; `node --version` 0.005 s. That is about 0.12 s CPU every 20 s while an implement or fix agent runs.

After deploy (Done-when: one live BLOOM item shows exactly one full check per head):

```sh
# one 'published' line per head (commit) the runner checked, and which reviewers read it
grep -E '<id>: runner check \(queue-51\)' ~/code/bark-queue/logs/runner.log
# reviews that did not name the result folder (the runner line asks them to; none while a result was published)
grep -L '/srv/bark-queue/verified/BLOOM/' ~/code/bark-queue/reviews/<id>.round*.md
```

Rollback: `verified_cache.enabled = false` (live on the next settings reload). Results already published stay readable until
pruned. Remove `/srv/bark-queue/verified` to drop them.
