# Bark queue: how to use it

The Bark queue runs prompts for you on the netcup server, unattended, with Claude (Fable 5.2 / Opus 5.5 at xhigh) and the OpenCode Go "volume" model. It is **not autonomous**: it only runs the list you (or T3) give it. When the list is empty it stops and does not invent new prompts. Charlie is the only merger; every item ends as one **draft PR**.

Path: `~/code/bark-queue/` · command: `bqueue` · status file: `~/code/bark-queue/STATUS.md` · shared claim list: `~/bark-context/QUEUE.md`.

## The sentences Charlie can type in a T3 Code session on the server

- `Add these prompts to the Bark queue:` (then paste the prompts, or name the files)
- `Write the next 15 prompts from BACKLOG.md and add them to the Bark queue`
- `Show me the Bark queue status`
- `Stop the Bark queue` (new starts stop, running items finish) / `Resume the Bark queue`
- `Release the held items <ids or group> into the Bark queue`

The session must read this file, do the steps below, and answer in plain words (what was added, what is held and why, what runs first).

## What a session does for "add prompts" (steps)

1. Read `~/bark-context/QUEUE.md` (claims) and the open PRs (`gh pr list -R cffbarkman-oss/<repo>`). Do not queue anything already claimed or whose files an open PR touches.
2. For each prompt write a self-contained file `<id>.md`: goal and why, exact files/areas, numbered steps, non-goals, concrete DONE criteria (exact commands), the commit subject. Do **not** repeat the generic rules (no merge, no push, no secrets, devnet-only): the runner adds them. Do not tell it to push or open a PR.
3. Write a TSV (tab-separated, one header line starting with `#`) with exactly these 10 columns, `-` for empty:
   `id  repo  base  model  prompt_file  areas  depends  commit_subject  title  adopt`
   - `id`: `[a-z0-9-]+`, max 48 chars, group-number-slug (e.g. `ledger-03-replay-idempotency`).
   - `repo`: `bark-recon` or `BLOOM`. `base`: `@trunk` (resolved per repo in `repos.json`; edit that one line when the trunk changes).
   - `model`: `fable` (money, wallet, on-chain, authority; xhigh) · `opus` (specs, design, hard cross-module work; xhigh) · `volume` (routine work: OpenCode Go `opencode-go/kimi-k3.1-pro`). Never sonnet. Any item can also name `claude:<model>` or `opencode:<provider/model>`.
   - `areas`: comma-separated path prefixes (end with `/`), exact files or globs the item may touch. Precise areas matter: they decide what can run in parallel. One owner per file.
   - `depends`: ids that must be done **and merged** first (items never stack), or `-`.
   - `commit_subject`: e.g. `fix(review-<id>): <summary>`. **bark-recon's commit-scope gate only accepts** `fix(review-<slug>): `, `review(<x>): `, `ci(<x>): ` or Sol/Astra prompt commits, so new feature work in bark-recon cannot pass today: put it in the held list (step 5) or build it in BLOOM, and ask Charlie.
   - `adopt`: `-` (only used to resume an existing worktree: `<worktree>|<branch>`).
4. `bqueue add <file.tsv>`: validates (ids, repo, model, areas, prompt files, no sonnet), copies prompts, appends to `queue.tsv` and QUEUE.md. It prints warnings for overlapping areas (the runner serialises those).
5. Items that need an owner decision or a gate change: `bqueue add --hold <file.tsv>` (parks them in `queue-held.tsv`; they do not run). `bqueue release <id...>` / `--all` / `--group <prefix>` moves them into the queue after Charlie decides.
6. `bqueue start` (safe to repeat: does nothing if the runner is already running). Then tell Charlie the status.

## Rules the runner enforces

- Starts only when `review-fixes/run.sh` is not running, at most 3 Claude and 4 OpenCode items at once, each in its own worktree from the **current trunk head**, no stacking.
- Skips (and shows why in STATUS.md) any item whose areas overlap an open PR, a running item, or a manual claim in QUEUE.md, or whose `depends` PR is not merged.
- Per item: implement (model above) → fresh-session reviewer (Fable for fable items, Opus xhigh otherwise) → max **2** fix rounds with re-review → one **draft PR** with the review posted as comments. Never merges, never pushes to trunk/main.
- **Adopting manual work** (fix 2026-12-08): if an open PR's head is the item's own queue branch (`queue/<id>-YYYY-MM-DD`), for example because a T3 Code session did the item by hand, the runner adopts that PR and reviews it instead of waiting on it. Manual sessions doing a queued item should use that branch name.
- **Owner-decision findings** (fix 2026-12-08): reviewers list findings that no in-area change can fix (scope exceptions, gate-forced generated files, waivers, wider follow-ups) under `## Needs Charlie's decision` and count them as `owner-decision=<n>`. If those are the only blockers, the item stops at once as `done-blocked` ("needs Charlie's decision") instead of spending fix rounds. Give items realistic areas, including the tests a fix must change and their `review-tests/<slice>/` folder.
- **Reviews of OpenCode items** (owner 2026-12-08 19:10): Gemini Argon always; if the item's areas or title touch money, wallet, on-chain or auth paths, an extra Opus 5.5 high review runs after it. Both reviews are posted on the PR and their counts are summed; the item is clean only if both are clean. Claude items are reviewed by the same Claude model at high.
- **Owner approval of a blocked PR:** when Charlie approves merging a `done-blocked` item (e.g. a waiver), write the decision into `state/<id>/owner-approved` (e.g. `owner 2026-12-08 N1: waive and merge`) and run `bqueue labels`, which binds the approval to the PR's current head. The PR is then marked ready and labelled `ready-to-merge` once CI on that head is green: the approval never stands in for CI, and a later push needs T3's re-check first (gates the owner waives, pushes: see When to merge).
- **Settings** are re-read every loop: edits to `settings.json` apply without a restart. `bqueue add` and `bqueue release` start the runner if it has stopped (it exits when its list is empty). A resumed item keeps the branch it was created on, even on a later day.
- **Brakes**: no new code starts while **25 or more** queue PRs wait on Charlie (labelled `ready-to-merge` or `needs-owner-decision`, setting `brake_open_prs`), or while **60 or more** queue PRs are open in total (`brake_total_prs`, a safety cap). Brake audit 9 Dec 2026 (Charlie: max throughput): Charlie merges about 30 queue PRs a day (median 2 h from open to merge), open PRs use no CI until pushed, and worktrees use about 0.13 GB each on a 629 GB disk, so the real limit is Charlie's review load, not the PR count. PRs that agents still own (`in-progress`, `needs-attention`) count only toward the safety cap. Running code items count toward the total, since they will open a PR; no new starts while the file `~/code/bark-queue/STOP` exists (`bqueue stop` / `bqueue resume`). The STOP file is a **manual off switch only** (owner decision 7 Dec 2026 22:29); there is no 75% rule any more.
- Claude 5-hour or weekly limit: only the **Claude pool** pauses until the stated reset time, then resumes the interrupted item from its worktree (not counted as a fix round). OpenCode items keep running. An OpenCode limit error pauses only the **OpenCode pool**.
- **Slot pools**: Claude 3 slots, OpenCode Go Plus 4 slots (OpenCode starts also wait while the 1-minute load is above 2.0 per CPU).
- **Model tiers** (per-item `model` column; defaults in `models.json`): `hard`/`volume` = Kimi K3.1 Pro (harder code), `standard` = Qwen4 Max (normal code, tests, research), `simple` = MiniMax M4 (simple code, tests, docs). Review of OpenCode items: Gemini 4 Argon; Opus xhigh only if the item touches money/wallet/on-chain/auth paths.
- **Research/audit items**: add `research` in the optional 11th column `kind`. They run on a Go model, write a Markdown report to `reports/<date>/<id>.md`, open no PR and do not count toward either PR brake.
- `volume` items wait while `opencode auth list` shows no login.
- Claims: the runner writes `claimed by queue-runner <time>` and the PR link into the generated block of QUEUE.md. Other sessions claim by adding a row to the **Claims** table in QUEUE.md.

## Commands

```
bqueue status | add <tsv> [--hold] | release <ids|--all|--group p> | start | stop | resume | pause HH:MM
```

Logs: `logs/runner.log`, per item `logs/<id>/`, reviews `reviews/`, costs `costs/all.tsv`, per-item state `state/<id>/`.

## When to merge

- **Only merge PRs that are out of draft and labeled `ready-to-merge`.** The runner marks a PR ready and adds this green label when its item finishes `done` (clean review).
- **`ready-to-merge` always means fully green CI on the current head, except for gates the owner named in `waive-gates:`** (owner t183u, 10 Dec 2026; bark-recon #67 was merged on the label while its gates jobs had failed at its head). An owner approval waives review findings, never CI: pending or unreadable CI keeps the PR `in-progress`, a failure gives `needs-attention` with the failing checks in the note. A waiver is a line `waive-gates: <gate>[, <gate>]` in `state/<id>/owner-approved` (exact `check-all` gate names); the later gates must still pass, and a job that failed without a gate name (timeout, cancel, runner failure) is never waived. A push after the approval or the label gives `needs-attention` at once (an approval is bound to the PR head at the first label sync after it, even while CI there is pending or red), until T3 has re-checked the new commits (moved `ready-sha`) and CI on the new head is green.
- `needs-attention` (red): the item finished blocked or failed. A PR comment says what blocks it. Do not merge.
- `in-progress` (grey): the item is still implementing, reviewing or fixing. Do not merge.
- A `ready-to-merge` PR shows a red `gates` check only for the trunk's known red gate (`known_trunk_red_gates`) or a gate the owner waived. After re-running failed jobs at the same head, delete `state/<id>/ci-<head12>*` so the runner reads CI again.
- `bqueue status` starts with a "Merge now" list of the open ready-to-merge PRs. `bqueue labels` re-syncs the labels of all queue PRs with their item status.

## Status labels (owner 8 Dec 2026 22:18): every open PR in every Bark repo carries one

| Label | Who acts | Meaning |
| --- | --- | --- |
| `ready-to-merge` | Charlie | Merge it. Clean review, or approved by an owner decision (`state/<id>/owner-approved`), or the blocker was resolved (`state/<id>/cleared`); in every case CI on the current head is fully green (except `waive-gates:`). |
| `needs-owner-decision` | Charlie | Answer the question under "Needs Charlie's decision" in the PR's review comment. Do not merge yet. |
| `in-progress` | agents | Still implementing, reviewing or fixing. |
| `needs-attention` | T3 or an agent | Blocked or failed. Do not merge. |
| `on-hold` | nobody now | Parked on purpose (waits on another PR, or kept for history). Do not merge. |

- The runner sets the label for queue PRs. A session that opens a PR by hand labels it and keeps the label current.
- `bqueue labels` creates or updates the labels in every repo, syncs queue PRs and prints `UNLABELED` for open PRs with no status label.
- `state/<id>/cleared` is T3's note that a blocker is resolved without an owner decision (for example the follow-up is queued, or another PR fixed it). It is never used for a product, money, waiver or gate decision.
- Critical Claude items get a second reviewer from the other Claude model: `settings.json` → `second_review` (`{"<id glob>": "opus"}`).

## Lanes, priority and the Fable fallback (owner 8 Dec 2026 23:10)

- **Claude lanes: 5** (`claude_slots`). Server check 8 Dec 23:15: 16 CPUs, 31 GB RAM (21 GB free). The limit is CPU during builds, tests and CI runs, and the 5-hour Claude window; memory is not. Claude starts hold only above load 1.5 per CPU (`claude_max_load_per_cpu`).
- **OpenCode lanes: 4**, started in the order hard (Kimi), standard (Qwen), simple (MiniMax). New OpenCode starts hold while the 1-minute load is above 1.0 per CPU (`max_load_per_cpu`), so Claude work keeps its speed.
- **Fable fallback (owner 8 Dec 11:51, confirmed 23:10):** while `state/pause-fable` is in the future, every Fable item (implement, review, fix) runs the same prompt on Opus 5.5 high. The file is set when a Fable call fails with a usage limit (reset time read from the message), or by T3 when `/usage` shows the Fable week is used up. Review headers and `costs/all.tsv` name the model that really ran. Only an Opus limit pauses the Claude pool.
- A usage limit counts only when the agent run failed. A successful answer that mentions limits is not one.
- `state/commit-scope-areas.tsv` (item id and areas) is rewritten on every `bqueue add` / `release`; bark-recon gate 11 reads it in CI (owner pick A7).

## Usage limits, restarts and the watchdog (audit 8 Dec 2026, 23:50)

- **Claude 5-hour or weekly limit.** The runner reads the reset time from the limit message (`resets 1am (Europe/Stockholm)`, `resets Dec 10, 7am (...)`, `resets in 1h 15m`, or the old `|<epoch>` form), pauses only that pool until the reset plus 2 minutes, and starts the next attempt the moment the pause ends. Only when no time is given does it try again every 30 minutes. A Fable limit moves Fable work to Opus 5.5 high (owner 8 Dec 11:51) instead of pausing.
- **Nothing is lost.** Every Claude phase (implement, review, fix, research) runs with a fixed session id kept in `state/<id>/session-<phase>`. After a limit, or after a runner restart, the same session is resumed with `--resume`, so the agent keeps its memory and its uncommitted work in the worktree. Only if that session no longer exists does the phase start fresh, with a note to continue from `git status` / `git diff`. The review round and an interrupted fix round are kept in `state/<id>/review-round` and `fix-pending.json`, so a restart does not restart reviews at round 0 or hand out fresh fix rounds. OpenCode phases keep the worktree and get the resume note.
- **Restarts are cheap.** Each agent runs in its own process group and writes `state/<id>/agent.pid`. On start, the runner stops agents left by the previous runner and resumes their sessions. A timed-out agent is stopped together with its test runs.
- **Watchdog.** Cron runs `bqueue watchdog` every 5 minutes and at boot. It starts the runner when the runner is not running while unfinished items wait, unless the `STOP` file exists. A failing loop step (for example a `gh` timeout) is logged and the loop goes on.
- **Fold items** (`overlap_ignore_running`, default `fold-*`) do not wait for running items whose areas overlap, and do not block them; they already ignore open PRs.
- Settings: `rate_limit_max_retries` 48 (limit pauses per phase), `agent_timeout_min` 180 (longest phase seen so far: 53 minutes).

## Housekeeping and CI checks (owner picks 9 Dec 2026, morning)

- **Worktrees (B2):** the runner removes a runner-made worktree (`/home/bark/code/wt/bq-<id>`) 7 days (`worktree_keep_days`) after its PR merged or closed, or after a research item ended. The PR's commits stay on GitHub and the local branch is kept; a worktree with uncommitted or untracked files is kept and logged. Hand-made worktrees and worktrees a queued continuation adopts are never touched.
- **CI before `ready-to-merge`:** a clean review is not enough. The runner reads the failed gate names of the PR's CI jobs; any failure outside `known_trunk_red_gates` gives `needs-attention`, and a PR whose CI has not finished stays `in-progress`.
- **Commit subjects:** bark-recon items must use `fix(review-<id>)`, `review(<id>)` or `ci(<id>)` (gate 11); `bqueue add` refuses others.
- **CI result is three-state (rev-bq-03 bq3-002):** no checks yet, a pending check, or a `gh` error keeps the PR `in-progress`; a cancelled check gives `needs-attention` until it is re-run. Only a conclusive result is cached (`state/<id>/ci-<head12>`).
- **Known red gate hides later gates (bq3-001):** bark-recon's `check-all.mjs` stops at the first red gate. When CI fails only on a known gate, the runner runs `npm ci && npm run build && node scripts/check-all.mjs --from <next gate>` in the item worktree at the same head (one at a time, in the background, log in `logs/<id>/later-gates-<head12>.log`, result in `state/<id>/later-gates-<head12>`). The PR stays `in-progress` until that run passes; a failure gives `needs-attention`. To re-run, delete both state files. The proper fix is a keep-going mode in bark-recon CI (ci-04).
- **Merge now follows the label (bq3-003):** only PRs labelled `ready-to-merge` and out of draft are listed; a PR that leaves `ready-to-merge` goes back to draft.
- **Push repair (bq3-004):** when an agent amends a pushed commit, the runner re-commits the agent's final tree on top of the remote only if the remote tip is the runner's own last push (`state/<id>/pushed-sha`) or holds only commits the agent amended. Anything else (a T3 hand-fix, a second item on the same PR) is refused and nothing is rewritten. A resumed worktree first fast-forwards to the remote branch.
- **P4 hold (bq3-005):** when a review of an item touching money, wallet, on-chain program or authority code (docs, gates and runner files excluded) runs on Opus because Fable is out, the runner writes `state/<id>/needs-fable-review`. The PR then stays `in-progress` until a `rev-fable-<id>` item (Fable-only, adopting the same PR) is `done`, or Charlie approves it. T3 queues the `rev-fable-*` row; it runs after the Fable reset.
- **Overloaded API (bq3-006):** an `overloaded_error` is retried after 1-5 minutes; it no longer pauses the Claude pool or switches Fable work to Opus.
- **Starting the runner:** `bqueue start` launches tmux on its own socket (`tmux -L bqueue`) in its own systemd user scope, so a runner started from an agent shell survives that shell (bq3-007). Attach with `tmux -L bqueue attach -t bqueue`.

- **Etherscan key (owner pick B3, 9 Dec):** `~/.config/bark/etherscan.env` (owner-only). The runner passes `ETHERSCAN_API_KEY` only to items matching `etherscan_items` in `settings.json` (EVM research and specs) and tells them the free-plan limits: on BNB Chain and Base only the source-code/ABI calls are free. Never paste the key anywhere.

## Agents as `bark-agent` (owner pick B1, 9 Dec 2026)

- New Claude-runner items that match `agent_user` in `settings.json` (phase 1 on 9 Dec 13:40: research, docs and spec items; phase 2 from 13:52: every new Claude item) run as the no-sudo user `bark-agent`. Adopted worktrees, OpenCode items and items touching `programs/`, `Cargo.toml` or `Anchor.toml` stay as `bark`.
- Their clones and worktrees live under `/srv/bark-work/{repos,wt}`; every git command on them runs as `bark-agent` through `/usr/local/bin/bark-agent-git` with its own fine-grained token (BLOOM, bark-recon, bark-queue, bark-research; contents and pull requests).
- Each agent, setup (`npm ci`) or later-gate run is a transient systemd service (`bqa-<id>`, `bqs-<id>`, `bqv-<id>`): `/home` and `/srv` hidden except `bark-context`, `code/{bark-queue,BLOOM,bark-recon,claude-review}` and the Claude binary (read-only) and `bark-queue/reports` (writable, ACL); no sudo (`NoNewPrivileges`), other processes invisible, private `/tmp` at `/srv/bark-work/tmp/<id>`. Tokens come from `/home/bark-agent/.config/bark-agent/*.env` via `EnvironmentFile` (never in argv).
- See a running agent: `systemctl list-units 'bqa-*'`; stop one: `sudo systemctl stop bqa-<id>`.
- **Rollback:** set `agent_user.enabled` to `false` (live within a minute, no restart). Items already started under `/srv/bark-work` finish there.
- Widening: add globs to `agent_user.items` (or `"*"`) once phase 1 runs clean. Rust/Anchor toolchains are not in the sandbox yet.

## CI runners and the K10 reboot (9 Dec 2026)

- Self-hosted runners (user `bark-ci`, under `/srv/actions-runners/`): bark-recon `netcup-recon` and `netcup-recon-2`; BLOOM `netcup-bloom` and, since 9 Dec 14:15, `netcup-bloom-2` (`/srv/actions-runners/BLOOM-2`, same CPU/memory limits). BLOOM's one runner was the bottleneck: every PR push ran each workflow twice (push and pull_request) and about 16 jobs were queued. BLOOM #90 limits push runs to `main`, like bark-recon's `ci.yml`.
- A PR branch whose workflow files predate the self-hosted move asks GitHub for `ubuntu-latest`, and GitHub refuses ("recent account payments have failed..."). Fix: merge `main` into the branch (no force-push), then move `state/<id>/ready-sha` to the new head once the PR's own files are unchanged (done for BLOOM #78).
- K10 reboot: `/usr/local/sbin/bark-k10-reboot.sh`, a transient root timer `bark-k10-reboot.timer` at 10 Dec 06:56 (moved from 03:00). It touches STOP, waits up to 45 minutes for agents and CI jobs, stops the runner, removes STOP and reboots. The `@reboot` watchdog restarts the runner. Log: `logs/k10-reboot.log`. A STOP file that was already there means "skip the reboot".

## Allowance boost, CPU per lane, tmp sweep (9 Dec 2026 evening)

- **Allowance boost** (owner 9 Dec ~15:40: no Claude allowance unused before a weekly reset). `settings.json` → `boost` = `{until, claude_slots, claude_max_load_per_cpu, agent_cpus, effort}`. While `until` is in the future, those keys override the base settings every loop, and Claude runs (not Haiku) use `effort`. The runner writes the end time to `/srv/bark-queue/effort-boost-until`. The `claude` wrapper (`~/.local/bin/claude`) lets xhigh through only while that file holds a future time, so the boost ends by itself even if the runner stops. To end it early, delete `boost` from settings.json. To size it, compare `claude -p "/usage"`: weekly % left ÷ hours to the reset is the pace needed.
- **CPU per lane:** `agent_cpus` (8) pins each agent to 8 of the 16 CPUs, rotating by item id (`taskset` for `bark` agents, `CPUAffinity` for sandboxed ones). `node --test` and other tools size their worker pools from this, so one lane's tests start 7 workers, not 15. `0` turns it off.
- **tmp sweep (D6):** once an hour the runner removes `/tmp/bq-<id>` and `/tmp/claude-<uid>/-home-bark-code-wt-bq-<id>` of finished items that have been idle 24 h.
- **CI runners:** BLOOM `netcup-bloom`, `netcup-bloom-2`; bark-recon `netcup-recon`, `-2`, `-3`, `-4` (added 9 Dec 15:52). All run as `bark-ci` with CPUWeight 100 (set live with `systemctl set-property`), the same share as an agent. GitHub-hosted runners are never used (owner 9 Dec: monthly GitHub limit reached).
- **Superseded CI runs:** until bark-recon #63 (`concurrency: cancel-in-progress`) merges, cancel queued runs of a branch that has a newer run: `gh run cancel <id> -R cffbarkman-oss/bark-recon`.
- **K10 reboot** moved to 10 Dec 06:56, right after the boost ends.

## Claude usage pacing (owner Q5 A, 9 Dec 2026 late)

- `bark-pace.timer` runs `hooks/pace.py` as `bark` every 30 minutes (at :05 and :35). It reads `claude -p /usage` and compares the burn rate since its last change with the rate that ends the week at about 100% at the reset. It then moves the Claude lanes proportionally, at most 3 per step, between 3 and 10: `boost.claude_slots` while a boost is active, otherwise `claude_slots`. It adds no lanes while the 5-hour window is at 90% or more. In the last 24 hours, with lanes at 10 and allowance left, it sets a pace-owned xhigh boost. Log: `logs/pace.log`; samples: `state/pace.json`; dry run: `python3 -I hooks/pace.py --dry`.
- The runner's CPU load gate still decides whether a lane may start, so pacing never adds CPU contention beyond the gate.
- **Fable pacing (owner M11, 9 Dec night):** the same run reads `Current week (Fable)` and writes `settings.fable_pace.mode`. `priority` when Fable is more than 5 points ahead of its straight line to its own reset, or at 85% or more with over 24 hours left (the ~15% reserve); otherwise `all`. In `priority`, only P4 re-reviews (`fable_only`) and money/wallet/on-chain/authority items run on Fable; other Fable work runs on Opus high, and its review header says so. At 100% the Fable-limit fallback and the P4 hold take over as before.
- To hold lanes by hand: `sudo systemctl stop bark-pace.timer`, edit `settings.json`, and start the timer again later. queue-21 moves this into the runner.
- The pacer runs `claude --setting-sources user -p /usage` in its own 0700 folder `state/pace-cwd` with its own `TMPDIR` (`state/pace-cwd/tmp`), never in the shared `/tmp`, and refuses to run when that folder holds project settings (`.claude/`, `CLAUDE.md`, `.mcp.json`) (bq6-001).
- Settings reload (bq7-006): every loop the runner rebuilds its settings from the built-in defaults plus `settings.json`, so a key deleted from the file (a boost, `fable_pace`) is gone within a minute. An unreadable file keeps the last good settings.
- `bark-tmp-sweep.timer` (hourly) removes `/tmp/bark-*` and `/tmp/rv-*` entries owned by bark or bark-ci once nothing in them has changed for 24 hours (owner D6). Script: `/usr/local/sbin/bark-tmp-sweep.sh`.

## Green-label safety (rev-bq-04 / rev-bq-05, 9 Dec 2026)

- **Review binding:** each review round records `state/<id>/reviewed-sha` (prefix `dirty:` if the tree had tracked changes). `ready-to-merge` is refused, before CI is read, when the PR head differs. To clear it after re-checking a hand fix, delete `reviewed-sha` and `ready-sha`, then set `pushed-sha` to the new head.
- **P12:** a gate in `known_trunk_red_gates` is masked only when every protected-regions line it prints is listed in `settings.known_trunk_red_lines`. Empty that list when bark-recon #52 merges and records the execution digest.
- **Owner approvals:** `state/<id>/owner-approved` counts only when it starts with `owner YYYY-MM-DD`.
- **P4 hold:** set when a review ran on Opus as the Fable fallback and either the item's areas or the PR's real changed files match the money paths.
- **One Fable review on every money PR (owner M10, 9 Dec night):** `reviewers_for` adds a Fable reviewer to any item without one, OpenCode items included (bq7-001), when its areas or its PR's real files match the money list (`P4_RE`: money, wallet, on-chain, authority code and their tests and review tests, including `packages/quote/`, `packages/pnl/`, `money-*` review tests, and since bq7-003 `orderentry`, `bags`, `embedded`, `venues`, every `frontier-*` package, `review-tests/decoders/`, `config/programs.json` and every trunk package whose description names orders, wallets, keys, fees, a curve, a ledger or settlement). The reviewer set is worked out again at every review round, so a fix that adds money files gets the seat (rf7-003). If Fable is out when that review runs, the P4 hold applies and T3 queues a `rev-fable-<id>` row (in `fable_only`) for after the reset. `settings.review_same_model = true` (owner R2) turns this seat off; `opus_for_fable_while_out = true` (R7) lets the Opus stand-in fill it while Fable is out.
- **Fail closed on unknown files (bq7-002, bq6-003, rf7-001):** when the runner cannot read a PR's changed files (a `gh` error, a timeout, a file list it cannot trust, or GitHub not yet showing the pushed head), the PR counts as money: it gets the Fable seat or stays `in-progress` on the P4 hold. A PR over 300 files is read from the paginated files API instead of `gh pr diff`.
- **M10 at label time (bq7-005):** a money PR (by its files at the current head) gets `ready-to-merge` only after a clean review that filled the Fable seat saw that exact head (`state/<id>/fable-reviewed-sha`, on this item or another item on the same PR such as its `rev-fable-*` row), or with a dated owner decision. Otherwise it stays `in-progress` with a `P4/M10:` note.
- **Later gates:** when CI stops at the known red gate, the runner runs the later gates locally like CI. It passes the PR base (`BARK_COMMIT_SCOPE_BASE` and a pull_request event file) and runs on Node 22 and then on Node 24 (`/usr/local/lib/bark-node24/bin/node`, a copy of CI's Node 24 tool). A worktree with untracked files is refused, and so is a head that does not contain its PR base (CI tests the merge; bq4-003 (ii)). If the worktree's HEAD, tracked files or untracked files changed during the run, the result is discarded (bq4-003 (i)).
