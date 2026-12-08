# import-03-open-findings-register: one register of every Claude review finding and where it is handled

Repo: BLOOM · base: trunk `main` · model: opus · kind: docs/spec (read-only research of bark-recon)
Commit subject: `docs(import-03-open-findings-register): register dispositions for all recon review findings`

## Goal and why

The Claude review of bark-recon round3b (`74c3c9a5`; owner decision of 7 Dec 2026, 16:44 #3) produced about 140 findings across 10 reports. Their dispositions are spread across five places:

- six review-fix batches (`rf-*`);
- queued items;
- held items;
- items dropped under the triage rule;
- open audit registers in bark-recon.

Before the BLOOM import, Charlie needs one table that says, for each finding, where it is handled. That table is the record that nothing was lost. Because agents must not invent GitHub Issues, findings below the triage threshold are recorded here as "filed only" instead of as issues.

The triage rule, 29 Oct 2026: "Rate each bug from 1 to 10 on how often it would happen and how bad it would be. If the two scores multiplied are below 5, just file it as an issue and leave the code alone."

## Output (exactly one new file)

`docs/bark/recon-import/OPEN-FINDINGS.md`. Touch no other file.

## Sources (read-only)

- **Review reports.** Read them with `git -C /home/bark/code/bark-recon show origin/review/claude-r3b-2026-12:docs/review/CLAUDE-<area>.md`. There are 10 areas: community-intel, decoders, execution, gates-docs, money-curve, money-ledger, programs, server-api, wallet-authority, web-embed-cli. List them with:

  ```
  git -C /home/bark/code/bark-recon ls-tree --name-only origin/review/claude-r3b-2026-12 docs/review/
  ```
- **Fix plan.** `/home/bark/code/claude-review/FIX-PLAN.md`. It lists the 16 high findings, the six rf batches and the deferred items. If it is not readable from your session, use `/home/bark/code/bark-queue/queue.tsv` plus the queue proposal below, and say so.
- **Queue proposal.** `/home/bark/code/bark-queue/proposals/2026-12-07/queue-ready.tsv` and `queue-hold.tsv` (READY and HOLD item ids, with titles naming their findings), plus `prompts/*.md` in the same directory. Each prompt names the finding IDs it covers.
- **Open audit registers in bark-recon.** `docs/audit/OPEN.md` and `docs/audit/R3-OPEN.md` on `origin/frontier/round3b-2026-12`. Summarise these by count and status; do not copy them.

Never fetch, check out or modify the bark-recon checkout.

## Steps

1. Extract every finding header (`### CLAUDE-<area>-<nnn>`), with severity and title, from the 10 reports.
2. For each finding, record a disposition:
   - "rf batch `<id>`";
   - "queue `<id>` (READY)";
   - "queue `<id>` (HOLD: reason)";
   - "filed only (triage `<f>`×`<s>`=`<n>` < 5)", showing your frequency and severity scores and a one-line reason;
   - "no action: evidence/info only".

   Cross-check each finding against FIX-PLAN.md and the prompt files. A finding named in a prompt's "Findings covered" section belongs to that prompt.
3. List findings that appear in two places, and findings that appear nowhere, in a "Gaps" section. Do not resolve gaps by inventing work. Name them for Charlie.
4. Add a short summary table: per area, the count by disposition and by severity.
5. Summarise the bark-recon open-audit registers: counts by status, and which of their items are referenced by a Claude finding ("Related seeds").

## Non-goals

- Creating GitHub Issues.
- Changing any finding, report, queue file or bark-recon file.
- Re-scoring high or medium findings. Only low and info findings get triage scores here.

## DONE when

- Every finding header in the 10 reports appears exactly once. The header states the per-report counts and the total, and they match a `grep -c "^### CLAUDE-"` per report.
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

- The review branch SHA read, the total number of findings, and the counts per disposition.
- The number of gaps found.
- "Register only; no GitHub Issues created; no code changed."
