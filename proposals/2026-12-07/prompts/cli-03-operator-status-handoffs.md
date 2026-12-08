# cli-03-operator-status-handoffs: `bark-recon status` must work on the real tree

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: volume · risk: operator tooling (fails closed today)
Commit subject: `fix(review-cli-03-operator-status-handoffs): <summary>`

**HOLD: volume model not set up.** Routine work for the OpenCode volume model, with review by Opus. It waits until `opencode auth list` shows a login on the server.

## Goal and why

The operator status command checks that handoff records are complete. It does this against a fixed allow-list of non-index files in `docs/handoff/`. That list is missing:

- `PR-ROUND3.md`
- `WAVE4-REVIEW-CHECKLIST.md`
- `WAVE4-STATUS.md`

All three exist in the tree. As a result, on the trunk, `node packages/cli/dist/src/entry.js status` exits 1 and prints "Latest handoffs: unknown". The tests use synthetic trees, so they did not catch this.

## Finding covered

CLAUDE-web-embed-cli-009 (low) in `docs/review/CLAUDE-web-embed-cli.md`. Location: `packages/cli/src/operator-status.ts:308`.

## Files you may change (exactly)

- `packages/cli/src/operator-status.ts`
- `packages/cli/test/operator-status.synthetic.test.ts`

## Steps

1. Replace the fixed allow-list with a rule the tree already follows. For example, derive the allowed non-index files from what `docs/handoff/INDEX.md` lists, or accept any `*.md` file that the index links to. Read `docs/handoff/INDEX.md`, but do not edit it: it is generated and shared with open PRs.
2. Keep failing closed when a handoff record that the index names is genuinely missing.
3. Add one check that runs against the real repository tree, inside an existing top-level test (see constraint 1). It asserts that `status` does not report "Unavailable records" for the current tree.
4. Run `node packages/cli/dist/src/entry.js status` after building, and record its exit code and its "Latest handoffs" line.

## Repository constraints (bark-recon; read before editing)

1. **Package index.** Leave `docs/package-index.md` and `README.md` unchanged.
   - Add no new top-level `test(`, `test.todo(`, `test.skip(` or `test.only(` lines.
   - Add, rename or remove no exported name.
2. **Attack surface.** Leave `docs/review/attack-surface.md` unchanged.
   - Add no new kinds of filesystem call, parser-named declarations or primitive kinds in `operator-status.ts`, unless that file already uses them.
   - Run the check to confirm.
3. **Frontier TODOs and privacy map.** Leave `docs/frontier-todos.md` and `docs/privacy-data-map.md` unchanged.
   - Do not move frontier TODO lines.
   - Add no stored collections.
4. **Protected and shared paths.** Make no protected-path change. Do not touch `docs/audit/`, `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`.

If a generated doc would change, stop and report which one.

## DONE when

All of these pass, and `git status --porcelain` is empty afterwards:

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/cli/dist/test/operator-status.synthetic.test.js
node packages/cli/dist/src/entry.js status
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

`node packages/cli/dist/src/entry.js status` must exit 0 on the trunk tree.

## Evidence for the commit message / PR text

- The finding ID.
- The new rule.
- Before/after exit code and "Latest handoffs" line.
- The commands run and their results.
- "Same-model review only; not an audit."
