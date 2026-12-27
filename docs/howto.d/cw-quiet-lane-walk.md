# cw-quiet-lane-walk: no worktree walk while the agent uses CPU

The inactivity guard (`wait_agent_process`, bqlib/agents.py) looks at each agent every 15 seconds.
Once an agent had printed nothing for 60 seconds, each look walked its whole worktree for the newest file time.
Then it read the agent's CPU time. When that had grown, the clock was set to now and the result of the walk was thrown away.

Now CPU is read first, and the walk runs only when CPU did not move (less than 50 ms since the last progress).

## Invariants

1. One CPU source per run: a sandboxed run reads only systemd, any other run only its /proc process group.
2. An uncertain CPU reading counts as progress: a failed or incomplete reading, the first reading after one, a counter that went back, or a change in the processes of the group.
3. Measured CPU growth of CPU_PROGRESS_NSEC or more counts as progress; smaller growth adds up within the one source.
4. A process that has already exited is reported with its own exit status, never as a timeout.
5. Before an inactivity stop every progress signal is read again: worktree, transcripts, then CPU, then output.
6. An agent that is idle on reliable readings is still stopped, and the wall-clock limit still holds.

So a doubt about CPU keeps the agent running. If its CPU cannot be read at all, only the wall-clock limit (`agent_timeout_min`) ends it.
`tests/test_quiet_lane_walk.py` checks each invariant and compares the loop with the one before this change on scripted ticks.

The guard of the local later gates (bqlib/models.py) reads no CPU time and is unchanged.

Rollback: revert the PR. There is no setting.
