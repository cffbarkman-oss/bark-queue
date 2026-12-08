# prot-02-txbuilder-simulate-guards: verify signer authority and keys in the transaction builder, and make honeypot simulation honest

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: fable · risk: signing path (protected `packages/txbuilder/` and `packages/simulate/`)
Commit subject: `fix(review-prot-02-txbuilder-simulate-guards): <summary>`
Depends on: `prot-01-execution-state-lows` (the protected follow-ups append to `docs/audit/protected-changes.md` one at a time)

**HOLD.** This item changes the protected packages `packages/txbuilder/` and `packages/simulate/`. Do not start it until Charlie approves a protected-path change.

## Goal and why

**Transaction builder** (`packages/txbuilder/`):
- `instructions.ts` accepts unknown authority types.
- `signer.ts` does not verify each signature against the key in the message.
- `launch-plan.ts` does not compare a plan's instructions with a freshly regenerated plan.

**Honeypot simulation** (`packages/simulate/src/honeypot.ts`):
- It sends simulation with signature verification on, which fails for unsigned probes.
- It mishandles string errors.
- Its tests use shapes that do not match recorded RPC replies.
- Its docs imply that a "success" checks proceeds, which it does not.

Owner principle: before consent, the user sees exactly what will be signed. Missing evidence never implies safety.

## Findings covered

From `docs/review/CLAUDE-execution.md`:

- CLAUDE-execution-014 (low). Locations: `instructions.ts:139`, `signer.ts:66-87`, `launch-plan.ts:89-102`.
- CLAUDE-execution-015 (low). Locations: `honeypot.ts:26`, `:42`, `:115-125`; `test/honeypot.test.ts:16`; `docs/simulation.md:19`.

Read the report with `git show origin/review/claude-r3b-2026-12:docs/review/CLAUDE-execution.md`. The review was at `74c3c9a5`, so re-locate every line.

## Files you may change (exactly)

- `packages/txbuilder/src/instructions.ts`
- `packages/txbuilder/src/signer.ts`
- `packages/txbuilder/src/launch-plan.ts`
- `packages/txbuilder/test/` (existing files only)
- `packages/simulate/src/honeypot.ts`
- `packages/simulate/test/honeypot.test.ts`
- `docs/simulation.md` (the honeypot paragraph only)
- `docs/audit/protected-changes.md` (new rows only)

## Steps

1. **Authority types.** Reject unknown authority types.
2. **Signatures.** Verify each signature against the key at its index in the message. Reuse the existing ed25519 verifier and do not add a new crypto dependency.
3. **Launch plans.** Compare a plan's instructions with a regenerated plan, and refuse it on any difference. Correct the misleading doc comments.
4. **Honeypot simulation.**
   - Send `sigVerify: false` for unsigned probes.
   - Handle string `err` values.
   - Base the tests on recorded RPC reply shapes, using an offline fixture.
   - State in `docs/simulation.md` that a successful simulation does not check proceeds.
5. Add protected-change rows (see the rules below), and add regression checks inside existing top-level tests.

## Protected-path rules (this item changes protected code)

- For each changed protected region or whole-path seal, add exactly one row to `docs/audit/protected-changes.md`. Use the existing format: `| <region id> | <new sha256> | self | <reason naming the finding IDs> | frontier review: pending |`. Compute the digest the way `scripts/check-protected.mjs` does.
- Never edit existing rows or `docs/audit/protected-regions.json`.
- `node scripts/check-protected.mjs` must pass.

## Repository constraints (bark-recon)

Do not change any of these generated documents: `docs/package-index.md`, `README.md`, `docs/review/attack-surface.md`, `docs/frontier-todos.md`, `docs/privacy-data-map.md`. That rules out:

- new top-level tests;
- new exported names;
- new parser-named declarations;
- primitive kinds a file did not use before;
- moved `process.env` or frontier-TODO lines;
- new stored collections.

Do not touch `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`. If a generated document would change, stop and report which one.

## DONE when

All of these pass, and `git status --porcelain` is empty afterwards:

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/txbuilder/dist/test/*.test.js packages/simulate/dist/test/*.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- The finding IDs, and the date of Charlie's approval.
- The rows added to `docs/audit/protected-changes.md`.
- The refusals now enforced.
- The commands run, with their results.
- "Same-model review only; not an audit; no mainnet signing."
