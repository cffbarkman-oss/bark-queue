# P0 zero-silent-stall (22–23 Dec 2026)

This note is newer than the HOWTO.md lines it names.

- Restart the runner with `bqueue drain-restart [--max-wait-min 45] [--reason "..."] [--wait]`. The sentinel is `state/drain-restart`. Never touch `STOP` for a restart, and never use an ad-hoc `/tmp/*drain-restart*.sh` script.
- `bqueue stop [--reason "..."] [--ttl-min N]` writes JSON into `STOP`. Legacy `touch STOP` still holds starts. A TTL STOP expires by itself. A STOP without TTL older than `stop_alert_minutes` (default 30) raises a watchdog P0 alert.
- `bqueue watchdog` push-alerts on a stale heartbeat, a stale `state/stall-alert`, ZERO-LANES-ACTIVE, and a long non-TTL STOP. Configure `alert_cmd` and/or `alert_webhook` only in the live `settings.json` (no secrets in git). Every alert is also appended to `state/alerts.jsonl`.
- Cold restart reads bulk `gh pr list` for open PRs before any per-PR `gh pr view` of historical terminal PRs, so poll 1 does not fail closed with `open-PR list for BLOOM unknown` after the gh budget is spent.
