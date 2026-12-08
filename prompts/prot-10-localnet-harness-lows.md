# prot-10-localnet-harness-lows: harden the localnet validator harness and the controller program's admission check

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: fable · risk: on-chain program and local key handling (protected `programs/bark-liquidity-controller/`, `packages/frontier-localnet/`, `packages/frontier-liquidity/`)
Commit subject: `fix(review-prot-10-localnet-harness-lows): <summary>`
Depends on: `rf-programs-wallet`, `prot-09-frontier-journal-lows` (protected follow-ups append to `docs/audit/protected-changes.md` one at a time)

**Released 8 Dec 2026.**

1. Protected-path approval: Charlie's 8 Dec 2026 picks N4, N8 and G1 (released one at a time in the listed order; T3 releases the next item when the previous one merges; Charlie's merge of this PR is the sign-off). The queue enforces the order through `depends`.
2. programs-008: Q11 (a), 7 Dec 23:15, confirmed by F11 (8 Dec) — document the fee-mint limit of the liquidity-controller program now; the fee-asset policy is decided with the venue-exact qualification. Zero-fee does not change this.
3. Open PR #12 still changes some of this item's files. The queue holds this item automatically until #12 is folded (its overlap check), so do not work around that.

## Goal and why

The localnet harness and the controller program have five low-severity gaps:

- **programs-006.** A hang-up (SIGHUP) leaves the local validator running and exposed, with its key files still on disk.
- **programs-007.** Admission accepts a pre-funded intake account.
- **programs-008.** The fee-mint checks exclude both assumed quote assets. This is a design limit that needs a policy decision.
- **programs-009.** An explicit validator choice silently falls back to other binaries.
- **programs-010.** A controller test shells out to an unpinned `solana` CLI.

## Findings covered

CLAUDE-programs-006 to -010 (all low), plus the offline `verifyPrefixes` part of CLAUDE-programs-005 (medium). All are in `docs/review/CLAUDE-programs.md`. Locations at review time:

| Finding | Location |
| --- | --- |
| programs-006 | `harness.localnet.ts:99-100`, `:147` |
| programs-007 | `controller.localnet.c:24-27` |
| programs-008 | `token.localnet.h:38-46` |
| programs-009 | `selection.ts:12-33` |
| programs-010 | `controller.localnet.mjs:139-140` |

## Files you may change (exactly)

- `packages/frontier-localnet/src/harness.localnet.ts`
- `packages/frontier-localnet/src/selection.ts`
- existing tests in `packages/frontier-localnet/test/`
- `programs/bark-liquidity-controller/controller.localnet.c`
- `programs/bark-liquidity-controller/token.localnet.h` (comment only, unless Charlie has decided the fee-asset policy)
- `packages/frontier-liquidity/test/controller.localnet.mjs`
- `packages/frontier-liquidity/test/controller.synthetic.test.ts`
- `docs/audit/protected-changes.md` (new rows only)

## Steps

1. **programs-006.**
   - Handle SIGHUP the same way as SIGINT.
   - Add a synchronous process-group kill on `exit`.
   - On the next `start()`, detect leftover `bark-localnet-*` sessions and report them.
2. **programs-007.** Require a zero intake balance at admission, or record the opening intake balance in state and have the verifier use it. Keep the program's existing host property harness passing.
3. **programs-008.** Write down the limit and the decision it needs. Change the checks only if Charlie has decided the fee-asset policy.
4. **programs-009.**
   - When an explicit binary is given, use only that binary.
   - Compare the validator digest against an approved list, if the repository already has one. If it does not, report this rather than inventing one.
5. **programs-010.** Compute rent in the test from the known formula, and drop the CLI call.
5a. **programs-005, offline part.** Add offline checks of `verifyPrefixes` (`packages/frontier-liquidity/src/controller.synthetic.ts`) built from synthetic account bytes. Put them inside an existing top-level test in `packages/frontier-liquidity/test/controller.synthetic.test.ts`, and cover a positive case and one negative case per prefix field. The CI lane for the C property harness is the separate held item `gates-02-root-test-wiring`.
6. **Rows and regression checks.**
   - Add the protected-change rows (rules below).
   - Add regression checks inside the existing top-level tests.
   - Localnet-only tests may be run with `npm run test:localnet` only when the pinned validator is present. Otherwise, say they were not run.

## Protected-path rules (this item changes protected code)

- For each protected region or whole-path seal that changes, add exactly one row to `docs/audit/protected-changes.md`: `| <region id> | <new sha256> | self | <reason naming the finding IDs> | frontier review: pending |`. Compute the digest the way `scripts/check-protected.mjs` does.
- Never edit existing rows or `docs/audit/protected-regions.json`.
- `node scripts/check-protected.mjs` must pass.

## Repository constraints (bark-recon)

These generated docs must not change: `docs/package-index.md`, `README.md`, `docs/review/attack-surface.md`, `docs/frontier-todos.md`, `docs/privacy-data-map.md`. In particular, add none of the following:

- new top-level tests;
- new exported names;
- new parser-named declarations;
- new primitive kinds;
- moved `process.env` or frontier-TODO lines;
- new stored collections.

Do not touch `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`. If a generated doc would change, stop and report.

## DONE when

All of these pass, and `git status --porcelain` is empty afterwards:

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/frontier-localnet/dist/test/*.test.js packages/frontier-liquidity/dist/test/*.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

Also run `npm run test:localnet`, but only if the pinned validator is installed. Report whether it ran.

## Evidence for the commit message / PR text

- The finding IDs, and the dates of Charlie's approval and fee-asset decision.
- The rows added to `protected-changes.md`.
- Whether localnet tests ran.
- The commands run and their results.
- "Localnet only; same-model review is not an audit."
