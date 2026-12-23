# Claude Cloud implement-only overflow (BRE-2026-12-23)

`claude_cloud.enabled` is **false** by default. While it is omitted or not exactly `true`, the runner starts no cloud
session and live behaviour is unchanged. Code: `bqlib/claude_cloud.py`. Turn it on only after the `claude.ai/code`
environment is connected and smoke-tested.

## What runs where

`bark-queue` on Netcup stays the only scheduler, lock, gatekeeper, reviewer and PR publisher. A cloud item occupies
`running[id]` for its whole life, so `overlap.py` still blocks any overlapping local or cloud item.

Cloud runs the **implement** phase only, and only as overflow: local Claude lanes are full, or `host_guard` is holding
local starts. Eligible rows are Claude-runner C2/C3/C4 items with scoped package areas, a remote base, and no
protected / P4 / money-path / research flags.

Cloud VMs never open a PR (`gh pr` is blocked by Anthropic's GitHub proxy). The cloud prompt forbids PR creation and
requires the commit trailer `Bark-Cloud-Done: implement`. Netcup polls `git ls-remote origin refs/heads/<branch>` until
that trailer appears (or `quiesce_seconds` after the last push) or `timeout_min` (default 45) expires. On timeout the
runner sends a best-effort stop follow-up and falls back to local implement.

After the cloud branch is fetched, Netcup runs the existing gates unchanged: areas / allowed-files scope,
`check-protected.mjs`, `run_pre_review_gate`, PR creation, a fresh local `opus-xhigh` `second_review`, CI and
`auto_merge`.

## Model pin (Opus only)

Every cloud launch passes `--model opus` and sets `ANTHROPIC_MODEL=opus`. Effort is `high` or `xhigh` from the item.
Cloud never defaults to or launches Sonnet.

## settings.claude_cloud

```json
"claude_cloud": {
  "enabled": false,
  "overflow_only": true,
  "max_slots": 4,
  "poll_seconds": 30,
  "timeout_min": 45,
  "quiesce_seconds": 90,
  "pools": ["pool1"],
  "environment_id": "",
  "allowed_classes": ["C2", "C3", "C4"],
  "deny_protected": true,
  "deny_kinds": ["research"],
  "fallback_to_local_on_timeout": true
}
```

`enabled` must be exactly `true`. `max_slots` is re-read every loop. Cloud lanes count toward the pool's `pool_lanes`
quota (`local + cloud <= pool_lanes`) and have their own `max_slots` cap. Cloud starts bypass `host_guard`.

Launch (from the item worktree, pool `CLAUDE_CONFIG_DIR` when the pool has one):

`claude --cloud --model opus --effort <high|xhigh> [--environment <id>] "<wrapped prompt>"`

Follow-up / timeout stop: `claude -p "<msg>" --cloud <session_id> --output-format json`.
