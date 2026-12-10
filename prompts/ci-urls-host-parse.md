# ci-urls-host-parse: URL gate: strip a trailing backtick or port colon from hosts, and drop the three quirk allowlist entries #14 added

Repo: bark-recon · base: `frontier/round3b-2026-12` · model: Haiku 5.5 high · risk: normal
Commit subject: `ci(ci-urls-host-parse): <summary>`
Depends on: fold-14-r3b-waivers (merged first).

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

## Why

Owner pick A3 (9 Dec): #14 added four URL allowlist entries exactly as the parser reported them; three exist only because the host regex in `scripts/urls-check.mjs` keeps a trailing backtick (``api.jup.ag` ``, ``api.mainnet-beta.solana.com` ``) or the colon of `http://127.0.0.1:<port>` (`127.0.0.1:`). Source: `/home/bark/code/bark-queue/reviews/fold-14-review-r3b.round0.r2.md` item 3.

## What to do

1. Write the failing test first in the new file `scripts/urls-check.synthetic.test.mjs` (Markdown text with a backticked URL and a `127.0.0.1:<port>` URL must yield the bare host).
2. Fix the host extraction; no other behaviour changes (every host the gate rejects today for a real reason is still rejected).
3. Remove the three quirk entries from `docs/url-allowlist.json`; keep `evil.example` and `api.jup.ag` (bare). Run the urls gate on the whole tree.
4. If the new test file must be wired into a gate list outside these files, list it under "Needs Charlie's decision" instead.

## Files you may change (exactly)

- `scripts/urls-check.mjs`
- `scripts/urls-check.synthetic.test.mjs`
- `docs/url-allowlist.json`





## Repository constraints (bark-recon; read before editing)

bark-recon's gates regenerate committed documents that open draft PRs #11/#12 also change. Unless this prompt lists one of them in "Files you may change", leave all of these byte-for-byte unchanged:

1. `docs/package-index.md`, `README.md` and the count lines in `docs/architecture.md`, `docs/research/bark-map.md`, `docs/state-of-the-project.md` (`node scripts/index.mjs --check`, `node scripts/counts.mjs --check`). `scripts/index.mjs` counts top-level `test(`, `test.todo(`, `test.skip(`, `test.only(` lines in `packages/*/test/*.test.ts` and lists every exported name. So add new checks **inside an existing, relevant top-level test** (extra assertions or `await t.test("...", ...)` subtests), not as new top-level tests, and add, rename or remove no exported name. A brand-new test file adds tests to the index: only create one where this prompt says so.
2. `docs/review/attack-surface.md` (`node scripts/review-surface.mjs --check`): it pins per-file lines of `process.env` reads, filesystem calls, network hosts, `parse*`/`decode*`/`validate*`-style function declarations and primitive kinds.
3. `docs/frontier-todos.md` and `docs/test-todos.md`: do not shift a line carrying a frontier TODO marker or a `test.todo`.
4. `docs/privacy-data-map.md`: add no new stored collection.
5. Never edit `docs/handoff/`, `docs/env.md`, root `package.json`, `.github/` or `docs/audit/commit-scope.json` unless listed below.
6. A new URL host in any doc must already be in `docs/url-allowlist.json` (the urls gate); otherwise leave the URL out or raise it under "Needs Charlie's decision".

If the correct change genuinely needs one of these to change, do not restructure code to dodge an inventory. Stop, leave the worktree clean, and put it under "Needs Charlie's decision" in your final answer.

Never amend, rebase, squash or force-push; always add new commits.

## DONE when

All of these pass in the worktree (except the known red line below), and `git status --porcelain` is empty afterwards:

```
npm run build
npm run typecheck
node --test scripts/urls-check.synthetic.test.mjs
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/check-protected.mjs
npm run check
```

Known pre-existing red gate on the trunk: protected-regions `whole:packages/execution/` (expected `36d18efa…`, got `49e2780e…`) until PR #52 merges. If `npm run check` fails only on that line, say so in the PR text and do not fix it here. Any other gate that is green on `origin/frontier/round3b-2026-12` and red on your branch is yours to fix, or an owner question if no change inside your files can clear it.

## Evidence for the commit message / PR text

- The finding IDs closed (and any left open, with why).
- What changed, file by file, and the commands above with their results.
- "Same-model review only; not an audit; nothing here is cleared for real funds."
