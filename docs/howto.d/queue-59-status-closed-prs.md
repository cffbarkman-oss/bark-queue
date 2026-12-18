# queue-59: closed PRs leave Charlie's decision list

T3 found this in the audit of 17 Dec 2026.
STATUS.md listed 11 closed BLOOM PRs as open questions.
They sat under "Waiting for Charlie's decision".
The PRs were #121, #145, #157, #174, #183, #184 and #185.
Also #186, #190, #233 and #270.
Each was closed as superseded.
A recreate or continuation of it had merged.
The list took every row whose merge signal asks Charlie.
It never checked that the PR was still open.
So Charlie was sent to questions nobody needs answered now.

## What changed

`render_status` (bqlib/status.py) now asks `pr_known_closed` about each listed PR.
A PR leaves the list once it is known closed.
Knowing means GitHub answered `CLOSED` or `MERGED`.
Three records keep such answers.
Calls the runner makes anyway fill them.

- `_final_prs` is the label resync's record.
- `_pr_state` keeps the queue-53 successor walk's answers.
- `_merged` keeps the `MERGED` answers of `pr_merged`.

The label resync (`resync_labels`) runs `gh pr view` per PR.
It reads the PR of each `done` or `done-blocked` row.
A PR shared by two rows is read once.
Once GitHub says the PR is not open, it is recorded.
The merge-now list records closed PRs too.
The resync runs in the first pass after a start.
Then it runs every `label_resync_seconds` (600 s).

`_final_prs` alone covers the 17 Dec case.
On 18 Dec, those 11 PRs had 12 rows.
All were `done-blocked`; two rows share #184.
So the resync reads each of those PRs.

A fresh `OPEN` answer beats all three records.
It means the PR was reopened.
An answer is fresh in two cases.

- This pass's open-PR lists name the PR.
- Or `_pr_state` said `OPEN` within `pr_merged_ttl_seconds`.

The brake counts with those same lists.
They match by repo and PR number.
So case or a trailing slash does not matter.
`pr_state` itself trusts an answer for `pr_merged_ttl_seconds` (120 s).

Anything else is unknown, and the PR stays listed.
No answer yet is unknown.
So are a gh failure, a timeout and a refused call.
So is an error inside the check.
Better a stale line than a hidden question.

One line under the list counts hidden PRs, for example:

    2 closed or merged PR(s) with an unanswered question are hidden.

Their rows stay in the status table below.
With nothing hidden, the section is exactly as it was.
If all are hidden, the header and the line still show.
Only rows that ask Charlie count.
A PR shared by two rows counts once.

## What it never does

- It makes no gh call.
- `render_status` only reads the records above.
- The calls that fill them run as before.
- The resync never asks about a recorded PR again.
- So each closed PR costs one read per runner process.
- It writes no state file.
- It changes no label, merge signal, brake count or gate.
- The Brake line still counts open PRs with owner-wait labels.

It never hides a PR just because a list lacks it.
A list can be older than the PR.
`gh pr list` stops at 200 PRs.
A URL can be written another way.
A pass reads no list for a repo without queued rows.
The brake's fallback list (`last_open_prs`) can be hours old.
So that list never counts as open.

## Timing

A PR closed while the runner runs stays listed a while.
The next resync reads it, at most `label_resync_seconds` later.
A reopened PR comes back in the next pass whose list names it.
That needs a queued row in its repo.
A fresh `OPEN` answer of the successor walk also does it.
Failing both, it comes back after the next runner restart.
The first resync then reads it as open.

## How to undo it

Revert this PR's commit on main.
Then restart the runner the usual way, so it loads the old code.
From its next pass the list names every `needs-owner-decision` PR again.
Nothing on disk needs undoing.
No state file, setting or label was added.

Code: `bqlib/status.py` (`pr_known_closed`, `open_pr_keys`, `_pr_key`, `render_status`, `_loop_once`).
Tests: `tests/test_status_closed_prs.py`.
