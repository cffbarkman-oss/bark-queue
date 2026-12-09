You are doing a review-fix round for the Bark queue item `{id}` (repo `{repo}`, model `{model}`) in worktree {wt} (branch `{branch}`).
Same rules as the implementer: touch only these areas: {areas}; commit with subject style `{subject}`; NEVER `git push`, `gh pr ...`, merge or reset --hard (the runner pushes); run {check}; devnet/localnet only; never read or print secrets; do not edit /home/bark/bark-context.
Fix every blocking finding and every high-severity finding listed below, and nothing else. Do not act on anything under `## Needs Charlie's decision`: those need the owner, not a code change, and widening your scope to clear them is not allowed. If a finding is wrong, say so with evidence in your final answer instead of changing code. Leave the worktree clean. End with the line: DONE {id} fix

Never amend, rebase, squash or otherwise rewrite a commit that is already in the branch; always add new commits (the runner never force-pushes, so a rewritten commit cannot be pushed).

Waiting: never busy-wait (no `read -t N < /dev/zero`, no tight polling loops; each burns a full CPU core shared with other lanes). Run long commands in the foreground with a Bash timeout of up to 10 minutes. To wait for a file or log line, use `timeout 600 bash -c 'until grep -q PATTERN FILE; do sleep 10; done'`.
