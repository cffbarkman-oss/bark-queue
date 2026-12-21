# Money path list gaps and PR-file cache lows (queue-37)

Source: queue-37-p4-path-list (rf7-002, rev-bq-08 L1-L3 and N1, bq7-008, rf7-004); T3's reconciliation note t265u, 16 Dec 2026.
Code: `P4_RE`, `p4_skip`, `p4_money_paths`, `p4_money_areas` and `money_item` in `bqlib/models.py`; `pr_info`,
`_pr_files_uncached`, `pr_changed_files` and `pr_files_note_base` in `bqlib/github.py`. Probes: `tests/test_p4_paths.py`.
Since queue-33 the code of this row lives in those two bqlib modules; `bqueue.py` is only the entry point.

Read this note together with HOWTO.md, "One Fable review on every money PR (owner M10)" and "M10 at label time".

## New money paths

`P4_RE` (and so `money_item`, the P4 hold, M10, M11 pacing and the full-ci label) now also matches these paths:

| Path | Why it is money or authority code |
| --- | --- |
| `packages/server/` | API-key auth and scopes, launchpad idempotency keys, the conditional order and launchpad routes, and lamport sums. |
| `packages/rpc/` | The Solana JSON-RPC client with which chain evidence and settlement checks read signatures and transactions. |
| `packages/frontier/` | The shared fail-closed denial contract and gate of the pending frontier money work. |
| `packages/api/src/views/<view>/quote.ts` | The quote and consent views of the API contract (payer, recipient, fund classes). |
| `review-tests/server-api/` | The review tests of those server routes. |

`packages/frontier-*` was already on the list; `packages/frontier/` (no dash) was not, until now (L3). Paths that queue-32 puts in
`settings.fable_paths` (gates, protected regions, custody, risk, matching) are not repeated here. `tests/p4_trunk_packages.tsv`
lists the five paths in its queue-37 section, and `tests/test_p4_paths.py` checks each one.

## Files that never count as money (bq7-008)

A licence, notice or Markdown file is no money code, wherever it sits. `p4_skip` leaves out `docs/` paths as before, and now
any basename that is `LICENSE` or `NOTICE`, alone or with any suffix after `-`, `_` or `.` (`LICENSE-MIT`, `NOTICE.txt`,
the trunk's `LICENSE.raydium-docs-v1`), or that ends in `.md`. A name that ends in a source extension, in any case
(`LICENSE.ts`, `LICENSE_check.ts`, `NOTICE.JS`, `LICENSE.v1.json`; the list is `P4_SOURCE_EXT`), still counts.
A folder area never counts as skipped.
Gates and runner files stay out: `P4_RE` names none of them.

## The PR-file cache

- **L1, empty list:** when `gh pr diff --name-only` exits 0 with no file, `pr_info`'s `changedFiles` decides. A count above
  0, a count that is not a whole number of 0 or more, or no readable `pr_info` makes the answer unknown, so it counts as
  money (fail closed). Nothing is cached then, and the next call asks again. A count of 0 gives a definite `[]`.
  A readable answer without the field (only an older gh omits it) keeps the old `[]` reading, which
  `tests/test_bqueue.py` pins in its bq1-002 label probes; that file is outside this row's areas.
- **L2, retargeted PR:** `pr_info` now reads `baseRefOid` and `changedFiles` too. A cached list keeps the base it was read
  against. The read counts only when GitHub reports the same head and base before and after it. A cached list older than
  `gh_poll_seconds` is checked with one `pr_info` read: another base, or no readable base, reads the files again. The label
  step already reads `pr_info`; it passes that base to `pr_files_note_base`, so a retarget is seen at once there.
- The cache dict key stays `(url, head)`, because older probes pin that shape; the base is the third field of the entry.
- **N1, known-red lists:** the cached CI answer `ci-<head12>...` was already tied to `known_trunk_red_gates` and
  `known_trunk_red_lines` by queue-17 (`known_red_tag`, kept in the `.known` file beside it). The needs-attention reason
  `ci-<head>` now carries the same tag too. So new lists write the note again, and `bqueue recheck` clears the new form.
  A changed list therefore also posts one new needs-attention comment on every PR whose CI is red. A reason written before
  queue-37 (the same head and waivers, no tag) takes the tag quietly, so the upgrade itself posts nothing.

## For T3: who reviews a money item (rf7-004)

Older text says M10 applies "whatever the routing". That is not what the runner does. The runner follows owner R2: the
automatic M10 Fable seat is off while `settings.review_same_model` is true (`m10_seat_on`). OpenCode money items still get
Gemini Argon plus Opus. One exception: an Astra (codex) item on money paths keeps the Fable seat (queue-65, Gate B).
The code comment in `reviewers_for` that said "whatever its routing" now names R2. Read M10 in HOWTO.md with that limit.

## Not verified here

- The probes fake GitHub. No live PR was retargeted, and no real `changedFiles` count was read from GitHub.
- The auto-refill money check (`REFILL_MONEY_PATHS` in `bqlib/refill.py`) uses only the fixed paths of `P4_RE`. So a parent area
  such as `packages/api/` is not refused for the quote views; that refill file is outside this row's areas.
