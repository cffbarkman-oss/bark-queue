# devnet-02-e2e-rehearsal-script: implement the approved capped-wallet devnet rehearsal

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: fable · risk: devnet signing with the capped test wallet
Commit subject: `queue(devnet-02-e2e-rehearsal-script): <summary>` (**proposed commit class**; bark-recon's commit-scope gate does not accept it yet)
Depends on: `devnet-01-e2e-rehearsal-spec` (BLOOM)

**HOLD.** Do not start this item until all three of these are true:

1. Charlie has approved the spec written by `devnet-01` (BLOOM `docs/bark/backend/DEVNET-E2E-REHEARSAL.md`), including which fee configuration to use on devnet.
2. Charlie has decided where new feature code goes. bark-recon's commit-scope gate accepts only review-fix, review and ci subjects, so either a queue commit class is added to the gate (a protected file) or the script is built in BLOOM after the import.
3. Charlie has said go for a devnet run with the capped wallet.

## Goal and why

Implement the rehearsal script exactly as the approved spec describes. It strings the existing localnet and devnet pieces into one devnet-only run:

- launch, buy, sell;
- migration where it is supported;
- receipt and claim;
- an "outcome unknown" recovery drill.

Each step writes labelled devnet evidence.

Owner rules that apply:

- **Devnet signing** uses only the capped test wallet: start at 5 SOL, cap at 10, verify the full address and the cluster first, no auto-replenish (6 Dec #3).
- **Mainnet** is out of scope until an external audit (7 Dec #2).

## Files you may change

- `scripts/frontier/devnet-e2e-rehearsal.mjs` (new; this exact name)
- `docs/frontier/R1-DEVNET-FLOW.md` (link to the script only)

## Steps

1. Read the approved spec from BLOOM without modifying BLOOM:
   `git -C /home/bark/code/BLOOM show main:docs/bark/backend/DEVNET-E2E-REHEARSAL.md`
2. Implement the sequence by calling the existing scripts and packages. Do not write new signing code.
3. Before anything is sent, enforce:
   - the genesis-hash check;
   - the full-address check;
   - balance ≤ 10 SOL;
   - no airdrop.
   During the run, enforce the balance floor.
4. Implement every stop condition in the spec. Refuse any mainnet endpoint.
5. Take the keypair path only from the environment variable named in the spec. Never print, copy or log key material, and never write it inside the repository.
6. Write evidence files labelled devnet, with slot, finality and time.
7. Make a dry-run mode the default. A real devnet send needs an explicit flag and is run only if Charlie's go-ahead is recorded.

## Repository constraints (bark-recon)

- Do not change any generated doc (`docs/package-index.md`, `README.md`, `docs/review/attack-surface.md`, `docs/frontier-todos.md`, `docs/privacy-data-map.md`).
- A new script with a `process.env` read or a network literal will change `docs/review/attack-surface.md`. If it does, stop and report: the item then needs the generated-doc decision (OWNER-QUESTIONS Q2).
- Make no protected-path change.

## DONE when

```
node scripts/frontier/devnet-e2e-rehearsal.mjs --dry-run
npm run check
```

- Both commands pass, and `git status --porcelain` is empty afterwards.
- The dry run prints every planned step and every pre-send check, without contacting any network.

## Evidence for the commit message / PR text

- The approved spec SHA, and the dates of Charlie's go-ahead.
- The output of the dry run.
- Whether a real devnet run happened, with its evidence paths.
- "Devnet only, capped wallet, no key material printed; same-model review is not an audit."
