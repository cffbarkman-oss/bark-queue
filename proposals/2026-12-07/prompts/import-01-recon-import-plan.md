# import-01-recon-import-plan: decision-ready plan for moving bark-recon into BLOOM

Repo: BLOOM · base: trunk `main` · model: opus · kind: docs/spec (read-only research of bark-recon)
Commit subject: `docs(import-01-recon-import-plan): plan the bark-recon import into BLOOM`

## Goal and why

Owner decisions of 7 Dec 2026 (16:14 and 16:44 #1) say: review and fix bark-recon first, merge it there, then consolidate it into the real Bark repo, BLOOM. Nobody has written down how. bark-recon has about 2,900 tracked files, about 70 npm workspace packages, Rust/C programs, roughly 85 `npm run check` gates and history-dependent gates. Some of those gates resolve commits by first-parent history, so a naive import could break them. Charlie needs one document he can approve or change before any import work starts. This item writes that document and nothing else.

## Output (exactly one new file)

`docs/bark/recon-import/IMPORT-PLAN.md` (new directory). Touch no other file. In particular, leave `docs/bark/context/`, `AGENTS.md`, `CLAUDE.md`, `.github/` and every script and test unchanged.

## How to read bark-recon (read-only)

Read the bark-recon repository only through git plumbing against its local checkout. Never fetch, check out, commit to or otherwise modify that checkout:

```
git -C /home/bark/code/bark-recon rev-parse origin/frontier/round3b-2026-12
git -C /home/bark/code/bark-recon ls-tree -r --name-only origin/frontier/round3b-2026-12
git -C /home/bark/code/bark-recon show origin/frontier/round3b-2026-12:<path>
git -C /home/bark/code/bark-recon grep -n <pattern> origin/frontier/round3b-2026-12 -- <paths>
git -C /home/bark/code/bark-recon log --first-parent --oneline -n 50 origin/frontier/round3b-2026-12
```

Record the bark-recon SHA you read in the document header. If `/home/bark/code/bark-recon` cannot be read from your session, stop and say so instead of guessing.

## Steps

1. Inventory the bark-recon trunk: top-level layout, workspaces in root `package.json`, toolchains (`node`, `npm`, Rust/Anchor, C), CI workflows under `.github/workflows/`, and what `npm run check` runs (`scripts/check-all.mjs`).
2. Find every gate that depends on git history or commit identity. Start with `scripts/check-protected.mjs` (protected-change rows that use `self` and are resolved through first-parent history), the commit-scope gate (`scripts/commit-scope*.mjs` or `scripts/check-all.mjs` callers; config `docs/audit/commit-scope.json`), any `BARK_BASELINE` or baseline-commit constants (for example `245cc88…`), and gates that use `git log`, `merge-base` or `rev-parse`. For each, state what breaks under each layout option in step 3.
3. Compare at least these layout options, with pros, cons and the effect on history:
   a. a subtree merge under a prefix (for example `recon/`) that keeps bark-recon history (`git merge -s ours --allow-unrelated-histories` plus `read-tree --prefix`, or `git subtree add`);
   b. the same prefix without history (a snapshot import commit that records the source SHA);
   c. a root-level merge (workspaces side by side with `phase-a/`).
   Say how each interacts with BLOOM's own gates: `scripts/check_bark_workflow.py`, `scripts/check-static.py`, the `phase-a` runtime-assembly manifests and `scripts/restore_bark_source_objects.py`.
4. Map CI: which bark-recon jobs become BLOOM jobs, which required-check names change, and what Charlie must change in the BLOOM rulesets (list it; agents do not edit rulesets).
5. Write the order of work with the preconditions:
   - the six review-fix batches (`rf-ledger-curve`, `rf-programs-wallet`, `rf-venue-quotes`, `rf-execution`, `rf-lexical-filter`, `rf-messaging-gates`) merged;
   - draft PRs #11 and #12 folded or closed by Charlie;
   - the stacked history PRs #1–#10 disposed of;
   - then the import.
6. Rehearse the git mechanics of your recommended option only in a throwaway clone under `/tmp`, for example `git clone --no-local /home/bark/code/BLOOM /tmp/import-rehearsal-<n>` followed by `git -C /tmp/import-rehearsal-<n> fetch /home/bark/code/bark-recon frontier/round3b-2026-12`. Do not run `npm install` or anything needing network. Do not push. Delete the clone at the end. Record the exact commands and their outcomes (resulting tree size, whether the protected-change and commit-scope gates can still resolve their commits, judged by reading their code against the rehearsed history).
7. Write acceptance criteria for the real import, as commands and expected outcomes, and a rollback (the pre-import `main` SHA, plus an archive tag Charlie creates first).
8. End the document with a numbered "Owner decisions needed" list: layout option, history kept or not, CI and ruleset changes, and when the bark-recon repository is archived. Give a recommended default for each.

## Non-goals

- Doing the import, or any change to BLOOM code, CI, rulesets or context files.
- Any change to bark-recon.
- Re-deciding owner decisions. Cite DECISIONS.md rows by date where relevant.

## DONE when

- The file exists, has a header with date, both SHAs read (BLOOM `main` and bark-recon trunk) and "status: proposal, needs Charlie's approval", and contains steps 1–8 as sections.
- Every claim about a gate cites its file path, and line where useful.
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

`git status --porcelain` must list only `docs/bark/recon-import/IMPORT-PLAN.md`, before you commit it. `/tmp/import-rehearsal-*` must not exist afterwards.

## Evidence for the commit message / PR text

- Both SHAs read, the recommended option in one sentence, and the count of history-dependent gates found.
- The rehearsal commands and outcomes, or the reason a step was not rehearsed.
- "Planning document only; no repository other than this file was changed."
