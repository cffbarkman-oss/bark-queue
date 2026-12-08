# devnet-01-e2e-rehearsal-spec: spec for a capped-wallet devnet end-to-end rehearsal

Repo: BLOOM · base: trunk `main` · model: opus · kind: docs/spec (read-only research of bark-recon; nothing is run on devnet)
Commit subject: `docs(devnet-01-e2e-rehearsal-spec): specify the capped devnet end-to-end rehearsal`

## Goal and why

Roadmap step 1 is "deterministic mock launch/trade, migration, receipt and recovery; synthetic vs production evidence kept distinct". Charlie is the named reviewer and payments owner up to devnet (7 Dec #2), and the capped devnet wallet is approved:

- start at 5 devnet SOL and cap at 10;
- verify the full address and the devnet cluster first;
- no auto-replenishing (6 Dec #3);
- Charlie reports the 5 SOL airdrop succeeded.

bark-recon already has localnet and devnet pieces:

- `packages/frontier-localnet`;
- `npm run test:localnet`;
- `scripts/frontier/r1-devnet-smoke.mjs` and `r2-devnet-smoke.mjs`;
- `scripts/frontier/devnet-wallet.mjs` and `devnet-meteora.mjs`;
- `packages/frontier-e2e`;
- `docs/frontier/R1-DEVNET-FLOW.md` and `docs/frontier/LOCALNET.md`.

Nobody has written down one rehearsal that strings these together, with stop conditions and evidence rules. This item writes that spec. A later, held item (`devnet-02-e2e-rehearsal-script`) would implement it once Charlie approves.

## Output (exactly one new file)

`docs/bark/backend/DEVNET-E2E-REHEARSAL.md` (new directory if needed). Touch no other file.

## Sources (read-only)

Read bark-recon only with git plumbing against `/home/bark/code/bark-recon`. Never fetch, check out, build or run anything there, and run nothing against devnet:

```
git -C /home/bark/code/bark-recon show origin/frontier/round3b-2026-12:docs/frontier/R1-DEVNET-FLOW.md
git -C /home/bark/code/bark-recon show origin/frontier/round3b-2026-12:scripts/frontier/r1-devnet-smoke.mjs
git -C /home/bark/code/bark-recon show origin/frontier/round3b-2026-12:package.json
git -C /home/bark/code/bark-recon ls-tree -r --name-only origin/frontier/round3b-2026-12 packages/frontier-e2e packages/frontier-localnet
```

Owner rules are in `docs/bark/context/DECISIONS.md` in this repo. Never read or quote any key file, `.env` file or keypair. Refer to the keypair only by its environment variable name (for example `BARK_DEVNET_KEYPAIR`, if the scripts use that name; check the scripts for the exact name).

## Steps

1. **Inventory.** For each existing asset (scripts, packages, docs), record what it does, which network it touches (none, localnet or devnet), which owner decision or frontier fence it checks (for example `requireDecision("Q13")` in `r1-devnet-smoke.mjs`), and what evidence it writes.
2. **Rehearsal sequence.** Specify the sequence end to end:
   - localnet first (`npm run test:localnet`);
   - then devnet: launch, buy, sell, migration where supported, receipt, claim, and an "outcome unknown" recovery drill.

   For each step give: the command; preconditions; the expected result; the evidence file to write (labelled "devnet", never presented as production); and the stop condition.
3. **Wallet rules.** Specify these checks:
   - **Before anything is sent:** genesis hash equals devnet, the full address matches the approved one, the balance is ≤ 10 SOL, and no airdrop or replenish call is made.
   - **During the run:** stop when the balance would drop below a floor.
   - **Keypair:** keep it outside every repository, referenced only by an environment variable.
   - **Mainnet:** refuse any mainnet endpoint.
4. **Hard stop conditions.** Include at least: wrong cluster; unknown program ID; detected program change (6 Dec #4); unexpected signer; outcome unknown without proof that it cannot still land (6 Dec #7); spend above the plan.
5. **Blockers.** List the blockers and the owner decisions the run needs. Include:
   - which fee configuration to use on devnet (0% per the 7 Dec zero-fee goal, or the provisional 0.68%; no fee code changes either way);
   - the commit class for a new script in bark-recon (the commit-scope gate accepts only review-fix, review and ci subjects);
   - whether it runs in bark-recon or after the BLOOM import;
   - who reviews the evidence.
6. Name the future script `scripts/frontier/devnet-e2e-rehearsal.mjs` (dry run by default; a real devnet send needs an explicit flag). The held item `devnet-02-e2e-rehearsal-script` uses this exact path.
7. End with "Owner decisions needed", each with a recommended default.

## Non-goals

- Running anything, on localnet or devnet.
- Writing scripts.
- Touching any wallet, key or airdrop.
- Anything about mainnet, which stays out of scope until an external audit.

## DONE when

- Every step in the sequence has a command, an expected result, an evidence path and a stop condition.
- The header states: "spec only; nothing was run; devnet only; same-model review is not an audit".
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
- The number of existing assets reused.
- The list of owner decisions needed.
- "Spec only; nothing was run; no key material read."
