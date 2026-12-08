# gates-01-decisions-register: record the owner's answers in bark-recon's decision register without releasing any fence

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: opus · risk: authority of gates and fences (touches the protected whole path `packages/frontier-gates/` and the owner register)
Commit subject: `fix(review-gates-01-decisions-register): <summary>`
Depends on: `decisions-01-question-answer-map` (BLOOM, merged as #59), `rf-programs-wallet`, `prot-11-verify-chain-evidence` (protected follow-ups append to `docs/audit/protected-changes.md` one at a time)

**Released 8 Dec 2026.** The three hold conditions are met or enforced:

1. **Register wording approved:** Charlie's 8 Dec picks D1–D8 (doc "Bark owner decisions: 8 Dec"; recorded in `/home/bark/bark-context/DECISIONS.md`). Use the BLOOM map wording with these picks applied.
2. **PR #12 folded:** the queue holds this item automatically while #12 is open (its overlap check). Do not work around that.
3. **Protected-path approval:** picks N8, G1 and G7. Charlie's merge of this PR is the sign-off.

### The 8 Dec picks this item implements

- **D2:** an assumption keeps resolving while its row has `fenceRelease: false`; it is retired only by the item that implements the answer. Recording an answer does not stop any assumption.
- **D3:** Q03 (fees) stays **unanswered**, with a note pointing to the 7 Dec 17:22 zero-fee goal and saying it waits for an approved fee sheet.
- **D4:** Q17 (later initiatives) stays **unanswered**; list the related decision rows in a note.
- **D5:** rename the field `date` to `answeredOn` in the register and every reader/test, in this PR.
- **D6 (B):** of the 6 Dec #19–#25 topic matches, confirm five; leave **Q11 (private alpha)** and **Q16 (incidents)** unanswered until their full text is in DECISIONS.md.
- **D7:** partial answers (Q05, Q07, Q12, Q15) are recorded as `answered`; their open parts stay as open items in the frontier docs.
- **D8:** money-curve-012 — an unset profile variable **refuses** (no fallback to "test"); scripts that need a profile set it explicitly. This is step 4 below.
- **G7:** the frontier-gates check (gate 5) accepts answered rows that cite a dated owner decision; review gates G1–G11 stay open. Nothing releases a fence.

## Goal and why

bark-recon's register `docs/frontier/decisions.json` lists all 26 owner questions as `unanswered`, and its tests pin that state. Charlie answered them on 6 Dec 2026 and refined several on 7 Dec.

There is also a fail-open: the frontier profile fence passes when its environment variable is unset.

The register should record answers with source and date. Recording an answer must enable nothing: releasing a fence stays a separate, explicit owner step.

## Findings covered

| Finding | Severity | Report |
| --- | --- | --- |
| CLAUDE-gates-docs-005 | medium | `docs/review/CLAUDE-gates-docs.md` |
| CLAUDE-wallet-authority-013 | low | `docs/review/CLAUDE-wallet-authority.md` |
| CLAUDE-money-curve-012 | medium | `docs/review/CLAUDE-money-curve.md` (profile fence fails open when unset) |

## Files you may change (exactly)

- `docs/frontier/decisions.json`
- `docs/frontier/owner/decisions.json` (only if it exists after #12 is folded)
- `docs/frontier/ASSUMPTIONS.md`
- `scripts/frontier-gates.mjs`
- `packages/frontier-gates/src/decisions.ts`
- `packages/frontier-gates/src/profile.ts`
- `packages/frontier-gates/test/guards.test.ts`
- `packages/frontier/test/gate.test.ts`
- `packages/frontier/test/decision.synthetic.test.ts`
- `docs/audit/protected-changes.md` (new rows only)

## Steps

1. **Approved wording.** Take the approved answer text, source and date from the BLOOM map. Read it with `git -C /home/bark/code/BLOOM show main:docs/bark/recon-import/QUESTION-ANSWER-MAP.md`; do not modify BLOOM.
2. **Register state.** Add an `answered` state with `source` and `answeredOn`, plus a separate fence-release field that stays `false` everywhere.
3. **Gate reader.** Teach `scripts/frontier-gates.mjs` and `frontier-gates/src/decisions.ts` to read the new state. An answered question must not release any fence.
4. **Fail-open fix.** Make the profile fence fail closed when its variable is unset (money-curve-012).
5. **Tests.** Change the tests to compare against the reviewed register, not "all unanswered". Add the regression checks below inside existing top-level tests:
   - recording an answer leaves every fence closed;
   - an unset profile fails closed.
6. **Protected-change rows.** Add them as described below.

## Protected-path rules (this item changes protected code)

- For each changed protected region or whole-path seal, add exactly one row to `docs/audit/protected-changes.md`, in this format: `| <region id> | <new sha256> | self | <reason naming the finding IDs> | frontier review: pending |`. Compute the digest the way `scripts/check-protected.mjs` does.
- Never edit an existing row or `docs/audit/protected-regions.json`.
- `node scripts/check-protected.mjs` must pass.

## Repository constraints (bark-recon)

- These generated docs must not change: `docs/package-index.md`, `README.md`, `docs/review/attack-surface.md`, `docs/frontier-todos.md`, `docs/privacy-data-map.md`.
  - If `docs/state-of-the-project.md` (lines about decisions) is generated, regenerate it with its generator and add it to the commit only if Charlie's approval covers it. Otherwise stop and report.
- Do not add any of the following:
  - new top-level tests;
  - new exported names;
  - moved `process.env` or frontier-TODO lines.
- Do not touch `docs/handoff/`, `docs/env.md`, root `package.json`, `.github/` or `docs/audit/commit-scope.json`.

## DONE when

All of these pass, and `git status --porcelain` is empty afterwards:

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/frontier-gates/dist/test/*.test.js packages/frontier/dist/test/*.test.js
node scripts/frontier-gates.mjs
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- Finding IDs.
- "Wording approved by Charlie, 8 Dec 2026 (D1–D8)" and the BLOOM map SHA.
- The counts of answered, refined and unmatched questions.
- "No fence released."
- The rows added.
- The commands you ran and their results.
- "Same-model review only; not an audit."
