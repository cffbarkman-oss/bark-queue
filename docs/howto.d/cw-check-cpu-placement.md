# CPU priority and placement of agent and check units (25 Dec 2026)

- **Priority.** Box units (`bqs-*`, `bqv-*`) always run with `CPUWeight=25`, `Nice=10` and IO priority 6. The same keys in `agent_user.extra_properties` now apply to agent units (`bqa-*`) only. Before, they came later in the `systemd-run` command and systemd takes the last value, so with `CPUWeight=100` and `Nice=5` in the settings a check had the same priority as an agent. Every other extra property still applies to both.
- **Placement.** `agent_cpus` is still the number of CPUs per unit. The window is now the one the fewest running units share. The runner asks systemd for the pinned `bqa-`, `bqs-` and `bqv-` units before each start (one read-only call). Before, the window came from a hash of the item id alone.
- An id asked again within 30 minutes keeps its window. When systemd does not answer, the old hash decides.
- Undo: revert the change. No setting or state is involved.
