# queue-36: an answer that quotes a rate limit is not a usage limit

Finding: rev-bq-08 rn1-003 (`reports/2026-12-10/rev-bq-08-pr1-after-pr3.md` line 86). Code: `bqlib/models.py`
(`is_limit_error`, `CLI_LIMIT_START_RE`, `output_tokens_zero`), `bqlib/state.py` (`parse_reset`, `reset_zone`, `report_written`),
`bqlib/agents.py` (`_run_agent` passes `report_written`, `run_research` uses the same report rule). Probes:
`python3 -I tests/test_limit_misread.py`. These bqlib files replace `bqueue.py` in this row's areas (queue-33).

## When a successful run counts as a usage limit

A run that finished (`is_error` false, rc 0) used to count as a limit whenever its whole answer was under 400 characters
and matched `STRICT_LIMIT_RE`. A research or review item about RPC or venue limits could then pause the Claude pool.

| Successful run | Before | Now |
|---|---|---|
| "Jupiter's free-tier rate limit resets at 00:00 UTC" (output tokens > 0) | limit; pool paused until local 00:00 | answer |
| "You have hit your secondary rate limit" | limit; paused 30 min | answer |
| "rate_limit_error (429)" | limit; paused 30 min | answer |
| The CLI's own message ("You've hit your session limit · resets 1am (...)") | limit | limit |
| Any short limit text with `usage.output_tokens` exactly 0 | limit | limit |
| A research run that wrote its report (plain file, over 200 bytes, written during this run) | could be a limit | never a limit |

- The CLI message must start the answer, and it needs the CLI's separator (`·`, `∙`, `•` or `|`) followed by "resets" or
  an epoch. The older "Claude usage limit reached. Your limit will reset ..." sentence also counts. A quoted or embedded copy
  is an answer.
- A missing `usage` does not count as zero. Nor does an `output_tokens` that is anything but the integer 0.
- A report left over from an earlier run (older than the run's start) does not hide a real limit.
- Failed runs keep every rule from before. Structured `rate_limit` / `usage_limit` signals and `"status": 429` still count.
  `overloaded_error` is still a retry, not a limit.

## Reset times with an explicit zone

`parse_reset` now honours a UTC, GMT or Z suffix, bare or in parentheses, with an optional offset (`UTC+2`, `GMT-05:00`,
at most 14 h). "resets at 00:00 UTC" is the next 00:00 UTC, never 00:00 local time. A UTC form it cannot read (`UTC+99`,
`UTCfoo`) gives None, so the runner waits its 30-minute default. No zone still means local time, as before. A zone name
in parentheses that the zone database does not know falls back to local time, also as before.

## Unverified

- The exact wordings the Claude CLI prints for a limit. The patterns come from messages seen on this host and the
  rev-bq-02/03 probes. If the CLI changes them, the zero-output-token rule still catches a real limit. That holds only if
  the CLI reports `usage.output_tokens` as 0 for such a run. If it reports neither, the run ends as a normal
  answer, with no retry. Then look for a short limit text in `logs/<id>/<tag>.json` and queue the row again.

## For T3

Nothing to change in the live settings. After the merge, a research row about rate limits that ends with a short
answer no longer logs "usage-limit error" in `logs/runner.log`. It leaves `state/pause-until*` alone.
