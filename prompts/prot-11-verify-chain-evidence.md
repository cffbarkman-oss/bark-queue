# prot-11-verify-chain-evidence: the write-path verifier must fail on missing fields, and its evidence must be regenerated on localnet

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: fable · risk: evidence integrity for the write path (protected region in `scripts/verify-chain.mjs`)
Commit subject: `fix(review-prot-11-verify-chain-evidence): <summary>`
Depends on: `rf-execution` (which owns `scripts/verify-chain.mjs` until it merges) and `prot-08-ws-robustness` (protected follow-ups append to `docs/audit/protected-changes.md` one at a time).

**Released 8 Dec 2026.** Protected-path approval: Charlie's 8 Dec 2026 picks N4, N8 and G1 (released one at a time in the listed order; T3 releases the next item when the previous one merges; Charlie's merge of this PR is the sign-off). The queue enforces the order through `depends`.

Evidence regeneration needs the pinned local validator. First check whether it is available on this machine (`solana-test-validator --version` against the pinned version in the repo). If it is not, make the code change, do not fabricate or hand-edit evidence, and record "evidence regeneration needs the pinned validator" under "Needs Charlie's decision".

## Goal and why

`scripts/verify-chain.mjs` parses the validator's output by splitting on the wrong separator. If an expected field is missing, the run still passes. The committed `docs/evidence/write-path-latest.json` therefore may not prove what `docs/write-path.md` says it proves.

Owner principle: synthetic and production evidence stay distinct, and missing evidence never implies safety.

## Findings covered

- CLAUDE-gates-docs-006 (low): `verify-chain.mjs:60-64`, `:72-77`; `docs/evidence/write-path-latest.json`; `docs/write-path.md:79`.
- Related: AUD-114.

Read them with `git show origin/review/claude-r3b-2026-12:docs/review/CLAUDE-gates-docs.md`.

## Files you may change (exactly)

- `scripts/verify-chain.mjs`
- `docs/evidence/write-path-latest.json` (regenerated only, never hand-edited)
- `docs/write-path.md` (the evidence paragraph only)
- `docs/audit/protected-changes.md` (new rows only)

## Steps

1. Split the output on newlines. List the expected fields explicitly, and fail the run with a clear message if any of them is missing.
2. Run the verifier on localnet only, using the repository's localnet harness and pinned validator. Read `docs/frontier/LOCALNET.md` and `docs/write-path.md` for the command.
   - If the pinned validator is not installed, do not regenerate and do not hand-edit the evidence file. Commit only the verifier fix, and say that regeneration is pending.
3. Update the `docs/write-path.md` paragraph so it states exactly what the evidence proves, on which cluster (localnet), and when.
4. Add the protected-change rows (rules below).

## Protected-path rules (this item changes protected code)

- For each changed protected region, add exactly one row to `docs/audit/protected-changes.md`:
  `| <region id> | <new sha256> | self | <reason naming the finding IDs> | frontier review: pending |`
- Compute the digest the way `scripts/check-protected.mjs` does.
- Never edit existing rows, and never edit `docs/audit/protected-regions.json`.
- `node scripts/check-protected.mjs` must pass.

## Repository constraints (bark-recon)

- Make no change to these generated docs: `docs/package-index.md`, `README.md`, `docs/review/attack-surface.md`, `docs/frontier-todos.md`, `docs/privacy-data-map.md`.
- Do not move a `process.env` line or a filesystem-call line in `verify-chain.mjs` if the attack-surface document pins it. Run the check to confirm.
- Do not touch `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`.
- Nothing here may contact devnet or mainnet.

## DONE when

All of these pass, and `git status --porcelain` is empty afterwards:

```
npm run build
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/check-protected.mjs
npm run check
```

Also run the localnet verifier, if the pinned validator is present. Record whether it ran.

## Evidence for the commit message / PR text

- The finding ID and AUD-114.
- The date of Charlie's approval.
- The rows added.
- Whether the evidence was regenerated, with the localnet run's slot and time if it was.
- "Localnet only; same-model review is not an audit."
