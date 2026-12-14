# Prompt templates v2: implement, review and fix (queue-48)

Source: T3, DECISIONS t319 (14 Dec 2026), under Charlie t229u: prompts as effective as possible, ambitious, fast, clear
and cheap without sacrificing quality. Files: `templates/implement.md`, `templates/review.md`, `templates/fix.md`.
Probes: `tests/test_templates_v2.py`. `templates/research.md`, `bqlib/` and settings.json are unchanged.

## Why (measured 14 Dec 2026 from state/ and costs/all.tsv)

- Since 11 Dec, 237 items ended: 179 done, 38 done-blocked, 18 no-changes, 2 failed.
- 27 of the 38 blocks were owner-decision stops; on 14 Dec, 8 of about 40 items stopped that way. Of the 10 latest:
  3 were secret-scan history hits from a 12-word test title (no fix round can rewrite history), 3 were test files outside
  the areas (queue-46, queue-47, queue-47b), 2 were generated registers outside the gate-11 areas row, and 2 were real issues.
- 16 of the 18 no-changes items stopped late, after exploring, because a file outside the areas was needed.
- Cost: $4,287 across 450 items, median $5.72 per item. Reviews and fixes took 2,140 of the 3,700 dollars spent outside
  research, so every avoided review or fix round matters.
- The templates still said Charlie is the only merger, which is no longer true (T3 merges on the review verdict).

## What changed

- **implement.md**: an ambitious bar (best-in-class, right first time) and a five-point definition of done that the
  reviewer checks verbatim. A **scope check comes first**: grep for tests, generators and gate path lists that pin what
  the item changes. If a file outside the areas must change, the implementer stops before any edit, with no commits,
  and ends with `AREAS-NEEDED <id> <path> <reason>` lines, which queue-49 turns into the no-changes note. It must never
  weaken a check to stay in scope. It runs the repo's secret scan before every commit (BLOOM:
  `node scripts/secret-scan.mjs --check`) and never writes a plain sentence of 12, 15, 18, 21 or 24 words, test
  titles included, because the branch history cannot be rewritten later. The final answer is 5-10 lines and names a
  proving test per DONE criterion. The amend/rebase/squash ban and the queue-08 guardrails stay.
- **review.md**: strict on correctness and security, decisive on the rest. Severity is defined: **blocking** (a fix round
  can and must fix it inside the areas), **high** (counts in residual-high), **nit** (at most 5, in one `## Nits` section,
  never counted). Every finding is reported in the same round, each with its exact fix. Problems no change inside the areas can
  fix go under `## Needs Charlie's decision` as one `DECISION widen-areas|continuation|waiver|recreate-branch` line each,
  counted in `owner-decision` only. The queue-10 trunk-baseline steps and the gate-39 / `check-all.mjs --from audit-status`
  comparison are unchanged in substance.
- **fix.md**: fix every blocking and high finding in one round with the smallest change plus a test. Leave nits,
  DECISION and AREAS-NEEDED items alone. Dispute a wrong finding with evidence. Run the secret scan before each commit.

Pinned strings kept (older tests and the runner read them): `Touch only these areas: {areas}.` (implement),
`touch only these areas: {areas};` (fix), `declared areas ({areas})` (review), `{subject}` in all three, the
`REVIEW {id} blocking=<n> residual-high=<n> owner-decision=<n> note=...` last line that `REVIEW_RE` parses, and the
`DONE {id}` / `DONE {id} fix` lines. The placeholders used are only those `build_prompts` fills: `id`, `title`, `repo`,
`model`, `base`, `areas`, `subject`, `wt`, `branch`, `check` and `baseline`.

The texts are exactly those in the item prompt. No factual fix was needed: the BLOOM paths they name
(`scripts/secret-scan.mjs --check`, `scripts/check-protected.mjs`, `scripts/check-all.mjs --from <gate>`,
`scripts/index.mjs`, `scripts/counts.mjs`) all exist on BLOOM `origin/main` with those flags.

## Open: two queue-10 pins in tests/test_bqueue.py (needs T3)

The item's list of pinned strings missed two checks in `tests/test_bqueue.py`. Both pin sentences of the old review text,
and both fail with the exact v2 review text (they pass on trunk):

- `tests/test_bqueue.py:924` "keeps the fallback" wants `fall back: run the trunk checks yourself on `origin/t` in a
  throwaway clone under `$TMPDIR``. v2 says this in other words in point 4 ("run the trunk checks yourself in a throwaway
  clone under `$TMPDIR`, never straight in `/tmp`").
- `tests/test_bqueue.py:926-928` "P12 comparison rule unchanged" wants the old P12 sentences. v2 keeps the rule (a new
  protected-regions line, or a gate green on trunk and red here, is blocking) but drops "even if the trunk is already red
  on another line" and "never known or the trunk's".

That file is outside this item's areas, so it is unchanged here. Option A (recommended): widen the areas to
`tests/test_bqueue.py` and re-pin both checks to the v2 wording. Option B: put the old sentences back into
`templates/review.md`, which this branch can do inside its areas but which departs from the exact text.

## Undo

`git revert -m 1 <merge commit>` on main, then deploy as usual. The runner reads the templates fresh for every item
(`tpl()` opens the file on each `build_prompts` call), so the next item uses the old texts. No restart is needed.
