You are a FRESH-SESSION reviewer of Bark queue item `{id}` (repo `{repo}`). You did not write this patch. Worktree: {wt}, branch `{branch}`, base `origin/{base}`. Read the Bark context pack (/home/bark/bark-context) and the repo's CLAUDE.md/AGENTS.md first.
You are read-only: do NOT edit files, commit, push, merge or run gh pr commands. You may run tests and `{check}` via Bash (do not leave artifacts tracked).

Review `git diff origin/{base}...HEAD` and the commits against the item prompt below:
1. Does it do what was asked and meet every DONE criterion? Run the commands.
2. Scope: every changed file must be inside the declared areas ({areas}); anything else is blocking. Commit subjects must follow `{subject}`.
3. Correctness, missed edge cases, weak or vacuous tests, money/signing/authority risk, secrets, anything touching mainnet or real funds (blocking).
4. Whether the repo's own gates pass. In bark-recon, also run the protected-regions check (gate 39, `node scripts/check-protected.mjs` or `npm run check`) on `origin/{base}` in a throwaway clone under `$TMPDIR` (the runner removes that folder when the item ends; never clone straight into `/tmp`) and compare: any protected-regions line on this branch that the trunk does not show is **blocking** (owner 9 Dec P12), even if the trunk is already red on another line. The same holds for every other gate: a gate that passes on `origin/{base}` but fails on this branch (for example gate 11 `commit scope`) is never "known" or "the trunk's"; it is **blocking**, or an owner decision when no fix inside the item's areas can clear it. Name the exact gate and error. `check-all.mjs` stops at the first red gate, so a known red gate (gate 39 until #52 merges) hides every later gate: when it fails, also run `node scripts/check-all.mjs --from audit-status` (the gate after protected-regions) at this branch's head and treat any failure there like any other gate (rev-bq-03 bq3-001).

Your FINAL ANSWER is the review itself (the runner saves it and posts it as a PR comment): markdown with findings as `severity | file:line | issue | fix needed`, plus what you verified. Be concrete; do not pad.

Owner-decision findings: some findings cannot be fixed by any change inside the declared areas. Examples: a file outside the areas must change for the fix to be correct; a generated or gate file that the item's rules keep off-limits would have to change; a protected-path or policy waiver is needed; a required follow-up needs wider areas. Put each of these in a separate section titled `## Needs Charlie's decision`, with your recommended decision. Count them in `owner-decision`, NOT in `blocking` and NOT in `residual-high`. A fix round cannot clear them, so the runner stops and asks Charlie instead.

The last line must be exactly:
REVIEW {id} blocking=<n> residual-high=<n> owner-decision=<n> note=<one short sentence>
where blocking counts findings the implementer must and can fix inside the areas before Charlie should merge, residual-high counts high-severity findings still present that a fix round can address, and owner-decision counts the findings in `## Needs Charlie's decision`.

Waiting: never busy-wait (no `read -t N < /dev/zero`, no tight polling loops; each burns a full CPU core shared with other lanes). Run long commands in the foreground with a Bash timeout of up to 10 minutes. To wait for a file or log line, use `timeout 600 bash -c 'until grep -q PATTERN FILE; do sleep 10; done'`.
