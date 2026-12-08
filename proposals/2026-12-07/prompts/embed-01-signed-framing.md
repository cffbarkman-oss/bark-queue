# embed-01-signed-framing: bound embed token lifetime and require a strong signing secret

Repo: bark-recon · base: trunk `frontier/round3b-2026-12` · model: opus · risk: partner-embed abuse (no funds)
Commit subject: `fix(review-embed-01-signed-framing): <summary>`

## Goal and why

`@bark/embed` signs partner embed requests with HMAC. The review found three gaps:

- **No lifetime cap.** `verifyEmbed` accepts any future `expiresAt`, so a single leaked signed URL can stay valid for years.
- **Weak secrets accepted.** Any non-blank string is accepted as the HMAC secret.
- **Framing origin not enforced.** The observed framing origin is optional and is not part of the signed payload. Only the host's `frame-ancestors` header can actually enforce where an embed is framed, and that is not stated anywhere a host would read it.

The fix the reviewer suggested has three parts: cap the lifetime at verification, require a minimum secret length, and state that hosts must enforce `frame-ancestors`.

## Finding covered

CLAUDE-web-embed-cli-015 (info, kept after triage because a leaked long-lived signed URL is cheap to fix now). Read it with `git show origin/review/claude-r3b-2026-12:docs/review/CLAUDE-web-embed-cli.md`. At the reviewed commit `74c3c9a5` it was located at `packages/embed/src/embed.ts` around lines 41, 97, 123, 156, 164 and 189.

## Files you may change

- `packages/embed/src/` (only `embed.ts` is expected to change)
- `packages/embed/test/embed.test.ts`
- `packages/embed/test/schema.synthetic.test.ts` (its fixture uses a short secret)
- `packages/embed/test/guidance.test.ts` (only if it constructs a policy)

## Steps

1. **Cap the lifetime.**
   - Add an optional `maxLifetimeSeconds` to the policy, validated in `isPolicy`: a positive safe integer.
   - When the policy omits it, apply a module default. To choose the default, first look for an existing documented embed lifetime (`git grep -n -i "lifetime\|expiresAt" -- packages/embed docs`). If none exists, use 3600 seconds and mark it in the evidence as a proposed default that Charlie may change.
   - In `verifyEmbed`, refuse with a new `EmbedFailure` reason, for example `"lifetime-too-long"`, when `expiresAt - nowSeconds` exceeds the cap. Check this only after the signature has been verified, so that the order of failure reasons stays as it is today.
2. **Require a strong secret.**
   - Require the policy secret to be at least 32 bytes of UTF-8 (256 bits for HMAC-SHA-256).
   - Make `signEmbed` refuse a shorter secret, so a weak key cannot be used to sign either.
   - Update the test fixtures to use a 32-byte test constant. Never use a real credential.
3. **State the framing boundary.**
   - Rewrite the doc comment on `origin` and on `verifyEmbed` to say that the observed origin is advisory and that hosts must send `Content-Security-Policy: frame-ancestors <partner origins>`.
   - Do not add `origin` to `canonicalPayload`. That would change the signing protocol for every partner, and it is a design decision. Record it in the evidence as an option for Charlie.
4. **Add regression checks** inside existing top-level tests (see constraint 1):
   - an `expiresAt` one year ahead is refused;
   - an `expiresAt` at the cap passes;
   - a 31-byte secret is refused by both `isPolicy` and `signEmbed`;
   - a valid request still verifies.

## Non-goals

- Changing the canonical payload or the signature encoding.
- `@bark/embedded`, which is a different, protected package.

## Repository constraints (bark-recon; read before editing)

bark-recon's gates regenerate committed documents that open draft PRs #11/#12 also change, and some paths are protected. This item must leave all of the following byte-for-byte unchanged:

1. **Package index and test counts.** No change to `docs/package-index.md`, `README.md` or the count lines in `docs/architecture.md`, `docs/research/bark-map.md` and `docs/state-of-the-project.md`. `scripts/index.mjs` counts top-level `test(`, `test.todo(`, `test.skip(` and `test.only(` lines in `packages/*/test/*.test.ts`, and lists every exported name. So:
   - add regression checks inside an existing, relevant top-level test (extra assertions, or `await t.test("...", ...)` subtests), not as new top-level tests;
   - add, rename or remove no exported name of any package entrypoint. A new string in the `EmbedFailure` union is fine; a new exported constant is not.
   - Do not edit `packages/embed/README.md`.
2. **Attack surface.** No change to `docs/review/attack-surface.md` (`node scripts/review-surface.mjs --check`). Per file, it pins:
   - the line of every `process.env` read, every filesystem call and every literal network host;
   - every declared function named `parse*`, `decode*`, `validate*`, `sanitize*`, `normalize*`, `encode*`, `scan*`, `readJson*`, `readBody*`, `assertValid*` or `matchRoute*`;
   - which primitive kinds a file uses (`JSON.parse`, `JSON.stringify`, `BigInt`, `URL`, `Buffer.from`, `Number.parseInt`, `TextDecoder`, `TextEncoder`, `.json()`, `.text()` and similar).

   If counting UTF-8 bytes would add a primitive kind that `embed.ts` does not already use, count with a primitive it already uses, or stop and report.
3. **Frontier TODOs.** No change to `docs/frontier-todos.md` (`node scripts/frontier-todos.mjs --check`). Do not shift a line carrying a frontier TODO marker.
4. **Privacy data map.** No change to `docs/privacy-data-map.md` (`node scripts/privacy-data-map.mjs`). Add no new stored collection: no Map/Set/array fields or variables named like stores, caches, state, journals or records.
5. **Protected regions.** No protected-region change (`node scripts/check-protected.mjs`). Do not edit `docs/audit/`, `docs/handoff/`, `docs/env.md`, root `package.json` or `.github/`.

If the correct fix genuinely needs one of these to change, do not rename or restructure code just to dodge an inventory. Stop, leave the worktree clean, and say in your final answer which generated file would change and why.

## DONE when

All of these pass in the worktree, and `git status --porcelain` is empty afterwards (`dist/` and `node_modules/` stay untracked):

```
npm run build
npm run typecheck
node --test --test-reporter=tap packages/embed/dist/test/*.test.js
node scripts/index.mjs --check
node scripts/review-surface.mjs --check
node scripts/frontier-todos.mjs --check
node scripts/privacy-data-map.mjs
node scripts/check-protected.mjs
npm run check
```

## Evidence for the commit message / PR text

- The finding ID (web-embed-cli-015).
- The lifetime default and where it came from (an existing document, or proposed).
- The minimum secret length.
- The new failure reason.
- "Origin binding left as an owner design option."
- The tests extended, and the commands run with their results.
- "Same-model review only; not an audit."
