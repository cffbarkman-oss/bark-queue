# bqueue modules (queue-33)

Source: T3 t245 (12 Dec 2026). `bqueue.py` was one file of about 4,800 lines that every runner item declared, so runner items
ran one after another. It is now a thin entry point; the code is in the package `bqlib/`, one module per concern. The move
changed no function body, output text, log line, state file or settings key.

**Rule: a new runner item declares the module files it touches (for example `bqlib/agents.py,bqlib/models.py`), not
`bqueue.py`.** Two items that touch different modules can then run in parallel. An item that changes how modules fit
together (a new module, the layer order, `bqueue.py` itself) declares `bqueue.py,bqlib/`.

Runner items declare `bqlib/<module>.py`; `bqlib/` is money-routed like `bqueue.py` (`MONEY_RE` in `bqlib/models.py`: Argon plus
Opus review for OpenCode items, the extra Opus for Haiku items; queue-33b, T3 t268).

| Module | Concern | Main functions |
|---|---|---|
| `common.py` | Paths under the queue home, queue columns, terminal states, flags every module shares | `P`, `HOME`, `DRY`, `COLS`, `TERMINAL`, `now_s`, `_IS_RUNNER`, `drain_requested` |
| `settings.py` | `SETTINGS`, `REPOS`, `MODELS`, config loading, boost and pace readers; `log()` and the secret-shape scrub it applies | `load_json`, `reload_settings` (also reloads `models.json` and `repos.json` in place), `boost_until`, `pace_cfg`, `pace_state`, `pace_lanes`, `log`, `rotate_log`, `scrub`, `ss_scan`, `ss_redact_doc`, `ss_scan_file` |
| `state.py` | `state/<id>` reads and writes, the pause file, report paths, the runner lock, an item's secret markers | `sget`, `state_reads_cached`, `sset`, `sdel`, `status`, `pause_until`, `set_pause`, `parse_reset`, `report_path`, `acquire_runner_lock`, `secret_sweep`, `secret_gate`, `fix_rounds_used` |
| `tsv.py` | `queue.tsv` and `queue-held.tsv` parsing, the QUEUE.md and areas mirrors, gate-11 subjects, row writing, retry | `parse_tsv`, `areas_of`, `deps_of`, `kind_of`, `sync_md`, `write_areas_file`, `bloom_subject_plan`, `rewrite_subjects`, `find_prompt`, `write_rows`, `retry_item` |
| `github.py` | gh and git wrappers, the bark-agent process wrappers, PR, label and CI reads, reruns, CI policy state, MAIN-RED | `sh`, `git`, `is_dirty`, `sandbox_cmd`, `agent_git_cmd`, `open_prs`, `pr_info`, `pr_changed_files`, `pr_comment`, `post_agent_text`, `ensure_merge_labels`, `rerun_failed_once`, `cancel_superseded`, `later_gates_cmd`, `ci_mode`, `ci_full_gate`, `ci_withdraw_before_push`, `main_red_tick` |
| `build_cache.py` | The opt-in, root-owned build cache of the setup and gate units (PR-BQ-B): golden `node_modules`, npm cache, `dist/` seeds | `bc_cfg`, `bc_plan`, `BcPlan`, `bc_refresh`, `bc_build_golden`, `bc_build_seed`, `bc_path_fault`, `bc_seed_fits` |
| `overlap.py` | Areas, overlap, fan-in, blocker-first and the planning gate (queue-29) | `area_overlap`, `any_overlap`, `overlap_blocks`, `dep_blocks`, `fan_in`, `blocker_first`, `admission_warnings`, `chain_warnings`, `plan_check`, `plan_table`, `plan_gate`, `merge_first` |
| `models.py` | Model resolution, routing, money items, reviewers, fable pacing, effort; and the merge-signal cycle | `resolve_model`, `item_provider`, `wait_pause`, `money_item`, `p4_money_areas`, `reviewers_for`, `review_order`, `fable_pace_mode`, `run_effort`, `setstatus`, `sync_merge_label`, `ci_policy_gate`, `ci_unexpected_failures`, `verify_later_gates`, `stale_base_gate` (queue-39), `wants_full_ci`, `open_pr`, `validate_rows` |
| `refill.py` | `bqueue add` row checks and append, and the auto-refill (queue-61) | `add_check`, `append_rows`, `refill_cfg`, `refill_plan`, `refill_refusal`, `refill_gate`, `refill_tick`, `refill_report` |
| `mainred.py` | The diagnosis row when BLOOM main stays red (queue-64): the red's age from main-watch.log, the row and its prompt, once per red sha | `diag_cfg`, `watch_time`, `red_since`, `diag_prompt`, `diag_line`, `diag_first`, `main_red_autodiagnose_tick`, `diag_status_note` |
| `claude_cloud.py` | Claude Cloud implement-only overflow (BRE-2026-12-23): eligibility, launch, git poll, lease timeout and local fallback. Off unless `claude_cloud.enabled` is true | `cloud_cfg` (settings), `cloud_eligible`, `wrap_cloud_prompt`, `cloud_launch_cmd`, `run_cloud_implement`, `poll_cloud_completion`, `send_cloud_followup` |
| `agents.py` | Building and running implement, review, fix and research agent calls: prompts, worktrees, permissions, costs, the trunk baseline | `run_item`, `run_research`, `run_agent`, `run_cmd`, `agent_cmd`, `claude_perms`, `install_opencode_config`, `build_prompts`, `prepare_wt`, `push`, `log_cost`, `write_effort_grant`, `trunk_baseline_tick` |
| `scheduler.py` | Lane accounting, the load guard, usage pacing, brake and wait reasons, the start-first order, the stall check, worktree pruning, STOP/drain-restart metadata and push alerts | `start_first_rank`, `item_reason`, `global_reason`, `brake_counts`, `host_sample`, `host_hold_reason`, `host_starts_held`, `load_per_cpu`, `pace_tick`, `pace_apply`, `read_usage`, `fan_in_track`, `check_stall`, `emit_alert`, `requeue_interrupted`, `prune_worktrees` |
| `auto_merge.py` | Opt-in fail-closed auto-merge and merge-main review-binding carry (PR-BQ-C) | `am_cfg`, `am_decide`, `am_evaluate`, `am_tick`, `am_rebind_tick`, `am_check_report`, `am_status_line`, `am_merge` |
| `status.py` | STATUS.md, status notes, the cost and CI-load reports, and the run loop | `render_status`, `status_note`, `ready_items`, `host_line`, `fan_in_status_lines`, `ci_load_report`, `read_costs`, `run_loop`, `_loop_once`, `drain_complete_restart` |
| `cli.py` | argparse and the `cmd_*` functions | `main`, `cmd_add`, `cmd_release`, `cmd_status`, `cmd_plan_check`, `cmd_retry`, `cmd_labels`, `cmd_ci_load`, `cmd_pace`, `cmd_watchdog`, `cmd_cache_refresh`, `cmd_auto_merge_check`, `cmd_stop`, `cmd_drain_restart` |

## Layers

Imports point downward only, in this order: `common`, `settings`, `state`, `tsv`, `github`, `build_cache`, `overlap`, `models`, `refill`,
`mainred`, `claude_cloud`, `agents`, `scheduler`, `auto_merge`, `status`, `cli` (`bqlib/__init__.py` `ORDER`). A module imports names from the modules before it, never from a
later one and never inside a function; `tests/test_modules.py` checks this. Where a function's concern sits below a function it
calls, the function sits at the lowest layer that can hold it:

- `log()` reads `SETTINGS` (log rotation) and scrubs every line, so `log`, `rotate_log` and the secret-shape scanner are in
  `settings.py`. The markers and gates of an item's secret scan (`secret_mark`, `secret_gate`) are in `state.py`.
- `setstatus`, `sync_merge_label`, `ci_policy_gate`, `ci_unexpected_failures`, `verify_later_gates` and
  `secret_block_if_hit` call each other (one cycle), and the label decision needs `money_item` and the Fable seat. They are in
  `models.py`, below every caller that sets a status.
- `wants_full_ci`, `full_ci_item` and `open_pr` (full-ci at creation) need the money classification: `models.py`.
  `validate_rows` (`bqueue add`) needs `resolve_model`: `models.py`.
- queue-61: the auto-refill runs at the end of `supply_low_tick`.
  It adds rows the way `bqueue add` does.
  So the checks and the append of `cmd_add` moved down.
  They are `add_check` and `append_rows` in `refill.py`.
  `refill.py` sits right after `models.py`.
  It reads `validate_rows` and the money lists there.
- queue-64: the main-red diagnosis row goes through that add path.
  So `mainred.py` sits right after `refill.py`, below `scheduler.py` and `status.py`.
  `status.py` calls its tick right after `main_red_tick`, and `scheduler.py` sorts its rows first.
- queue-39: the trial merge with main (`stale_base_gate`) is part of the label decision, so it lives in `models.py` too.
  It must not start while the load guard holds starts, and that guard is in `scheduler.py`, a later layer.
  So `models.py` holds a slot, `SB_HOLD`, and `scheduler.py` fills it with `host_starts_held` when it is loaded.
  No import points upward. A process that never loads `scheduler.py` leaves the slot empty, and the check then just waits.
  The code stays in `models.py`, not in a new `bqlib/stale_base.py`: a new module changes `ORDER` in `bqlib/__init__.py`.
- The run loop (`run_loop`, `_loop_once`) ends each pass by rendering STATUS.md, so it is in `status.py`; everything it
  decides with (lanes, load guard, pacing, wait reasons) is in `scheduler.py`.
- PR-BQ-C: auto-merge needs `stale_base_gate` and `rebind` (`models.py`) and `emit_alert` (`scheduler.py`), so
  `auto_merge.py` sits after `scheduler.py` and before `status.py`. The run loop calls its ticks; STATUS.md reads its line.
- `wait_pause` needs the item's provider: `models.py`; the pause file itself is in `state.py`. P1: `wait_pause` also reads `drain_requested()` from `common.py` so a drain-restart yields without importing `scheduler.py`.
- The bark-agent process wrappers (`sandbox_cmd`, `stop_unit`, `kill_group`) are next to `sh` in `github.py`, because the
  CI later-gates run uses them.
- The trunk baseline (`tb_*`) is in `agents.py`: `build_prompts` reads its configuration.
- Claude Cloud overflow (`claude_cloud.py`) sits after `models` and before `agents`: eligibility needs the model/P4 classifiers,
  and `_run_item` calls `run_cloud_implement` for a row the scheduler marked `execution-backend=cloud`. Cloud never opens a PR;
  after the branch is fetched, the existing local gates run unchanged.

## The entry point

`bqueue.py` imports `bqlib` and calls `bqlib.cli.main`; the `bqueue` wrapper is unchanged. Every name of `bqlib` still reads
and writes through the `bqueue` module as it did in the one file: `bqueue.sh = fake` rebinds `sh` in every `bqlib` module that
uses it, and `bqueue.sh` reads the current binding. Each load of `bqueue.py` gets fresh `bqlib` modules, as each load of the
one file got fresh globals. The tests patch these names this way and run unchanged.
