# fold-14-r3b-waivers: continuation of PR #14 for owner pick A3

Repo: bark-recon · branch `review/claude-r3b-2026-12` (PR #14) · model: Opus 5.5 high
Commit subject: `fix(review-fold-14-r3b-waivers): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first, including "Owner decisions 9 Dec 2026 (morning picks A1-C7)"). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet sends, no real funds, never print or copy credentials, no sign-ups and no spend. Do not change any fee amount, rate or split (7 Dec 17:22; F-all 8 Dec).

The runner skips the implement step on this continuation: a fresh review runs first and checks the requirement below, and fix rounds make the change. Never amend, rebase or force-push.

## Owner decisions already made (do not raise them again)

- **A2 (9 Dec):** T3 re-created the two fold commits as `fix(review-fold-14-review-r3b): …` with identical trees (old head archived as `refs/tags/archive/pr14-before-a2-33aab05a`). Gate 11 must now pass on every commit of #14.
- **A3 (9 Dec), one-off waiver like N2/A6:** add exactly two entries to `config/secret-scan-allowlist.json` and exactly four to `docs/url-allowlist.json`, each with a reason naming "owner 9 Dec A3 (bark-recon #14)":
  - secret scan: the public Ed25519 small-order point in `review-tests/wallet-authority/CLAUDE-wallet-authority-006.review.test.mjs:18` (tree and history), and the 12-word test title in history commit `025a3ba1` (`review-tests/decoders/CLAUDE-decoders-003.review.test.mjs:20`). Use the digests the fold recorded in its last commit message (`git log -1 --format=%B origin/review/claude-r3b-2026-12`).
  - urls: `evil.example`, ``api.jup.ag` `` (with the trailing backtick), ``api.mainnet-beta.solana.com` `` (with the trailing backtick) and `127.0.0.1:`, exactly as `scripts/urls-check.mjs` reports them today. A later item (`ci-urls-host-parse`) fixes the parser and removes the three quirk entries.
- Do not reword any finding text (G8). Do not touch `review-tests/` or `docs/review/`.

Source: `/home/bark/code/bark-queue/reviews/fold-14-review-r3b.round0.r2.md` ("Needs Charlie's decision" items 2 and 3).

## DONE when

On the branch head: `npm run build`, then `node scripts/secret-scan.mjs --check` (or the secret-scan gate in `npm run check`), the urls gate, the selftest gate and gate 11 (commit scope) pass; `npm run check` shows only the known trunk line. Known pre-existing red gate on the trunk: protected-regions `whole:packages/execution/` (expected `36d18efa…`, got `49e2780e…`) until PR #52 merges. If `npm run check` fails only on that line, say so in the PR text and do not fix it here. Any other gate that is green on `origin/frontier/round3b-2026-12` and red on your branch is yours to fix, or an owner question if no change inside your files can clear it.

## Evidence for the commit message / PR text

- The finding IDs closed (and any left open, with why).
- What changed, file by file, and the commands above with their results.
- "Same-model review only; not an audit; nothing here is cleared for real funds."
