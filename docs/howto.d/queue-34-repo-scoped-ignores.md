# queue-34: overlap ignores keyed by repo; stricter adoption of an existing PR

Findings: rev-bq-01 bq1-008 and bq1-016. Code: `bqlib/overlap.py` (`ignore_ref`, `overlap_ignores`, `ignore_files_of`,
`pr_repo`, `ignore_key_warnings`, `overlap_blocks`), `bqlib/models.py` (`open_pr`, `adoptable_pr`, `PrAdoptRefused`),
`bqlib/cli.py` (`cmd_add`). Probes: `python3 -I tests/test_repo_scoped_ignores.py`.

## How an ignore names a PR now

| Setting | New form | Bare number (old form) |
|---|---|---|
| `overlap_ignore_prs` | `["bark-recon#14", "BLOOM#66"]`, or `["*"]` | read as `bark-recon#<n>` |
| `overlap_ignore_by_item` values | `{"queue-65b-*": ["bark-queue#58"]}`, or `["*"]` | read as `bark-recon#<n>` |
| `overlap_ignore_files` keys | `{"bark-recon#12": ["docs/audit/protected-changes.md"]}` | `"12"` is read as `bark-recon#12` |

- `<repo>` is the key in `repos.json` (`bark-recon`, `BLOOM`, `bark-queue`), with the same spelling and case.
- A ref skips only that repo's PR. A bark-queue item is no longer let past bark-queue #14 by a `14` meant for bark-recon.
- A bare number was the form of every old value, and those were written for bark-recon. It still works for bark-recon, never
  for another repo. The runner logs one deprecation line per settings key in `logs/runner.log`. Other commands print it on
  stderr, so `bqueue plan-check --json` stays valid JSON.
- An entry that is neither form (`"#14"`, `"bark-queue#x"`, `true`, `14.0`) ignores nothing and is logged once. It fails
  closed: the item waits, it never runs beside a PR it overlaps. Keys of `overlap_ignore_by_item` that start with `_` are notes.
- `bqueue add` warns when an entry of a pattern that matches a new row names another repo or a repo not in `repos.json`. A bare number
  counts as bark-recon here too.

## What T3 must rewrite in the live settings file

The tracked `settings.json` defaults are migrated. The live file is not: rewrite these keys there.

- Stop-gap, safe at once: set `"overlap_ignore_prs": []`. The live `[14, 10]` names the old bark-recon #14 and #10. They gate no
  open work now. Until this PR merges, the bare numbers also hide bark-queue #14 and #10 from every bark-queue item.
- After the merge: `"overlap_ignore_files": {"bark-recon#12": ["docs/audit/protected-changes.md"]}`.
- After the merge, every `overlap_ignore_by_item` entry whose row is not in bark-recon: until rewritten, those rows wait on
  the PR they were let past (fail closed, nothing runs in parallel by mistake). The repo of each entry below is the repo of the
  rows its pattern matches in `queue.tsv`, `queue-held.tsv` and their backups on 20 Dec 2026:
  - bark-queue: `queue-22-pr1-mustfix` and `queue-23-owner-ok-ci-gate` (#1, #2); `queue-bloom-subjects-after-import` and
    `queue-bloom-fix3` (#2, #5); `queue-08b-scan-linear` (#5); `live-reconcile-b` (#8); `queue-10b-trunk-base-pin` (#11);
    `queue-30-fix1` (#15); `queue-47b-areas` and `queue-47c-areas` (#30); `queue-46b-areas` (#31); `queue-48b-repin-v2` (#33);
    `queue-51c-regstale-fix1` (#36); `queue-53b-dead-successor-wait` (#41); `queue-62-areas-settled-registers` (#49);
    `queue-61b-fix-symlinks` (#53); `queue-65b-gate-b-and-codex-isolation` (#58, #59).
  - BLOOM: `spec-66-*` (#66); `spec-evm-fee-disclosure-fix3` (#94); `rpc-01c-fix3` (#62); `gates-04b-dispatch-lane` (#12, #56,
    #62); `tests-01-fix1` (#12, #56, #62, #82); and from `prot-13b-test-pins` down to `alpha-01b-merge-main-ci-green` in
    file order, every entry that is not in the bark-queue list above and not a `_..._note` key.
  - bark-recon (a rewrite only drops the deprecation line): `rf-*`, `ci-01-handoff-index-gate`, `gate-11b-*`, `prot-*`,
    `rpc-*`, `secrets-01-fix3`, `test-runner-01-fix3`, `docs-06-fix3`, `rev-fable-prot-*`, `gate-licence-r2`,
    `secrets-01-fix4`, `import-05-tree-hygiene-archive-buffer`, `import-02c-repin-bloom-sources`, `ci-urls-fix1`,
    `lic-02-own-manifests-unlicensed`, `lic-02b-deps-mutation-fix`, `lic-02c-protected-manifests-unlicensed`,
    `gate-secret-scan-fix1`, `spec-bnb-fix3`.
  - `prot-*` and `rpc-*` match rows in BLOOM too. Their #11 and #12 were the bark-recon fold PRs, so they stay bark-recon.
  - `fold-*` and `rev-fable-fold-*` keep `["*"]`.
- Entries of rows that are done can simply be deleted instead.

## open_pr: adopting a PR that already exists

When `gh pr create` fails, `open_pr` lists the open PRs of the item's head branch with `url,baseRefName,headRepositoryOwner`.
It adopts one only when all of these hold:

1. its base is the item's base;
2. its head is in the repo owner's account (case-insensitive), so a fork's branch of the same name is never ours;
3. no other item records its URL in `state/<other>/pr`. One exception is a continuation: a row whose `adopt` column
   names this branch may share the PR of an item that recorded the same branch (fold-11b on fold-11's PR, queue-42).
   Without it every continuation would fail at this step. A holder with no recorded branch does not qualify.

When an open PR exists but none qualifies, or two do, the item fails and adopts nothing. Its note reads
`worker error: draft PR not created and none adopted: <url> targets <base>, not <base>` (or `comes from <owner>, not owner <owner>`, or
`is recorded by <items>`). The `worker error:` prefix comes from `run_item`'s handler in `bqlib/agents.py`. That file
is outside this item's areas. An unreadable or failed list, or an empty one, still ends as `draft PR creation failed`.

## What stays unverified

- No live run. The probes use a fake `gh`. The shape of `headRepositoryOwner` (an object with `login`) is gh's documented
  one, and this item has never read it from a live call. An answer without `login` fails closed (nothing adopted).
- The live settings file is not touched, so the rewrite above is T3's step.
