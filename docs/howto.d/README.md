# docs/howto.d: one HOWTO note per item

`HOWTO.md` is shared: every runner item that documented its change there declared it, so those items ran one after another.
From queue-31 (T3, 12 Dec 2026 19:50) a bark-queue item writes its own note here instead: **`docs/howto.d/<item-id>.md`**,
one file per item. `HOWTO.md` stays as it is; T3 can fold these notes into it later.

- An item never edits `HOWTO.md` or another item's note (a fix round may only restore `HOWTO.md` to the trunk's copy, to undo
  its own PR's earlier change). The runner tells it so in its implement and fix prompts, and a review
  treats a change to `HOWTO.md` as a must-fix finding.
- A queue row that still lists `HOWTO.md` as an area is mapped to `docs/howto.d/<item-id>.md` when it runs, so two such items
  no longer wait on each other.
- This file switches the mapping on: the runner maps `HOWTO.md` only while `docs/howto.d/README.md` exists on `origin/main`
  of the bark-queue checkout (settings `fragment_areas`, see `queue-31-fragment-areas.md`). Do not remove it.

Read the notes in this folder together with `HOWTO.md`; a note here is newer than the HOWTO.md text it names.
