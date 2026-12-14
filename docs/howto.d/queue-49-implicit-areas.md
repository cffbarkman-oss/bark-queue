# Generated registers in every BLOOM code item's gate-11 row; AREAS-NEEDED as a no-changes note (queue-49)

Source: T3, DECISIONS t319 (14 Dec 2026, under Charlie t229u). Code: `DEFAULT_SETTINGS["implicit_areas"]` in
`bqlib/settings.py`; `implicit_areas`, `item_implicit_areas` and `write_areas_file` in `bqlib/tsv.py`; `implicit_areas_note`,
`areas_needed_note`, `build_prompts` and `_run_item` in `bqlib/agents.py`. Probes: `tests/test_implicit_areas.py`.

## Why

- BLOOM's index and counts gates make an item commit regenerated registers (`README.md`, `docs/package-index.md`, ...).
  But BLOOM `scripts/check-commit-scope.mjs` allows its `RUNNER_REGISTERS` only for runner commits, so for an item commit
  those files were outside its areas. 85 BLOOM item prompts say "gate 11 allows these generated outputs", which was false.
- Items such as chart-03-percent-scale and venue-meteora-dlmm-quote (14 Dec) therefore stopped for an owner decision.
  T3 bridged this for 46 queued items with dated `area_waivers` (t319). This change makes that bridge permanent.
- Templates v2 (queue-48) asks an implementer that needs a file outside its areas to stop early with
  `AREAS-NEEDED <id> <path> <reason>` lines. Such a stop used to look like any other `no-changes`.

## What changed

1. **Settings.** `implicit_areas` maps a repo to a list of exact file paths. The default is BLOOM's generated outputs:
   `README.md`, `docs/package-index.md`, `docs/architecture.md`, `docs/state-of-the-project.md`,
   `docs/research/bark-map.md` and `docs/review/attack-surface.md`. A settings.json `implicit_areas` replaces the whole map
   (it does not merge with the default).
   Only exact files count. An entry is dropped if it is a directory (trailing `/`), a glob, a `..` path, an absolute path, or
   contains a comma. It is also dropped unless it is a file (blob) on `origin/<trunk>` of the repo checkout in repos.json.
   That answer is read with `git cat-file -t` and cached like the queue-31 `active_when` check (5 minutes; 1 minute after a
   git error). An unreadable checkout gives no implicit areas. The items then stop as they did before; the scope never widens.
2. **Gate-11 areas file.** `write_areas_file()` appends the repo's implicit areas to every non-research item row of that repo
   in `state/commit-scope-areas.tsv` (and the published CI copy). They come after the declared areas, the waiver paths and
   the item's queue-31 fragment, with no duplicates. They never join `it["areas"]`, `areas_of()` or `scope_areas()`. So
   overlap, fan-in, the planning gate and `never_parallel_files` still ignore them, and items do not serialise on `README.md`.
3. **Prompts.** A non-research item of such a repo gets one runner note, `Runner note (queue-49): ...`, at the top of its
   item prompt. The implement, review and fix prompts all carry the item prompt. The note says:
   - the generated paths are in scope only as unedited generator output (`node scripts/index.mjs`,
     `node scripts/counts.mjs`), committed in their own commit;
   - the reviewer treats any hand edit to them, or any change the generator would not make, as blocking.

   The queue-31 fragment notes stay first. The queue-49 note comes next, then the gate-11 subject notes and the t226 note.
   The `Touch only these areas:` line still names the declared areas only.
4. **AREAS-NEEDED.** An implement run can end with no commits and a clean worktree. If its final text then has
   `AREAS-NEEDED <id> <path> <reason>` lines for this item's own id, the `no-changes` note becomes
   `areas needed: <path> (<reason>); ...`, at most 300 characters. A list marker, `>` or backticks around a line are fine.
   Lines for another id, including an id that only starts with this one, are ignored. Otherwise the note stays
   `no commits made`. The runner never widens an item's areas by itself: T3 reads the note and decides (waiver, new row or
   areas edit).

## Undo

Set `"implicit_areas": {}` in settings.json. It applies on the next loop (settings are reloaded every loop): rows and prompts
go back to the declared areas. No restart is needed. To bring the BLOOM default back, delete the key again.

## For T3, after this merges and is deployed

- Remove the t319 bridge waivers: the 46 `area_waivers` entries in settings.json whose `decision` starts with "T3 t319". The
  implicit areas now cover those paths for every BLOOM code row.
- Edit the 85 BLOOM prompt lines that say "gate 11 allows these generated outputs". The runner note now states the real rule:
  generator output only, in its own commit.
- Check once that `state/commit-scope-areas.tsv` lists the six paths on a BLOOM code row. If it does not, the BLOOM
  checkout's `origin/main` cannot be read.
