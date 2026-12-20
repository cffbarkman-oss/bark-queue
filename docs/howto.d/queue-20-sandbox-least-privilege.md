# Sandbox least privilege per unit (queue-20)

**Findings:** rev-bq-04 bq4-005 (b) and (c), in `reports/2026-12-09/rev-bq-04-runner-pr1-rereview.md`.

**Code:** `bqlib/github.py` (`sandbox_cmd` and the helpers above it), `bqlib/agents.py` (`run_cmd` turns a refusal into a
refused call). **Probes:** `python3 -I tests/test_sandbox.py` (offline; no sudo, no systemd, no real token file).

## Which unit gets which credential, and why

Every unit runs as bark-agent through `sandbox_cmd`. Its name prefix says what kind of unit it is.

| Unit | What runs there | Credentials | Read-write under `/srv/bark-work` | Read-only besides `ro_paths` |
|---|---|---|---|---|
| `bqa-<id>` | the agent session; `bqa-usage-<pool>` reads a pool's usage | Claude (`claude.env`, or the pool's login), GitHub, Etherscan for listed items | as before: all of `repos/` and `wt/`. With `own_worktree_only`: its worktree and its repo's clone | with `own_worktree_only`: that clone's `.git/hooks` and `.git/config` |
| `bqs-<id>` | `npm ci` in the item's worktree (prepare_wt) | **none** | its own worktree | its repo's clone |
| `bqv-later-<id>` | the later gates (queue-17) | **none** | nothing: its checkout is in its own `/tmp` | its repo's clone |
| `bqv-verify-<id>` | the runner's check (queue-51) | **none** | nothing | its repo's clone |
| `bqv-baseline-<repo>` | the trunk baseline (queue-10) | **none** | nothing | that repo's clone |

- **Why an agent unit keeps its tokens.** Claude needs its login to think at all. The agent reads GitHub with `gh` and
  fetches with git. No push runs inside any unit: the runner pushes from the host, by bundle once `readonly_token` is on
  (queue-28), and then the agent unit loads only the read-only token.
- **Why the setup and gate units need none.** `npm ci` reads the public registry: bark-agent has no `~/.npmrc`. The gates run
  offline. The runner fetches the head and the base into the clone before a gate unit starts. These units run code that nobody
  reviewed yet: every install script in the lockfile, and the PR's own scripts. So they get nothing they could leak or push with.
- **Why a box unit no longer sees the agent home.** Dropping `EnvironmentFile=` alone is not enough. The home holds
  `github.env` and `claude.env`, every pool's Claude login, `~/.gitconfig` and `~/.npm`. Git on the host reads `~/.gitconfig`
  (`bark-agent-git`), and agent units run `npx` packages out of `~/.npm`. A box unit could read the first and plant code in the
  others. Its `HOME` is now its own `/tmp`.
- **Why only its own paths.** Before, every unit could write every item's worktree and every clone's `.git/hooks`
  (bq4-005 (c)). A box unit now sees only its item's clone, read-only. A setup unit also sees its own worktree, read-write.
  Which repo it is comes from the unit name and the queue row, never from a file in a worktree.

## What changed for T3

- **Box units (`bqs-`, `bqv-`), on by default.** No `EnvironmentFile=`, no Claude login. The token names are unset
  (`UnsetEnvironment=`). No bind of the agent home or the reports folder. `HOME=/tmp`. Binds as in the table.
- **npm cache.** A box unit's npm caches in its own `/tmp/.npm`. So the first `npm ci` of each later-gates or verify run
  downloads everything from the registry. That costs some time and is on purpose: a shared writable cache would let PR code plant an `npx`
  package that a token-holding agent unit then runs. The setup's cache lives in the item's own tmp folder and goes when the
  item ends. The baseline's cache stays in its own folder between trunk commits.
- **Settings stay out of box units.** In `agent_user.extra_properties`, a box unit drops these keys: `EnvironmentFile=`,
  `LoadCredential*`, `SetCredential*`, `ImportCredential=` and `PassEnvironment=`. From `ro_paths`, `extra_properties` binds
  and the programs toolchain it drops every bind in the agent home or above it (such as `/home`), with links resolved.
  Agent units take them as before.
- **`readonly_token` on.** Box units load nothing, so they skip the queue-28 token check. A token fault now stops only agent units.
  The later gates, the runner's check and the baseline keep running.
- **Refusals (`SandboxRefused`), fail closed.** Nothing starts when a unit's own paths cannot be bound safely:
  - a link at or below `wt/` or `repos/` (one above `/srv/bark-work` is the host's own, and fine);
  - a folder that is not one of its own under `wt/` or `repos/`, or a path with a space or a colon;
  - no queue row or no repo for the unit, an unknown unit kind, or a Claude login asked for a box unit.

  Where a refusal shows:
  - setup: the item fails at start with `unit bqs-<id>: ...`;
  - later gates: `later gates, head=<sha8>: the run failed: SandboxRefused: ...` (no result, tried again);
  - runner check: `runner check (queue-51) at <sha8> failed: SandboxRefused: ...`;
  - agent unit, only with `own_worktree_only`: a refused call, `sandbox binds refused: ... no agent session started`.

## Switches and rollback

- **`agent_user.box_least_privilege`**, default on. Set it to `false` to get the box units from before, word for word
  (token files, the agent home, and all of `repos/` and `wt/`). Only `false`, `0`, `"false"`, `"off"` or `"no"` turn it off.
- **`agent_user.own_worktree_only`**, default off, like `readonly_token`. The agent unit is every agent's whole world,
  so turn it on for a canary first. Check that one item's agent commits and the runner pushes. Check that its review and fix
  rounds run. Rollback: `false`.
- **B1 rollback (`agent_user.enabled = false`) works as before.** New items run as bark again. Items already under
  `/srv/bark-work` finish there, and their setup and gate units stay narrowed (probe 1).

A quick look at a unit on the host, without starting it (it only makes the unit's tmp folder), from the queue home:
`python3 -c 'import bqueue as b; print(b.sandbox_cmd("later-<id>", "/tmp/wt", ["true"], "bqv"))'`.

## What stays unverified

- Nothing here ran systemd: this item's sandbox cannot use sudo. A read-only bind over a read-write parent, and a file bind,
  follow systemd's documented order of mounts. Nobody has started such a unit on the host yet.
- The cold npm cache's cost per run on the host is not measured.
- With `own_worktree_only` off, agent units still see every worktree and clone. With it on, the shared clone's refs and objects
  still stay writable from inside the agent unit. So do the other worktrees' admin folders under `.git/worktrees/`. A per-item clone would
  close that (the report's "later" step).
- The agent home, `~/.gitconfig` included, stays writable for agent units. Git on the host reads it.
- The bind checks run just before the unit starts: a link swapped in between, by code running as bark-agent on the host,
  is not caught.
- bq4-005 (a), gate runs as `bark` for worktrees outside the sandbox, is not in this item. Neither is the owner question
  about branch protection.
