# Fragment areas: shared append-only files become one file per item (queue-31)

Sources: T3 (owner-delegated), 12 Dec 2026 19:50 (this item, an explicit exception to t269); BLOOM #125 (new protected-change rows
go to `docs/audit/protected-changes.d/<item-id>.md`; the shared file is frozen history). Code: `bqlib/tsv.py` (the mapping,
`areas_of`, `write_areas_file`), `bqlib/agents.py` (`build_prompts`), comments in `bqlib/overlap.py`. Probes:
`tests/test_fragment_areas.py`.

## Why

Most overlap waits came from shared append-only files: 49 BLOOM rows named `docs/audit/protected-changes.md` (35 of them
queued), and bark-queue items named `HOWTO.md`. The runner serialised every item that named the shared file: overlap, the
O1 rule (`never_parallel_files`), the fan-in count and plan-check all saw the same path.

## The setting

`settings.fragment_areas` = `{repo: [{"shared": path, "fragment": pattern with {id}, "active_when": path}]}`, with two optional
keys: `how` (a hint added to the prompt line, `{id}` filled in) and `what` (the word for what goes in the file, default `Rows`).
The tracked `settings.json` seeds:

| Repo | Shared file | Fragment | Active when on `origin/main` |
|---|---|---|---|
| BLOOM | `docs/audit/protected-changes.md` | `docs/audit/protected-changes.d/{id}.md` | `docs/audit/protected-changes.d/README.md` |
| bark-queue | `HOWTO.md` | `docs/howto.d/{id}.md` | `docs/howto.d/README.md` |

Without the key the runner uses the same two rows built in (`FRAGMENT_AREAS_DEFAULT`), so a live `settings.json` that keeps its
own rows still gets them. A key that is there wins: a repo it leaves out has no mapping. A row whose fragment has no `{id}`, or
equals its shared file, is ignored (two items would share one file again).

**Active:** a mapping counts only while `active_when` exists on `origin/<trunk>` of the repo checkout in `repos.json`
(`git cat-file -e`). The answer is kept in memory for 5 minutes (`FRAGMENT_TTL`); a checkout git cannot read counts as
inactive and is asked again after 1 minute. Inactive means the behaviour from before this item, so nothing loosens when the
checkout is missing. The runner does not fetch for this; it reads the `origin/main` its other steps fetched.

## What changes while a mapping is active

For every item of that repo (an item id that is a plain file name):

1. **Areas.** `areas_of(item)` replaces the shared path by the item's own fragment path. Overlap with running items and open
   PRs, the fan-in count, plan-check (b) and the O1 rule all use it, so two protected items run in parallel. An area that still
   covers the shared file, such as `docs/audit/` or a glob, is not rewritten and still serialises as before. Areas from a
   queued row that still lists the shared file are mapped at run time; nobody edits `queue.tsv`.
2. **Gate-11 scope.** `write_areas_file` (`state/commit-scope-areas.tsv`, the copy BLOOM's commit-scope gate reads) adds the
   item's own fragment to its row, after the declared areas. Another item's fragment is never added.
3. **Implement and fix prompts.** When the item's declared areas name the shared file, or its prompt mentions it (path or file
   name), the item prompt starts with one line, before the gate-11 subject note:
   `Runner note (queue-31): Rows for docs/audit/protected-changes.md go into docs/audit/protected-changes.d/<id>.md only
   (BLOOM: node scripts/register-self-row.mjs --id <id> <region> <sha256> "<reason>"); never edit docs/audit/protected-changes.md,
   except to undo this PR's own earlier change to it (`git checkout origin/<base> -- docs/audit/protected-changes.md`, in a new
   commit, with those rows moved into docs/audit/protected-changes.d/<id>.md).`
   The areas these prompts name (`{areas}` in the templates) carry the fragment instead of the shared file, plus the item's
   fragment when it did not name the shared file. The fix prompt also keeps the shared file when the row declares it, so a fix
   round may restore it to the trunk's copy (review round 2: otherwise "touch only these areas" and "never edit" contradict the
   review's must-fix line, and the PR fails review every round).
4. **Review prompt.** For every item of the repo, a line after the template: a diff that changes the shared file is a must-fix
   finding, counted in `blocking`; the change moves into the item's fragment in a new commit. No template file changed.

The money and full-CI checks are unchanged: the fragment `docs/audit/protected-changes.d/<id>.md` is matched by
`docs/audit/protected-changes*` (CI_FULL_PATHS) and by the `protected-changes` word of the money rule.

**Adopted branches.** A row that adopts a runner branch `queue/<id>-YYYY-MM-DD` (a fix or re-review row such as
`rev-fable-prot-01` on `queue/prot-01-...-2026-12-09`) writes the fragment of that branch's item, not one named after the row:
the PR's rows already sit there, and `register-self-row.mjs` picks the same id from the branch name. Its areas, gate-11 row,
prompt line (`--id <branch item>`) and review line all name that fragment (`fragment_id` in `bqlib/tsv.py`). Otherwise a fix
that updates a region's sha256 would register the region a second time in a new file, and `check-protected.mjs` fails on the
duplicate. This is the one case where a row's scope holds a fragment named after another id: it is the fragment of the PR the
row continues. An adopted branch that is not a queue branch keeps the row's own id.

## Items already queued or open

- A queued row that lists `docs/audit/protected-changes.md` keeps working: it is mapped when it runs, and its prompt says to
  write the fragment, even where the prompt file says "add a row to docs/audit/protected-changes.md".
- An item whose open PR already edited the shared file keeps its PR. Its next review flags the change as must-fix, and the
  next fix round moves the rows into its fragment through the prompt line, and restores the shared file from the trunk (the one
  edit of it the prompt allows). An open PR that changes the shared file no longer
  holds mapped items (they do not write that file).

## What it does not do

- Plan-check (d) still reports a depends edge that only a shared file justifies: with fragments that edge holds an item for
  nothing, so it should go.
- When the mapping switches on, the runner and a `bqueue add` in another process can disagree for up to 5 minutes about
  whether it is on. The published areas file can then differ once from what the runner wrote last, and the runner logs it as an
  outside change and writes its own copy back.
- Two items can now register the same protected region in parallel. BLOOM's `scripts/check-protected.mjs` fails on duplicates
  across the shared file and the fragments, so once both are on main that check fails until one row is removed. The runner
  does not detect this ahead of time.

## Switching it off

Set `"fragment_areas": {}` in the live `settings.json` (no repo mapped), or remove one repo's rows. The runner reads settings
on every loop.
