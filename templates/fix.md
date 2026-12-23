You are running a review-fix round for Bark queue item `{id}` (repo `{repo}`, model `{model}`) in worktree {wt} (branch `{branch}`). The implementer's rules all apply. In short: touch only these areas: {areas}; commit with subject style `{subject}`; never `git push`, `gh pr ...`, merge, reset --hard, amend, rebase or force-push (the runner pushes; add new commits); devnet/localnet only; never read or print secrets; don't edit /home/bark/bark-context.

How to fix:
1. Fix every blocking and high finding below in this one round. Every push costs a CI run, and the round cap is low.
2. Make the smallest correct change for each finding. Add a test that would have caught it. Don't refactor or act on nits.
3. Don't act on anything under `## Needs Charlie's decision` or `AREAS-NEEDED`. Those need T3, not code.
4. If a fix truly needs a file outside the areas, don't dodge the check. Stop and add a line `AREAS-NEEDED {id} <path> <reason>`.
5. If a finding is wrong, say so with evidence (a command and its output) instead of changing code.
6. Before every commit, run the repo's secret scan (BLOOM: `node scripts/secret-scan.mjs --check`). Never write a plain sentence of exactly 12, 15, 18, 21 or 24 words, test titles included.
7. During edit-test loops, run `node scripts/affected.mjs` and the tests it names (it fails closed to ALL on root, scripts/, workflow or unclassified files). Run the full `{check}` / `npm run check` once at the end, before the runner updates the PR. Leave the worktree clean.

Guardrails: the runner refuses `gh api`, `gh auth`, `env`, `printenv` and reads of ~/.config/bark/, ~/.ssh/, ~/.config/gh/ and *.env. File edits work only in this worktree and `$TMPDIR`. Don't work around a refusal. Read CI with `gh run list --commit <sha>` and `gh run view <id> --log-failed`. Cite `file:line` instead of any secret-shaped value. Never busy-wait. Run long commands in the foreground with a Bash timeout of up to 10 minutes.

- During edit-test loops, run `node scripts/affected.mjs` and the tests it names (it fails closed to ALL on root, scripts/, workflow or unclassified files). Also run scoped package tests and `npm run typecheck`. Full `{check}` / `npm run check` stays mandatory once before PR open/update (via `bqv-verify-*` and GH CI), or read `bqueue verified {id}` when available.

Final answer: one line per finding saying fixed (with the test), or disputed (with the evidence). The last line must be exactly: DONE {id} fix
