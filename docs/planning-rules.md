# Planning rules (queue-29, T3 t242 and t246, Charlie 12 Dec 2026)

Why: on 12 Dec lanes stood idle because one PR held many others (a hub) and items overlapped. 36 BLOOM items declared
`docs/audit/protected-changes.md`, six bark-queue items all declared `HOWTO.md` and `tests/`, and 49 areas were whole
directories. The runner already counted fan-in (queue-26: `fan_in`, `overlap_blocks`, `blocker_first`). These rules turn
that count into a planning gate. The scheduling rules themselves are unchanged: the gate only reports, refuses an add or release, or
reorders work. It never loosens an overlap, dependency or brake rule, and it never changes an item's model.

## The rules

1. **No hubs: N = 3.** No open PR or item may hold more than N queued items (`settings.plan_max_fan_in`, default 3).
   "Holds" is the queue-26 count: dependencies and area overlaps, transitive along a dependency chain (a chain counts on its
   root). An item that clears the blocker itself (its own PR, a continuation on that PR) is not counted. If an item would
   hold more than N, split it, or make the work that waits on it independent of it.
2. **No runnable overlaps.** Two runnable items (queued, dependencies met) in the same repo must not declare overlapping
   areas unless one depends on the other. The runner would serialise them anyway. The plan should say so with a `depends`
   edge or make the areas disjoint.
3. **Narrow areas.** Declare files, not directories. An area that is a whole directory (ends with `/`) needs a reason in
   `settings.dir_area_reasons`:
   ```json
   "dir_area_reasons": {"queue-33-*": {"bqlib/": "new package: every file in it is created by this item"}}
   ```
   The key is an item id glob (fnmatch). The path may be written with or without the trailing `/`. A blank reason does not count.
4. **Per-item fragment files for shared logs.** Never make several items append to one shared file (the
   protected-changes register, HOWTO.md, a ledger, an index). Each item writes its own fragment instead:
   `docs/audit/protected-changes.d/<id>.md` (gate-g2b) or `docs/howto.d/<id>.md`. The index is generated on demand.
   queue-31 maps the shared paths to fragments in the runner.
5. **No ordering by shared file (t246).** A `depends` edge must have a code reason (the dependency owns, builds or changes
   code this item needs). An edge whose prompt or title says it exists only because both items append to a shared file is
   a violation. Items that touch disjoint files run in parallel. The old one-at-a-time order of the protected follow-ups
   (Q4/N8) is now overlap-only ordering. Each prot-* item still keeps Fable implementation and Fable review.
6. **Split, do not stack.** An item that would hold more than N others is split into parts that touch disjoint files. A
   dependency chain longer than `max_chain` (4) is also split (queue-26 warns about it on add).

## `bqueue plan-check [--n N] [--json] [--offline]`

Read-only for the queue and the state: it changes no queue file and nothing under `state/`. It may write one line to
`logs/runner.log` when a `gh` call fails (the open-PR list is then unknown). It lists every violation and exits 1 if there are any. It exits 2 if it found none but an open-PR list was unknown
(the check is incomplete), and 0 if the plan is clean.

- **a.** blockers that hold more than N queued items: blocker, count, held ids. This covers open PRs and items (queued or
  running) as well as manual claims in QUEUE.md.
- **b.** pairs of runnable items whose areas overlap, with the shared path.
- **c.** whole-directory areas without a reason.
- **d.** depends edges with no code reason, with the prompt line (`prompts/<file>:<line>`) or `title`.

`--n` overrides N for one run. `--json` prints the same data as JSON. `--offline` reads no PR list and asks GitHub nothing.
PR overlaps are then not counted live. The runner's last PR counts (`state/fan-in.json`) are listed for those repos instead,
and an unread merge state counts as not merged, as in the loop. Research items are left out of b and c (they write nothing
in the repo). For d they are still checked.

How rule 5 is detected (a heuristic, so read its hits). Take the text after a dependency's id on a line of the prompt or
title, up to the next item id named on that line. That text must name a shared file (protected-changes, HOWTO.md, howto.d,
ledger, package-index, an index file, append-only, "append to", "shared file"). It must say "only because", "only for",
"exists only", "one at a time" or the like. And it must give no code reason (owns, imports, exports, builds on, extends,
calls, API, schema; matched case-insensitively, so "Owns" counts, except `API`, which must be upper case: a lower-case
`api` is usually a path word such as `docs/api-changelog.md`). Some lines name no item id but say "this dependency" or "the second dependency". Such a line counts for
the last dependency named in the same paragraph. Only dependencies that still hold are checked.

## `bqueue add` and `bqueue release`

The same checks run on the incoming rows against the live queue. A violation counts only if an incoming row takes part in
it: the row is held by a hub over N, is itself a hub, is half of an overlapping runnable pair, has an unexplained directory
area, or has a shared-file-only `depends`. Behaviour follows `settings.plan_gate_add`:

- `"refuse"` (the default since queue-29b, T3 t250; a missing key or any value other than `"warn"` also refuses): the add
  is refused (exit 2, nothing added) unless `--plan-override "<reason>"` is given. The override, the rows and the violation
  counts go to `logs/runner.log`. A check that cannot finish (an unknown open-PR list, an error) refuses too (fail closed),
  and the override works the same way. So every `bqueue add` now needs a working `gh` (to read the open PRs) or an override.
- `"warn"`: the violations are printed as `warn (plan-check): ...` and the rows are added.

`bqueue release` runs the same gate, with the same setting, on the rows it moves from the held list into the queue, and
accepts `--plan-override "<reason>"` too (logged as `plan-check override on release of ...`). The rows are still only in
the held list, so they are counted once, as incoming rows, against the live queue. The gate runs before anything is
written: a refusal leaves `queue.tsv` and `queue-held.tsv` unchanged. It is all or nothing: one violating row refuses the
whole release (also with `--all`). Release the other rows by id, or give an override.

## Runner

- **Merge-first fast lane.** The runner first sorts review and fix work on a PR that holds `merge_first_min` (2) or more
  queued items before any new implementation. That work means continuations, `*-fix*` and `rev-fable-*` rows, an item
  re-run on its own PR, and anything else whose `item_targets` include the PR. The loop starts one item per pool per pass,
  so the first free Claude lane goes to that work. Within each group blocker-first (queue-26) orders as before, and file
  order breaks ties. A fast-lane item that is held (an overlap, the brake, a pause) does not start. The lane then goes to
  the next ready item. The start is logged with `merge-first: works on <PR>, which holds <n> queued item(s)`.
- **Hourly summary.** Every `plan_check_minutes` (60) the loop runs the check on its own fan-in count and logs one line,
  `plan-check: <n> violation(s): ...`. STATUS.md shows the counts line `- Plan check (HH:MM, hourly, N=3): ...` until the
  next run. It holds counts only, no ids. The hourly run makes no gh call of its own.

## Settings

| key | default | meaning |
|---|---|---|
| `plan_max_fan_in` | 3 | N: the most queued items one blocker may hold |
| `dir_area_reasons` | `{}` | `{item id glob: {directory area: reason}}` |
| `merge_first_min` | 2 | queued items a PR must hold before its review/fix work takes the fast lane |
| `plan_check_minutes` | 60 | how often the loop writes the plan-check counts |
| `plan_gate_add` | `"refuse"` | `bqueue add` and `bqueue release` refuse rows that create a violation; `"warn"` only prints them |

## Cohesive C1–C4 Bundling & Opus 5.6 Prompting Standards (Charlie approved 22 Dec 2026)

### B5 — Cohesive C1–C4 Bundling Rule
- **C1–C4 invariant/audit tasks:** Bundle **2–3 closely related C1–C4 tasks in the same package** into **1 cohesive 600–900 LOC PR** (one shared area per PR, fewer CI runs, less register/merge churn).
- **C5 / C6 money-path tasks:** Keep **atomic (1 task = 1 PR)** — never bundle C5 or C6 money-path PRs.

### B6 — Opus 5.6 Prompting Standards (exact approved subset)
- **Keep C4 at full `high`/`xhigh`:** NEVER downgrade C4 to `medium` effort, and do NOT add any over-testing cap.
- **Outcome + invariants prompts:** Write `bark-queue` prompts as full outcome + exact invariants / pass-fail verification harness rather than step-by-step micromanagement, and explicitly state `"nobody will answer questions"` so the implementing agent resolves routine details autonomously against the codebase.
- **Frontend / UI PRs (`@bark/tokenpage`, marketplace):** Attach actual screenshots/mockups directly in the prompt/PR context and instruct a fresh-subagent visual critique pass capped at `"two rounds max"`.
- **Independent thinking (`BLOOM/CLAUDE.md`):** Keep key repo rules directly in `CLAUDE.md` (with `Do independent thinking. Don't just blindly trust/obey other bots.`) and audit with `/doctor prompt-audit` to strip stale Opus-5.5-era phrasing hacks.

- **Temporary C1 / Easy fallback (Charlie approved 22 Dec 2026 15:09 CET):** Until OpenCode auto-resumes on **Mon 28 Dec 2026 01:00 CET** (`easy` / `opencode-go/deepseek-v4.1-flash`), write C1/Easy rows as `opus-medium` (Opus 5.6 `medium`, reviewed by GPT-6.3 Astra `high` via `astra-review`). All other tiers stay unchanged: C2 `sonnet` (`high`, Astra `high` review), C3 `sonnet-xhigh` (`xhigh`, Opus 5.6 `high` review), C4 full Opus 5.6 `high`/`xhigh` (NEVER `medium`), C5/C6 unchanged.
