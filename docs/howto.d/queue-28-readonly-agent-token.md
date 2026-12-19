# Agent tokens (Q8): agent sessions hold only a read-only GitHub token (queue-28)

**Owner decision:** Q8 (A), Charlie, 10 Dec 2026 about 13:00. Charlie's condition, verbatim: "the write token must be stored
where agent sessions cannot read it, otherwise A changes nothing."

**Code:** `bqlib/github.py` (token checks, unit token files, the push mirror), `bqlib/agents.py` (`push`, `sandbox_plan`, the
run-time refusals), `bqlib/scheduler.py` (the STATUS reason, the wait reason), `bqlib/models.py` (`bundle_push`, the
queue-56 main merge, later gates).

**Probes:** `tests/test_readonly_token.py` (offline, dummy token files in a scratch folder).

Both switches are off by default. Merging and deploying this code changes nothing until T3 turns both of them on.

## What changes when `agent_user.readonly_token` is on

- **Unit token files.** Every agent unit loads only these two (`bqa-*`, `bqv-*`, the `bqs-*` setup and the pool usage read):
  - the read-only token, `GH_TOKEN` from `github-ro.env`;
  - the agent's `claude.env`, as before.

  It never loads `github.env` again. The unit loads the runner's own copies of those two files, in
  `/home/bark/.config/bark/agent-env/` (mode 700, files 0600, in no sandbox). Right before each unit start, the runner reads
  the agent's two files as bark-agent, checks both and copies them.
  - Why copies: systemd reads `EnvironmentFile=` as root and follows links.
  - Between the check and the start, an agent could swap its `github-ro.env` for a link to the write token file.
  - A copy that passed the check cannot be swapped.
- **Start refusals.** No agent unit starts, and STATUS shows `Global: agent token check failed: <why>`, while:
  - the write token file is in a sandbox bind, or outside `/home` and `/srv`;
  - the write token file is a link, not owned by bark, not mode 0600 (or stricter), missing, or holds no `GH_TOKEN=` line;
  - bark-agent can read the write token file on the host (`bark-agent-git` runs there, outside the sandbox);
  - the read-only file is missing or bark-agent cannot read it;
  - the read-only file is byte-identical to the write file, or holds the write token;
  - a file bark-agent can read still holds the write token. By default those are `github.env`, `~/.git-credentials` and gh's
    `hosts.yml` of bark-agent; the agent's `claude.env` is checked too.
  - The same goes for every file directly in `~/.config/bark-agent/`, so a backup such as `github.env.bak-<date>` counts.
    The check can only find the current write token: an old one that was revoked is not looked for.

  Digests are compared, never printed. No reason names a value, only paths. The scheduler asks at most once a minute.
  Every unit start checks again.
- **Push by bundle** for agent worktrees (`/srv/bark-work`). The runner never runs `git push` there, and never runs git with the
  write token inside the agent's repository. Both runner pushes of an agent worktree go this way: `push()` and the queue-56
  main merge of a stale-only PR in BLOOM. A failed bundle push undoes that merge, as a failed `git push` did.
  1. push() keeps its own steps first, as bark-agent in the worktree: the push repair (commit-tree, `pushed-sha`), the
     stale-tree refusal, the merge-main hold and the CI request withdrawal.
  2. As bark-agent, through `bark-agent-git`, `git bundle create -` writes `origin/<branch>..<branch>` into a pipe. For a new branch
     it starts from the agent's `origin/<base>` when the mirror holds that commit, else it is the full branch. The runner
     writes that stream into a file in its own hand-off folder `push-mirrors/handoff/` (mode 700). bark-agent never gets a path there.
  3. As bark, in its clean bare mirror `/home/bark/code/bark-queue/push-mirrors/<repo>.git`:
     - the mirror is made by `git init --bare --template=`, so it holds no hook files at all;
     - every call runs with `core.hooksPath=/dev/null`, `core.fsmonitor=false` and fsck on;
     - no GIT_* variable from the caller reaches it.

     The runner fetches the remote branch there, runs `git bundle verify` and checks the bundle carries exactly
     `refs/heads/<branch>` at the worktree's HEAD. Then it fetches the bundle into a private ref.
  4. The fetched tip must be that HEAD and must descend from the remote tip: a fast-forward, never a force-push.
  5. `git push <url> <sha>:refs/heads/<branch>` from the mirror. The write token reaches only that one process, as an
     `Authorization` header for github.com through `GIT_CONFIG_COUNT`. It never goes into a config file, and never onto the
     command line. Every credential helper is off for that one call.

  The mirror fetches from GitHub with bark's own git login, as every runner checkout does today.

## What changes when `agent_user.require_sandbox` is on

An item whose agents would run as bark waits, with a clear reason, instead of starting:

- programs items, until `agent_user.programs_enabled` is on;
- OpenCode items, until bark-agent gets an OpenCode login of its own;
- adopted worktrees that cannot move into the sandbox, and branches whose earlier run was as bark;
- every item while `agent_user.enabled` is off.

The reason starts `waits for the sandbox:`. The same rule stops an agent call, a worktree setup step and a later-gates run
that would run as bark. A start refused in `prepare_wt` goes back to the queue with nothing touched.

## Settings (`agent_user`)

| Key | Default | Meaning |
|---|---|---|
| `readonly_token` | false | the read-only token, the checks and the push by bundle |
| `require_sandbox` | false | no agent session, setup or later gate as bark |
| `token_ro_file` | `/home/bark-agent/.config/bark-agent/github-ro.env` | the agents' read-only token |
| `token_write_file` | `/home/bark/.config/bark/push-github.env` | the runner's write token |
| `agent_env_dir` | `/home/bark/.config/bark/agent-env` | the runner's checked copies the units load |
| `token_scan_files` | `github.env`, `.git-credentials` and gh `hosts.yml` of bark-agent | none may hold the write token |
| `push_mirrors` | `<queue home>/push-mirrors` | the bare mirrors and the runner's hand-off folder |

## The token Charlie makes

Fine-grained token, nothing more than this:

- repositories: bark-recon, BLOOM, bark-queue and bark-research;
- permissions: Contents read-only, Pull requests read-only, Actions read-only, Metadata read-only;
- expiry: 90 days. T3 sets a calendar note 7 days before expiry, to swap it in time.

## Files, owners and modes

| File | Holds | Owner | Mode |
|---|---|---|---|
| `/home/bark-agent/.config/bark-agent/github-ro.env` | `GH_TOKEN=<read-only token>` | bark-agent | 0600 |
| `/home/bark/.config/bark/push-github.env` | `GH_TOKEN=<write token>` (a new one, step 3) | bark | 0600 |
| `/home/bark/.config/bark/old-github.env` | the old write token, kept for the undo until step 6 | bark | 0600 |
| `/home/bark/.config/bark/` | the write token's folder | bark | 0700 |
| `/home/bark/.config/bark/agent-env/` | the runner's copies (made by the runner) | bark | 0700 |
| `/usr/local/bin/bark-agent-git` | line 4 sources the agent's token file | root | 0755 |

## Deploy checklist for T3 (after Charlie merges), with the undo for each step

Never print or `cat` a token file. Use `install`, `mv`, `sed -i` and `ls -l`.

1. **Merge and restart the runner.** Both switches stay off, so nothing changes yet.
   Undo: revert the merge commit and restart.
2. **Install the read-only token.** Charlie pastes it through a private card.
   `install -m 600 -o bark-agent -g bark-agent <tmp file> /home/bark-agent/.config/bark-agent/github-ro.env`, then remove the
   temporary file at once. Undo: `rm` that file.
3. **Install a new write token, and take the old one out of the agent home.** The old write token is the one in
   `github.env`. It has been every agent session's `GH_TOKEN` since 9 Dec. Copies of it may sit anywhere an agent wrote:
   transcripts under `/home/bark-agent`, say, or files in `/srv/bark-work`. Moving it would leave those copies working, so the
   runner gets a brand new token instead:
   - Charlie makes a new write token, with the same repositories and permissions as the old one, and pastes it through a
     private card.
   - `install -d -m 700 -o bark -g bark /home/bark/.config/bark`.
   - `install -m 600 -o bark -g bark <tmp file> /home/bark/.config/bark/push-github.env`, then remove the temporary file at
     once. The new token goes nowhere else.
   - In `/usr/local/bin/bark-agent-git`, line 4: `github.env` becomes `github-ro.env`. Keep a backup `.bak-<date>`.
   - `install -m 600 -o bark -g bark /home/bark-agent/.config/bark-agent/github.env /home/bark/.config/bark/old-github.env`,
     and then `rm /home/bark-agent/.config/bark-agent/github.env`. This keeps the old token for the undo, out of the agent's reach.
   - Keep no copy of `github.env` in the agent home: no `.bak`, no `.old`. The runner refuses to start agent sessions while any file
     in `~/.config/bark-agent/` holds the new write token. It cannot find copies of the old one, so step 6 revokes it.

   Undo: put the backup of `bark-agent-git` back, then
   `install -m 600 -o bark-agent -g bark-agent /home/bark/.config/bark/old-github.env /home/bark-agent/.config/bark-agent/github.env`.
   Then `rm` `push-github.env` and `old-github.env`, and Charlie revokes the new token. The agents knew the old token already,
   and the new one never reached the agent home.
4. **Turn on both settings** in `settings.json`: `agent_user.readonly_token` true and `agent_user.require_sandbox` true.
   Do it right after step 3. Between the two steps, agent units cannot start (their `github.env` is gone), and agent
   worktree pushes fail; `bqueue retry` restarts those rows.
   Undo: both false (the rollback below).
5. **Check.**
   - STATUS has no `agent token check failed` line.
   - A new agent item pushes: runner.log says `pushed <sha> to <branch> by bundle from the runner's mirror`.
   - The OpenCode decoy check passes (17 Dec B2: OpenCode resumes only after it).
6. **Revoke the old write token.** Do it once step 5 shows a push by bundle. Charlie revokes the old token on GitHub, and
   after that T3 removes `/home/bark/.config/bark/old-github.env`. From here on, no token that an agent session ever held can write.
   Undo: none. The rollback below then needs the new token, as it says.

A gentler variant of steps 3 and 4 leaves no failing pushes in between:

- install the new write token as `push-github.env` (the first three points of step 3);
- turn the settings on: pushes go by bundle with the new token at once;
- then repoint `bark-agent-git` and move `github.env` out of the agent home (the last points of step 3).

Between the second and third point, agent sessions can still read the old token in `github.env`. The runner does not
notice that, because it only knows the new token. Keep that gap short; step 6 closes it for good.

## Rollback

Set `agent_user.readonly_token` and `agent_user.require_sandbox` back to false. The units then load `github.env` again and
agent worktrees push with `git push` as bark-agent, as before. Those pushes need the write token back in `github.env`: that is
the undo of step 3. Until then, agent sessions keep only the read-only token and their pushes fail.

After step 6 the old token no longer works, so the rollback puts the new write token into `github.env`. Agent
sessions can then read it. When the switches go back on, Charlie makes another new write token and revokes the one agent
sessions could read.

## Left for later

- `push-mirrors/` in the queue home is not in `.gitignore` yet (that file is outside this item's areas).
- An OpenCode login of bark-agent's own, so OpenCode items can run in the sandbox.
- A `git gc` schedule for the mirrors; `gc.auto` handles it today.
