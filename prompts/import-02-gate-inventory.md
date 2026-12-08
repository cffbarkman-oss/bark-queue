# import-02-gate-inventory: inventory bark-recon's gates and generated documents for the BLOOM import

Repo: BLOOM · base: trunk `main` · model: opus · kind: docs/spec (read-only research of bark-recon)
Commit subject: `docs(import-02-gate-inventory): inventory bark-recon gates for the BLOOM import`

## Goal and why

bark-recon's `npm run check` runs about 85 gates (`scripts/check-all.mjs`). Several of them regenerate committed documents that pin counts or line numbers:

- `docs/package-index.md` and the README test count (`scripts/index.mjs`);
- `docs/review/attack-surface.md` (`scripts/review-surface.mjs`);
- `docs/frontier-todos.md` (`scripts/frontier-todos.mjs`);
- `docs/privacy-data-map.md` (`scripts/privacy-data-map.mjs`);
- and others.

Because of this, two parallel changes collide even when they touch different code: today, almost any bark-recon fix that adds a test or shifts a line conflicts with open PRs #11/#12. Before bark-recon is imported into BLOOM (owner decision 7 Dec 2026 16:44 #1), Charlie needs a list of each gate saying what it protects and whether to keep it as is, change it so parallel work does not collide, or drop it. This item writes that list and nothing else.

## Output (exactly one new file)

`docs/bark/recon-import/GATE-INVENTORY.md` (new directory; if another queue item already created it, add only your file). Touch no other file.

## How to read bark-recon (read-only)

Read bark-recon only with git plumbing against `/home/bark/code/bark-recon`. Never fetch, check out or modify that checkout:

```
git -C /home/bark/code/bark-recon rev-parse origin/frontier/round3b-2026-12
git -C /home/bark/code/bark-recon show origin/frontier/round3b-2026-12:scripts/check-all.mjs
git -C /home/bark/code/bark-recon show origin/frontier/round3b-2026-12:<path>
git -C /home/bark/code/bark-recon grep -n <pattern> origin/frontier/round3b-2026-12 -- scripts .github
```

If that path is not readable from your session, stop and say so.

## Steps

1. From `scripts/check-all.mjs` and `.github/workflows/*.yml`, list every gate and CI job in the order they run, with the command line.
2. For each gate, record:
   - its purpose, in one sentence and in plain words;
   - its inputs;
   - which committed file it writes or checks, if any;
   - whether it pins counts, line numbers, file lists or hashes;
   - whether it reads git history;
   - its typical failure when two branches change code in parallel (classify: "none", "regenerate-only conflict", "history-dependent").
3. Give each gate a recommendation (keep / change / drop) for the BLOOM import, with a one-line reason. Use the owner rules as the yardstick: same-model review is not an audit; protected money paths must stay reviewable; minimum necessary work at full quality ("let's not do anything unnecessary … let's not cheap out", 3 Dec 2026).
4. For the line- and count-pinning generators, describe at least two parallel-safe designs. For example:
   - generate the document in CI as an artefact, and check only for unexplained new entries;
   - pin by symbol instead of by line;
   - one generated file per package.

   State what each design loses in review value. Do not implement anything.
5. List the protected-path mechanism (`scripts/check-protected.mjs`, `docs/audit/protected-regions.json`, `docs/audit/protected-changes.md`) and the commit-scope mechanism (`docs/audit/commit-scope.json`) as their own sections: how they work today, and what they need in BLOOM.
6. End with a short "Owner decisions needed" list, each with a recommended default.

## Non-goals

- Changing any gate, script, CI file or ruleset in either repository.
- Writing the import plan itself (that is `import-01-recon-import-plan`; you may cross-reference its file path).

## DONE when

- The document lists every gate that `scripts/check-all.mjs` runs; the count in your header matches the count in that script.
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

`git status --porcelain` must list only `docs/bark/recon-import/GATE-INVENTORY.md` before you commit it.

## Evidence for the commit message / PR text

- The bark-recon SHA read, the number of gates, and how many are classified as each of none, regenerate-only conflict and history-dependent.
- The recommended parallel-safe design in one sentence.
- "Planning document only; no gate or script was changed."
