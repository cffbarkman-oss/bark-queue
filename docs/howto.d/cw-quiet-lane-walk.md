# cw-quiet-lane-walk: no worktree walk while the agent uses CPU

The inactivity guard (`wait_agent_process`, bqlib/agents.py) looks at each agent every 15 seconds.
Once an agent had printed nothing for 60 seconds, each look walked its whole worktree for the newest file time.
Then it read the agent's CPU time. When that had grown, the clock was set to now and the result of the walk was thrown away.

Now CPU is read first, and the walk runs only when CPU did not grow (less than 50 ms since the last growth).

The kill decision is the same. An agent is still stopped (rc 124) only after `agent_inactivity_min` with no output,
no worktree write, no transcript write and no CPU growth. `tests/test_quiet_lane_walk.py` runs the loop from before this change
and the new one on the same scripted ticks and compares the outcome.

The guard of the local later gates (bqlib/models.py) reads no CPU time and is unchanged.

Rollback: revert the PR. There is no setting.

CPU is rechecked right after every worktree walk, so an agent that resumed CPU work during the walk is credited.

CPU growth is counted per process. When systemd's CPUUsageNSec is not available, the /proc reading covers only the
processes alive now, so a child that exits would lower the sum and hide later growth. Each process (pid and start time)
now adds only its own growth, and a process first seen later adds its CPU only if it started after the previous scan.
Once systemd answers, it is the only source, because the launcher's process group is not the sandbox service. A failed
systemd reading adds nothing, and the next one counts all growth since the last.

Before an inactivity stop, output, CPU, the worktree and transcripts are read once more, since sampling can be slow.
