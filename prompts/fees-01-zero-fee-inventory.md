# fees-01-zero-fee-inventory: read-only check of whether every fee path accepts a 0% configuration

Repo: BLOOM · base: trunk `main` · model: opus · kind: docs/spec (read-only research of bark-recon; no fee code change)
Commit subject: `docs(fees-01-zero-fee-inventory): inventory zero-fee support across recon fee paths`

## Goal and why

Owner decision of 7 Dec 2026 17:22, H17 (pt101u): "We should work toward the zero-fee from day one, both for launchpads and trades." Fee code and interfaces must support a 0% fee configuration from the start. The same decision says: do not change any fee code; any money-path change needs Charlie's sign-off; the 0.68% gross fee and the 6 Dec #5 residual are under review, not removed.

Nobody knows yet whether bark-recon's fee paths accept 0%. Some may reject a zero rate, divide by it, assume a minimum or hard-code 0.68%. Charlie needs a read-only inventory so he can decide what to change. This item writes that inventory and nothing else.

## Output (exactly one new file)

`docs/bark/backend/ZERO-FEE-CONFIG-INVENTORY.md` (new directory). Touch no other file.

## How to read bark-recon (read-only)

Use only git plumbing against `/home/bark/code/bark-recon`. Never fetch, check out, build or modify that checkout. Do not run its tests (running would need a build in that checkout). Work by reading the code.

```
git -C /home/bark/code/bark-recon rev-parse origin/frontier/round3b-2026-12
git -C /home/bark/code/bark-recon grep -n -i "fee\|bps\|0\.68\|68\b" origin/frontier/round3b-2026-12 -- packages programs scripts docs/frontier
git -C /home/bark/code/bark-recon show origin/frontier/round3b-2026-12:<path>
```

## Steps

1. Find every place a fee rate, fee basis-points value or fee split is defined, validated or applied. At least cover:
   - `packages/launch/src/` (`config.ts`, `fees.ts`, `fee-schedule.ts`, `routes.ts`, `migration.ts`);
   - `packages/frontier-fees/`;
   - `packages/rewards/src/` (cashback, referral);
   - `packages/api/src/` quote and fee views;
   - `packages/quote/`;
   - the CLI fee and launch commands;
   - the C programs under `programs/`;
   - `docs/frontier/fees-and-consent.md`.
2. For each, record in a table:
   - file:line;
   - what it does;
   - whether a 0 rate or 0 bps is accepted (yes / rejected / divides by it / clamps to a minimum / unclear);
   - the exact code that decides this;
   - whether the path is protected (`docs/audit/protected-regions.json` and whole-path seals in `scripts/check-protected.mjs`).
3. List every occurrence of 0.68% (68 bps, 0.0068 or similar) in code, tests, fixtures and docs, and say for each whether it is a default, a test vector or documentation.
4. For each path that does not cleanly accept 0%, describe the smallest change that would. Include who must approve it (protected path → owner approval; money path → Charlie's sign-off) and propose test cases that prove 0% works end to end in a synthetic run. Do not write the change.
5. State what 0% means for fee-dependent flows: claims, creator and beneficiary buckets, referral splits, cashback rebates, migration thresholds, rounding residue (6 Dec #5), and the C programs' fee-mint checks (review finding CLAUDE-programs-008).
6. End with "Owner decisions needed", each with a recommended default. Include whether 0% should become the default configuration, or only a supported one, while the revenue model is open.

## Non-goals

- Changing any fee code, default, fixture or test in either repository.
- Proposing a revenue model. That is an open owner item; mention it only as a dependency.

## DONE when

- The table covers every path in step 1. The header states the bark-recon SHA and "read-only; no fee code changed".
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

- The bark-recon SHA read.
- Counts: fee paths found, paths that accept 0%, paths that reject it, unclear paths, and 0.68% occurrences.
- "Read-only inventory; no fee code changed (owner rule 7 Dec 17:22)."
