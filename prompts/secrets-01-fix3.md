# secrets-01-fix3: continuation of PR #44 (`secrets-01-scan-shape-coverage`)

Repo: bark-recon · branch `queue/secrets-01-scan-shape-coverage-2026-12-08` (PR #44) · model: Opus 5.5 high
Commit subject: `ci(secrets-01-fix3): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials. Never amend, rebase or force-push. Only fix what the findings below name; do not widen the areas. If a finding cannot be fixed inside the declared areas, put it in a `## Needs Charlie's decision` section instead of editing outside them.

The runner skips the implement step on this continuation: a fresh review runs first, and fix rounds make the change.

## Why this item exists

PR #44 used its 2 fix rounds and still has blocking and medium findings (round 2, two reviewers). Nobody owned the remaining findings; this item does (owner 9 Dec 21:04, give every needs-attention PR an owner).

## Do (source: `/home/bark/code/bark-queue/reviews/secrets-01-scan-shape-coverage.round2.md and reviews/secrets-01-scan-shape-coverage.round2.r2.md`)

1. Close the BLOCKING finding: an earlier unquoted assignment value swallows a following credential (form bodies, `{apiKey:...}`, YAML flow); an unquoted value that starts with `{` or runs past `&` must stop there. Say it in `docs/runbooks/secret-scan.md`. (A tested in-area fix adds 0 tree findings per the reviewers.)
2. Typed 32-byte seed declarations are missed (`const seed: Uint8Array = Uint8Array.from([...])`, `const seed: number[] = [...]`, Rust `const SECRET_KEY: [u8; 32] = [...]`, `let seed: [u8; 32] = [...]`): detect them and document it.
3. The regex cost is quadratic (a 200 KB base64url line takes ~3 s against 34 ms on trunk; 20 KB hyphen or dot lines 0.5-1.9 s): make the scan linear on these inputs and add a timing guard test with a generous bound.
4. The out-of-range control test is vacuous (a mutant `byteValue` = `\d{1,3}` passes 8/8): use a 64-element array or a labelled key so the control really fails on the mutant.
5. Low: public keys in byte form (`new PublicKey([32 bytes])`, `{ pubkey: [...] }`) must not be reported as secrets; a placeholder word followed by random text (`password = "test_<32 hex>"`) must not count as a placeholder (say so exactly in the runbook).

## DONE when

Every finding above is fixed or listed under `## Needs Charlie's decision`; the repo's checks that ran before still pass on the branch head (the only allowed red line is the trunk's known protected-regions line). Evidence in the commit message: finding IDs closed, files changed, commands run with results. "Same-model review only; not an audit; nothing here is cleared for real funds."

---

# ORIGINAL ITEM PROMPT (secrets-01-scan-shape-coverage)

# secrets-01-scan-shape-coverage

Repo: bark-recon · base: `frontier/round3b-2026-12` · model: hard (Kimi K3.1 Pro) · review: Gemini Argon plus Opus 5.5 high (auth/key-adjacent)
Commit subject: `ci(secrets-01-scan-shape-coverage): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

`/home/bark/code/bark-queue/reports/2026-12-08/research-08-secret-and-env-handling-audit.md` F1/F2: the scanner misses `bk_` keys, hex-64/128 private keys, 32/64-byte array literals (single and multi-line: Solana keypair JSON), credential assignments, credential-bearing URLs (`api-key`, `token`, userinfo) and base58 32-44 strings in key-like contexts.

## Required behaviour

1. Add each shape with **synthetic** positive and negative controls in the existing synthetic test (generate fake values in the test; never paste a real-looking key into a committed file outside the test's generator).
2. Keep false positives low: base58 only in key-like contexts (assignment to `*key*`, `*secret*`, `*seed*`, keypair JSON); public program IDs and mints in fixtures must not trip it (run it on the repo).
3. Document the residual limits in `docs/runbooks/secret-scan.md`.

## Repository constraints (bark-recon; read before editing)

bark-recon's gates regenerate committed documents that open draft PRs #11/#12 also change. Unless this prompt lists one of them in "Files you may change", leave all of these byte-for-byte unchanged:

1. `docs/package-index.md`, `README.md` and the count lines in `docs/architecture.md`, `docs/research/bark-map.md`, `docs/state-of-the-project.md` (`node scripts/index.mjs --check`, `node scripts/counts.mjs --check`). `scripts/index.mjs` counts top-level `test(`, `test.todo(`, `test.skip(`, `test.only(` lines in `packages/*/test/*.test.ts` and lists every exported name. So add new checks **inside an existing, relevant top-level test** (extra assertions or `await t.test("...", ...)` subtests), not as new top-level tests, and add, rename or remove no exported name. A brand-new test file adds tests to the index: only create one where this prompt says so.
2. `docs/review/attack-surface.md` (`node scripts/review-surface.mjs --check`): it pins per-file lines of `process.env` reads, filesystem calls, network hosts, `parse*`/`decode*`/`validate*`-style function declarations and primitive kinds.
3. `docs/frontier-todos.md` and `docs/test-todos.md` (`node scripts/frontier-todos.mjs --check`, `node scripts/test-todos.mjs --check`): do not shift a line carrying a frontier TODO marker or a `test.todo`.
4. `docs/privacy-data-map.md` (`node scripts/privacy-data-map.mjs`): add no new stored collection.
5. Never edit `docs/handoff/`, `docs/env.md`, root `package.json`, `.github/` or `docs/audit/commit-scope.json` unless listed below.

If the correct change genuinely needs one of these to change, do not restructure code to dodge an inventory. Stop, leave the worktree clean, and put it under "Needs Charlie's decision" in your final answer (the item then waits until #11/#12 are folded).

## DONE when

All of these pass in the worktree (except the known red gates named below), and `git status --porcelain` is empty afterwards (`dist/` and `node_modules/` stay untracked):

```
npm run build
npm run typecheck
node --test scripts/security-scan.synthetic.test.mjs
node scripts/secret-scan.mjs
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/check-protected.mjs
npm run check
```

Known pre-existing red gates on the trunk: the CI-schema runner pin (`scripts/ci-workflow-schema.mjs` expects `ubuntu-latest`; fixed by `ci-02`) and the handoff index (fixed by `ci-01`, PR #32). If `npm run check` fails only on those, say so in the PR text; do not fix them here.

## Evidence for the commit message / PR text

- The finding IDs closed (and any left open, with why).
- What changed, file by file, and the commands above with their results.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

