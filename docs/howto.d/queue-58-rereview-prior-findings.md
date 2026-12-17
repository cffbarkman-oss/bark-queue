# Prior round context for re-reviews (queue-58)

Source: T3 audit of 16 Dec 2026 (item `queue-58-rereview-prior-findings`).
Code: `prior_round_note` in `bqlib/agents.py` and its helpers (`prior_review_files`, `prior_round_sha`, `prior_read`,
`prior_findings`, `prior_rows`, `prior_block`, `prior_fit`, `prior_cut`, `prior_section`); the review loop of `_run_item`
calls it once per round. Switch: `rereview_prior` in `settings.json`. Probes: `tests/test_rereview_prior.py`.

## Why

Every review round was a fresh review that never saw what the round before it had found. Items such as
exec-aud006-consent-mandatory took 6 review rounds and 564 minutes, because each round raised new findings instead of first
confirming that the old ones were fixed. Reviews were 53% of that day's model spend.

## What the reviewer gets

From review round 1 on, the reviewer prompt ends with a `# PRIOR ROUND (review round N-1)` section, which comes after the
item prompt and has three parts:

1. **The delta.** The commit round N-1 reviewed, and the command `git diff <sha>..HEAD` that shows what changed since then.
   When HEAD is still that commit, the section says so. Without a commit that git can name (a dirty head, no record), there
   is no delta command.
2. **Two steps, in this order.** First, a `## Prior round` section at the top of the review: for each prior finding,
   fixed, not fixed, or not a defect after all, with the evidence. Then the whole PR diff, `git diff origin/<base>...HEAD`,
   exactly as before. The delta command is a pointer, never a limit. A prior finding that is still open at HEAD is a finding
   of this round too, under the same rules.
3. **The findings.** One block per reviewer of round N-1: a heading with its verdict counts, the review file it comes from,
   and its blocking and high findings, quoted line by line.

## Where the findings come from

- **Files:** while the item runs, the round's verdict record (`state/<id>/review-verdicts.json`) names the review file of
  each of its reviewers. Without a record (an item queued again after it ended), the runner takes the newest run of each
  reviewer's file: `reviews/<id>.round<N-1>.md` for reviewer 1, `.r2.md` for reviewer 2, then `.run2.md`, `.run3.md` and so
  on. A record whose file is gone gives nothing, so an older run's review is never taken for this run's.
- **The findings part:** it starts at the review's first heading that begins with "Findings" (`## Findings`,
  `### **Findings** (fixable inside the areas)`). It ends at the next heading of the same or a higher level, or at the
  verdict line (`REVIEW ...`). Headings inside code fences do not count. A review with no such heading gives its tables with
  a `severity` column. A review with neither gives its whole text, unless its verdict is clean.
- **Rows left out:** rows rated nit, low, info, note or none are left out, but only when the rows kept still number at
  least the larger of the review's `blocking` and `residual-high` counts. Some real reviews rate a counted finding "low";
  such a review keeps every row. A label that names blocking or high always stays (`low (blocking)`). So does `medium`,
  which some reviews count as residual-high.
- **The cap:** quoted findings take at most 6000 characters (`PRIOR_CAP`). That is for all reviewers together: each gets an
  equal share, and a short block leaves what it does not use to the longer ones. A block over its share is cut at a line
  end or at a space, never inside a word. A note on that same line names the file that holds the rest.
- **Safety:** before they are quoted, the findings pass the same secret-shape scrub as log lines (`scrub`). A scrub
  that fails withholds them. Each quoted line starts with `>`, so no review line can pose as a heading or as a runner
  instruction.

On a copy of the 913 saved reviews (17 Dec 2026), the findings part of one review had a median of 358 characters. For the
165 items with a round 1, the round-0 findings of all reviewers had a median of 2771 characters, and 10 items reached the
cap.

## What stays the same

- Round 0 prompts are byte-identical to before. Probe group 1 compares them with the exact prompt recorded from
  origin/main 8a5aa0f for a fixture item.
- The reviewer keeps its model, effort, tools and folders. Probe group 1 compares the recorded agent commands of rounds 0
  and 1. The template, the verdict line and its parser, the blocking rules and the files reviewed stay as they were.
- There is no section, and the prompt is the one of before, in four cases: round 0; no readable review file of round N-1
  (gone, a folder, a link); the switch is off; building the section failed. The second and the last case are logged.

## Log lines

- `<id>: queue-58: review round N gets a PRIOR ROUND section from K review file(s) and the delta from <sha>`
- `<id>: queue-58: review round N gets a PRIOR ROUND section from K review file(s) and no delta command (git names no commit of that round)`
- `<id>: queue-58: no readable review file of round N-1, so review round N runs without a PRIOR ROUND section`
- `<id>: queue-58: review round N runs without its PRIOR ROUND section (<type>: <message>)`

## Undo

- **Switch it off:** set `"rereview_prior": false` in settings.json. Settings are reloaded every loop, so no restart is
  needed. Every value other than `true` counts as off; only `true` or a missing key keeps it on.
- **The whole change:** revert the queue-58 commit.

## For T3

`DEFAULT_SETTINGS` in `bqlib/settings.py` and the tracked `settings.json` have no `rereview_prior` key. Both files lie
outside the areas of this item. The code reads a missing key as on.
