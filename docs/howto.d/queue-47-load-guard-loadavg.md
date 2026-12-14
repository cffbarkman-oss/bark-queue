# Load guard v2 also holds Claude starts on the 5-minute load (queue-47)

Sources: T3, DECISIONS t302 (13 Dec 2026, under Charlie t228u). Code: `bqlib/scheduler.py` (`HOST_DEFAULTS`, `host_sample`,
`host_update`). Probes: `tests/test_host_guard_load.py`.

## What happened

On 13 Dec 2026, 21:40-21:43 CET, with 7 Claude lanes running, the load average was 34-39 on 16 vCPU (about 2.1-2.4 x nproc).
CPU pressure avg60 was about 66%, below the 85% Claude hold. Guard v2 decided only from CPU pressure (PSI) and CPU busy%, so it
never held a Claude start, and new items kept starting on an overloaded server. `host_sample()` already recorded `load1` and
`load5` but nothing read them. With v2 on, the old load-average check (`legacy_guard` in `bqlib/status.py`) is off.

## The rule now

The claude pool (haiku shares it) is also held while the 5-minute load average is above `load5_hold_per_cpu` x nproc. This is
an extra OR next to the PSI/busy hold, which is unchanged.

A held claude pool is released only when **both** of these are true:

- the 5-minute load is at or below `load5_release_per_cpu` x nproc, and
- the existing PSI/busy release is true (pressure avg10 at or below `claude_psi_release`, or busy at or below
  `claude_busy_release`).

| key (settings.host_guard)        | default | meaning                                                    |
|----------------------------------|---------|------------------------------------------------------------|
| `load5_hold_per_cpu`             | 1.5     | claude pool: hold above this x nproc (24.0 on 16 vCPU)      |
| `load5_release_per_cpu`          | 1.2     | claude pool: release at or below this x nproc (19.2 on 16)  |
| `opencode_load5_hold_per_cpu`    | null    | opencode pool: off by default (see below)                  |
| `opencode_load5_release_per_cpu` | null    | opencode pool: release line; null = same as its hold line   |

nproc is `os.cpu_count()`, recorded in the snapshot by `host_sample()`. The 5-minute figure is used, not the 1-minute figure
of the old guard, so short bursts of test processes do not flip it.

These are unchanged:

- A hold is still a throttle, not a stop: one start per pool every `trickle_minutes` (4) still passes.
- Memory below `mem_hard_mb` is still a hard stop.
- A flip is logged once (`host guard: claude starts held (load high: load5 32.0 on 16 CPUs ...)`). The wait reason has no
  numbers. It now reads "host busy (CPU, load, memory or disk pressure): ...", with the same `host busy` prefix, so the
  STATUS.md blocker summary still counts it as "host load throttle".
- No `load5` (getloadavg failed): exactly the old behaviour. If `load5` is there but PSI is not, the claude pool holds and
  releases on load alone. Before this change it was always released; it still is when both are missing.
- `host_guard.enabled=false`: no v2 throttle at all, and the old load-average guard comes back, as before.

**Opencode pool: not changed by default.** Its PSI/busy guard works exactly as before. To add the same load hold for opencode,
set `opencode_load5_hold_per_cpu` (and `opencode_load5_release_per_cpu`) in settings.host_guard.

The live `settings.json` is not changed. The new defaults apply after T3 deploys the merged code.

## Check it

`bqueue health` prints the live load and the guard flags, and lists the new keys under `guard settings:`.

## Undo

- Turn the load hold off but keep guard v2: set `"load5_hold_per_cpu": 1000, "load5_release_per_cpu": 1000` (or
  `"load5_hold_per_cpu": null`) in `settings.host_guard`.
- Turn guard v2 off completely (the old load-average guard comes back): `"host_guard": {"enabled": false}`.
