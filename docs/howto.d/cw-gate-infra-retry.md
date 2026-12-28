# Local pre-review gate: errors of the machine (25 Dec 2026)

- When a gate step could not run, the runner runs the whole gate once more. If it still cannot run, the item is `failed` with the note `local pre-review gate could not run (<step>: <reason>), twice; no fix agent started`. Fix the cause, then `bqueue retry <id>`.
- This counts as "could not run": the command did not start, a step timeout, an exhausted time budget, output that is only an `env:` or `sudo:` error, `secret-scan: could not complete repository or allowlist read` on a branch that changes neither `scripts/` nor the scan lists, and a typecheck whose only errors are `TS5033 ... EACCES`.
- Everything else is a real failure and starts the fix round as before. So is a `scoped-tests` step that times out twice, because the change itself may hang.
- A gate that could not run is never counted as passed.
