# gates-02-root-test-wiring: run the on-chain programs' property harness and reproducible-build check in CI

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: opus · risk: CI coverage of on-chain code
Commit subject: `ci(gates-02-root-test-wiring): <summary>`
Depends on: none in this queue.

**Released 8 Dec 2026 (Q12 a, 7 Dec 23:15).** Charlie approved this CI change to run after #11 is folded; whether it becomes a required check is decided later (I5: required only after it is green on the trunk). Open PR #11 changes `package.json`, so the queue holds this item until #11 is folded. CI runs on the self-hosted netcup runners (`[self-hosted, linux, x64, netcup]`); if the job needs `cc` or the pinned Solana toolchain and the runner lacks it, make the job skip with a clear message rather than install anything, and record that under "Needs Charlie's decision".

## Goal and why

No default or CI gate runs these:

- the C programs' host property harness (`programs/bark-liquidity-controller/properties.synthetic.c`);
- the reproducible-build check (`elf.localnet.sha256`);
- the localnet lane.

So a regression in on-chain code can merge with green CI. Owner rule 7 Dec 2026 #2: an external audit is required before mainnet. Until then, the repository's own gates are the only automatic protection, and they should cover the programs.

## Finding covered

CLAUDE-programs-005 (medium), CI part, in `docs/review/CLAUDE-programs.md`.

The offline `verifyPrefixes` tests are in the held item `prot-10-localnet-harness-lows`. The browser-suite CI part of CLAUDE-web-embed-cli-006 is UI work and is excluded until the UI phase.

## Files you may change (exactly)

- `package.json` (root): one new script
- `.github/workflows/ci.yml`: one new job

## Steps

1. Read `programs/bark-liquidity-controller/build.localnet.sh`, `test.localnet.sh` and `properties.synthetic.c`. Find how the property harness and the reproducible build are run today, by hand.
2. Add a root script, for example `test:programs`, that:
   - compiles and runs the host property harness for both builds, with the settlement program linked as the review describes;
   - runs the reproducible-build check against `elf.localnet.sha256`.
   It must be offline and deterministic.
3. Add a CI job that runs it on a runner with `cc` and the pinned toolchain. Follow the existing jobs' setup steps (checkout depth, `npm ci`, build). Do not change existing jobs or their required-check names; adding a required check is Charlie's ruleset decision.
4. Leave the localnet lane as it is, and list it in the evidence as a separate decision: run it on a runner with the pinned validator, or remove it.

## Non-goals

- Ruleset changes.
- `ci-optional.yml`.
- Browser and UI suites.
- Any program code change.

## Repository constraints (bark-recon)

- No change to generated docs (`docs/package-index.md`, `README.md`, `docs/review/attack-surface.md`, `docs/frontier-todos.md`, `docs/privacy-data-map.md`).
- Check whether any gate inventories root scripts or CI jobs (for example `docs/commands.md`). If adding the script changes a generated doc, stop and report which one.
- No protected-path change.

## DONE when

All of these pass, and `git status --porcelain` is empty afterwards:

```
npm run test:programs
npm run build
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/check-protected.mjs
npm run check
```

`npm run test:programs` needs `cc`. If the toolchain is missing on this machine, say so, and do not mark the item done.

## Evidence for the commit message / PR text

- The finding ID.
- The date of Charlie's CI approval.
- The new script and job names.
- The runtime of `test:programs`.
- "Required-check changes are left to Charlie."
- The commands run and their results.
