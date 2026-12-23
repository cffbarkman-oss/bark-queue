# Master Scaling Plan P0 (Charlie, 22 Dec 2026 03:11 CET): routing, effort caps, review overflow, auto rebind

Source: `BRE-2026-12-22-MASTER-SCALING-PLAN.md` (Bark Research & Engineering Intelligence), approved by Charlie on 22 Dec 2026 at
03:11 CET with $0 extra spend. This replaces the 19 Dec 2026 17:27 effort rule for Astra only: **Fable 5.2 stays capped at high**.

## Effort caps (`bqlib/settings.py`)

- `high_capped(model)`: Fable only. Fable never runs above high, whatever a boost, the last-day boost, CRITICAL areas or models.json say.
- `xhigh_capped(model, runner)`: Astra 6.3 (`gpt-6.3-astra`) and every codex run. xhigh is allowed; max, heavy, ultra and persistent run
  as xhigh; an empty or unknown value runs as high. Boosts never touch Astra.
- Claude routes whose own models.json effort is `xhigh` (`sonnet-xhigh`, `opus-xhigh`) get the runner's per-run xhigh grant
  (`run_effort`: reason `route <key>`). Ad-hoc `claude:<model>` rows are not routes and get nothing extra.

## Routing (`models.json`)

| Class | Route key | Implementer | Primary reviewer |
|---|---|---|---|
| C1 now (until OpenCode resumes Mon 28 Dec 01:00 CET; updated 22 Dec 15:09 CET) | `opus-medium` | Opus 5.6 (`opus`) medium | `astra-review` (Astra high) |
| C1 from 28 Dec | `easy` / `simple` | OpenCode `opencode-go/deepseek-v4.1-flash` (variant max) | `astra-review` |
| C2 | `sonnet` | Sonnet 5.6 high | `astra-review` |
| C3 | `sonnet-xhigh` | Sonnet 5.6 xhigh | `opus` (Opus 5.6 high) |
| C4 | `opus` | Opus 5.6 high | `opus-xhigh` |
| C5 | `money-astra` | Astra xhigh | `fable` (high) |
| C6 | `money-astra-c6` | Astra xhigh | `opus-xhigh` + the mandatory Fable seat (dual) |

`opus` and `sonnet` are Claude Code aliases; from Claude Code 2.1.354 they resolve to Opus 5.6 and Sonnet 5.6.
On 28 Dec nothing has to change in code: rows written as `easy`/`simple` run on OpenCode once `state/pause-opencode` expires;
rows written as `opus-medium` (or legacy `sonnet-medium`) stay on Claude. T3 writes new C1 rows as `easy` from then on. (`sonnet-medium` stays defined in `models.json` for backward compatibility with in-flight/historical rows.)

## ChatGPT Pro 100 guardrail (`codex_review_overflow`)

While `state/codex-usage.json` says the Pro 100 week is at 80% or more with more than 24 h to its reset (a reading at most 36 h
old), or while the codex pool is paused, or when the item's worktree is outside the bark-agent sandbox, a reviewer on route
`astra-review` (the C1/C2 primary review) becomes `opus-xhigh` (Opus 5.6 xhigh). C5/C6 rows are never moved, so the last 20% stays
for C5/C6 xhigh. Record a reading with `bqueue codex-usage <pct> --resets <ISO time with offset>`; `bqueue codex-usage` prints
the last one. Codex prints no weekly figure in `codex exec --json`, so T3 records it (telemetry routine) until a reader exists.

## Auto rebind

`bqueue rebind --all [--apply] [--skip-tried] [--by who]` runs the queue-40 rebind on every done/done-blocked row whose note is the
label step's "new commits since the last review" note (no owner hold). Every queue-40 check still runs; a refusal changes nothing.
`--skip-tried` skips a row already refused on the same note (the note names the PR head, so a new head is tried again). T3's
merge loop runs `bqueue rebind --all --apply --skip-tried --done-only --by auto-rebind` every 10 minutes.

## Carried live hand fixes (live equals main)

- `bqlib/settings.py`: the seed-words secret pattern ignores word runs with short or common English words (false positives).
- `bqlib/github.py`: a codex unit gets its own private `/tmp` (TemporaryFileSystem) instead of the item tmp bind.
- `hooks/main-watch.sh`: Fix A (Charlie-approved 21 Dec 2026 03:03 CET workflow plan): registers-stale is never MAIN-RED in live operation unless REGSTALE_MAX_S is set.
- Review of this PR (fresh Opus session): BIP39 words removed from the seed-words skip list, C6 route always gets the Fable seat, auto rebind runs `--done-only`, `codex-usage` requires an offset.
