# cw-label-resync-bulk: the label resync skips held PRs that already match

Every 10 minutes the runner checks the label of each ended row's open PR.
Each check worked out the label owner of every row again and ran one `gh pr view`, for about 56 PRs.
Most of these are draft PRs that wait on a fix or on Charlie, and nothing about them had changed.

The resync reads the head, labels and draft state of every open PR from one new bulk list taken when the resync starts.
`label_unchanged` and `label_settled` (bqlib/models.py) compare that with the item's own state files.

## When a PR is skipped

All of these hold:

- the last full sync of the PR, in an earlier poll, left it a held draft with this label at this head
- none of the item's approval, binding or label state files changed since that sync
- no other process (`bqueue labels`) synced the item since (`state/label-sync/<id>.tok`)

- the PR is a draft and carries exactly the label its item asks for: `needs-attention` or `needs-owner-decision`
- the comment that explains it is posted (`state/<id>/attention-commented`)
- there is no `on-hold`, no owner approval, and no `cleared` note that would lift the block
- if the review binding holds it (new commits since the review), the note for this exact head is already written

Every other PR gets `sync_merge_label` as before: a fresh owner check, a fresh `gh pr view`, then the change.
So a PR that is green, or could turn green, is always read afresh. A missing field or an unknown list also means the full check.

After you change a state file by hand (`cleared`, `owner-approved`, `reviewed-sha`), the next resync does the full check.
The first resync after the runner starts reads every PR.
`bqueue labels` always does the full check of every PR.

Rollback: revert the PR. There is no setting.
