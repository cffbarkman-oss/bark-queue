# decisions-01-question-answer-map: map bark-recon's open owner questions to the 5–7 Dec owner answers

Repo: BLOOM · base: trunk `main` · model: opus · kind: docs/spec (read-only research of bark-recon)
Commit subject: `docs(decisions-01-question-answer-map): map recon owner questions to the Dec answers`

## Goal and why

bark-recon's decision register (`docs/frontier/decisions.json`) still lists all 26 owner questions as `unanswered`. Its tests pin that state, and the frontier fences (`requireAssumption`, `OwnerDecisionPending`) are keyed to it. Charlie answered all of them on 6 Dec 2026 (26 answers) and refined several on 7 Dec. Before anyone edits the register (held item `gates-01-decisions-register`), Charlie needs a read-only map with four things for each question:

- its exact wording;
- the dated answer that now applies;
- what recording the answer would and would not change in code;
- proposed register wording.

Recording an answer must not, by itself, release any fence. This item writes that map and nothing else.

## Findings this prepares

- CLAUDE-wallet-authority-013 (low): `docs/review/CLAUDE-wallet-authority.md`.
- CLAUDE-gates-docs-005 (medium): `docs/review/CLAUDE-gates-docs.md`.
- CLAUDE-money-curve-012 (fence fails open when the profile variable is unset): `docs/review/CLAUDE-money-curve.md`.

Read them with `git -C /home/bark/code/bark-recon show origin/review/claude-r3b-2026-12:docs/review/<file>`.

## Output (exactly one new file)

`docs/bark/recon-import/QUESTION-ANSWER-MAP.md`. Touch no other file. Do not edit `docs/bark/context/` (T3 owns it).

## Sources

- **Owner answers.** Use the "Owner decisions 5–6 Dec 2026", "Owner decisions 7 Dec 2026" and later rows in `docs/bark/context/DECISIONS.md` in this repository. If the live copy `/home/bark/bark-context/DECISIONS.md` is readable, also use it: it may carry newer dated rows. Cite which copy you used. On conflict, the latest dated decision wins.
- **bark-recon, read-only.** Use only git plumbing against `/home/bark/code/bark-recon`; never fetch, check out or modify that checkout. Read these files:
  - `docs/frontier/decisions.json`
  - `docs/frontier/assumptions.json`
  - `docs/frontier/ASSUMPTIONS.md`
  - `docs/frontier/GATES.md`
  - `docs/frontier/recon-fences.md`
  - `packages/frontier-gates/src/decisions.ts`, `profile.ts`, `errors.ts`
  - `scripts/frontier-gates.mjs`
  - `packages/frontier/test/gate.test.ts`
  - `packages/frontier/test/decision.synthetic.test.ts`

  For example:
  ```
  git -C /home/bark/code/bark-recon show origin/frontier/round3b-2026-12:docs/frontier/decisions.json
  git -C /home/bark/code/bark-recon grep -n "requireAssumption\|OwnerDecisionPending" origin/frontier/round3b-2026-12 -- packages scripts
  ```

## Steps

1. List every question in `decisions.json` (ids such as Q01–Q17 and N1–N9), with its exact text and the assumptions and fences it controls (from `assumptions.json` and the `requireAssumption` / `OwnerDecisionPending` call sites).
2. For each question, quote the matching owner answer: date, number, and the answer text as recorded in DECISIONS.md. Mark the status as one of:
   - "answered";
   - "answered, refined later", naming the later row;
   - "under review" (for example 6 Dec #5 fees after the 7 Dec zero-fee goal);
   - "unmatched", when no clear answer exists. Never invent an answer.
3. For each question, state what recording the answer would change, under three headings:
   - the register entry;
   - tests that pin "all unanswered";
   - which fences would still stay closed.

   Fences stay closed by default. Recording an answer is not a release: releases are a separate explicit owner step, and mainnet, real funds and fee code remain blocked regardless.
4. Propose register wording for an `answered` state with `source` (DECISIONS.md row and date) and `answeredOn` fields, and a separate fence-release field that stays `false`. Keep it as a proposal in the document.
5. Note the money-curve-012 issue: the frontier profile fence fails open when the variable is unset. Say which held item should fix it (`gates-01-decisions-register`) and which owner decision it needs.
6. End with "Questions for Charlie", listing any unmatched or ambiguous items, each with a recommended default.

## Non-goals

- Editing bark-recon's register, tests, fences or scripts.
- Interpreting fee, mainnet or launch-policy answers beyond what the text says.

## DONE when

- Every question in `decisions.json` appears exactly once in the map, and your header gives the count, which must match `decisions.json`.
- Every answer quote cites its DECISIONS.md row.
- These pass in the worktree:

```
python3 scripts/check_bark_workflow.py
python3 -m unittest discover -s tests -p 'test_bark_handoff.py' -v
python3 -m unittest discover -s tests -p 'test_bark_task_records.py' -v
python3 -m unittest discover -s tests -p 'test_bark_review.py' -v
python3 -m unittest discover -s tests -p 'test_bark_scorecard.py' -v
python3 -m unittest discover -s tests -p 'test_bark_environments.py' -v
python3 -m unittest discover -s tests -p 'test_bark_rules_contract.py' -v
python3 -m unittest discover -s tests -p 'test_bark_source_history.py' -v
python3 scripts/check-static.py
git status --porcelain
```

`git status --porcelain` must list only the new file before you commit it.

## Evidence for the commit message / PR text

- The bark-recon SHA and the DECISIONS.md copy you read.
- Counts: questions, answered, refined, under review, unmatched.
- "Recording answers releases no fence; proposal only."
