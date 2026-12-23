# Auto-refill from T3-approved plan files (queue-61)

Source: owner decision Q2 A, 17 Dec 2026.
Code: `bqlib/refill.py`, run at the end of `supply_low_tick`.
`bqueue add` and the refill share `add_check` and `append_rows`.
Probes: `tests/test_auto_refill.py`.

## Why

On 17 Dec the lanes ran dry from 21:09 to 22:37.
Nobody added rows in that time (SUPPLY-LOW, queue-54).
The queue still never invents work (owner 7 Dec 20:18).
It adds only rows that T3 drafted and approved in a plan file.

## How T3 approves a plan file

A plan is `reports/<date>/plan-NN-rows.tsv`.
Its prompts are in `plan-NN-prompts/<id>.md`.
T3 reads and approves a private copy of the two.
Start in `/home/bark/code/bark-queue/reports/<date>`:

    d=$(mktemp -d -p /home/bark/code/bark-queue)
    bad=$(find plan-NN-rows.tsv plan-NN-prompts ! -type f ! -type d)
    test -z "$bad" && cp -rL plan-NN-rows.tsv plan-NN-prompts "$d" && cd "$d" || { printf 'STOP, do not approve: %s\n' "$bad" | cat -v >&2; rm -r "$d"; false; }
    # read the copies here, then run:
    sha256sum "$d/plan-NN-rows.tsv" | cut -d' ' -f1 > "$d/plan-NN-rows.tsv.approved"
    (cd "$d/plan-NN-prompts" && sha256sum -- *.md) >> "$d/plan-NN-rows.tsv.approved"
    chmod 644 "$d/plan-NN-rows.tsv.approved"
    mv "$d/plan-NN-rows.tsv.approved" /home/bark/code/bark-queue/reports/<date>/
    # then clean up:
    cd .. && rm -r "$d"

Why a private copy (r1 review):

- `reports/` gives `bark-agent` write access to every new file (ACL).
- Agents draft the plans, so a plan could change while T3 reads it.
- The copy makes the hashes cover the bytes T3 read.
- An approval file made in `reports/` gets that ACL too.
- An agent could open it before the `chmod`, and keep the fd open.
- It could then write the hashes of its own plan.
- Only T3 can enter the `mktemp -d` folder, and it has no ACL.
- `mv` within one file system only renames the file.
- A planted symlink at that name is replaced, not followed.

Why no links get into the copy (r2 review):

- A plain `cp -r` copies a link as a link.
- T3 would then read and hash an agent's file through it.
- The agent could swap that file's bytes between the read and the hash.
- The approval would then list bytes T3 never read.
- So the `find` refuses a plan that holds anything but plain files and folders.
- That means a link, a FIFO, a socket or a device.
- The runner never reads such a plan anyway.
- `cp -L` is the second guard, for a link added after the `find`.
- It copies the bytes the link points to into a plain private file.
- T3 reads and hashes only those private bytes.
- The `find` runs first, as `cp -L` follows a link to a folder anywhere.

If the copy line prints STOP, do not approve the plan.
It names each link, FIFO or other odd entry it found.
When `cp` failed instead, its own error comes first.
`cat -v` shows any control character in a name as `^X`.
So a name cannot drive T3's terminal.
The line has removed the private folder `$d` by then.
The shell is still in `reports/<date>`.
Ask the drafter for plain files only.

Why each approval line names `$d` (61b review):

- An agent can plant a link at `plan-NN-rows.tsv.approved` in `reports/<date>`.
- A write there would follow it into T3's file.
- So each approval line reads and writes only through `"$d/…"`.
- After a STOP that folder is gone.
- So lines run after a STOP fail, and write nothing.
- That holds when T3 pastes them one at a time.

The runner reads only an approval file that:

- its own user owns;
- nobody else can write (the `chmod 644`);
- has no ACL.

Every file made in `reports/` has that ACL.
So an approval made in place there is not read.
Nor is one moved in from another file system, as `mv` copies it then.

The second `sha256sum` adds one line per prompt.
An agent can rename an approval file, as `reports/` has no sticky bit.
It could then move next to a copy of the plan.
That copy could sit beside other prompts.
The prompt lines stop this.
A row runs only the prompt bytes that T3 approved.

An approval covers the plan as it is at that moment:

- The approval file's first line must be the TSV's sha256.
- Later lines are `sha256sum` lines, one per prompt.
- An approval with no prompt lines is not read.
- A TSV changed after the approval is ignored.
- The runner then logs both hashes.
- A prompt changed after the approval voids the whole plan.
- The same goes for a change to the prompt folder.
- To approve again after an edit, rerun the commands above.
- To withdraw an approval, delete the `.approved` file.

## Switch it on and off

The code default is off.
T3 switches it on in the live `settings.json` after the deploy:

    "auto_refill": {"enabled": true, "max_per_day": 120, "per_pass": 12, "plan_glob": "reports/*/plan-*-rows.tsv"}

- Off: set `"enabled": false`, or delete the key.
- The runner reads settings every pass; no restart is needed.
- A malformed value means off; the runner logs why once.
- `max_per_day` is a whole number from 0 to 120. `per_pass` is a whole number from 1 to 12 (default 12).
- `plan_glob` is a relative pattern ending in `-rows.tsv`.
- Unknown keys are malformed; keys starting with `_` are notes.

Check the plans before SUPPLY-LOW fires: `bqueue auto-refill`.
It only reads; it lists what would happen to each row.

## What the runner does

The refill runs at the end of each pass, after the supply check.
It adds rows while the Claude pool shows SUPPLY-LOW, or while Claude `runnable < 1.5 * cap` (P1).
That pass must also have counted the pool.
A held pass adds nothing: STOP, a usage-limit pause, the legacy load guard.

Plans are read in path order, and rows in file order.
For each row:

1. An id known to the runner is skipped for good.
   That means `queue.tsv`, `queue-held.tsv` or a `state/<id>/` folder.
2. Hard refusals come first; T3 adds those rows by hand.
3. Then the checks of `bqueue add` run (`add_check`).
4. Then the planning gate runs as for `bqueue add`.
   It never runs with `--plan-override`.
5. A passing row is appended as `bqueue add` appends it.

Hard refusals:

- Areas that `MONEY_RE` matches.
- Money areas by the owner's P4 list (`p4_money_areas`).
- A row line naming fees, custody, mainnet or legal.
- A row line naming `.github/` or `ci.yml`.
- An area that covers a workflow or legal file.
  These are `.github/workflows/`, `docs/bark/legal/` and `LICENSE`.
  The legal brief in `docs/bark/recon-import/` counts too.
  A parent or glob area covers them: `.github`, `docs`, `.github*`.
  So does `.`, the whole repo.
- An area that is a glob, such as `bq*`.
- An area that covers money or runner code once folded.
  A bare `bqlib` covers the folder `bqlib/`, as `file_in_area` reads it.
  A parent such as `packages` covers `packages/solana/`.
- A kind other than `code` or `research`.
- A Fable or hard-tier model, as model or review_model.
- A row for another pool than Claude.
- A `prompt_file` other than `<id>.md`, or a missing prompt.
- A prompt with no line in the approval file.
- A prompt whose bytes differ from that line.
- A `prompts/<id>.md` that already holds other text.

The P4 refusal goes past the item prompt on purpose.
Q2 A says never money rows and never Fable rows.
P4 is the owner's own list of money code (9 Dec).
M10 gives such a PR a Fable review seat.
That holds whenever review_same_model is off.

A refused row is logged with its reason.
`state/auto-refill.json` keeps it, and it waits until the next day.
When the planning gate cannot finish, nothing is refused.
That happens on an unknown PR list.
The pass stops, and the row is tried again at the next pass.

Caps: at most `per_pass` (default 12) rows a pass, and `max_per_day` a day.
The day is the local day in Europe/Stockholm.
`state/auto-refill.json` counts each added row with its plan and sha256.

Each added row gets two runner log lines:

    <id>: queued by bqueue auto-refill
    auto-refill: <id> added from <plan> as row <n> of max_per_day <max> on <day> with sha256 <hash> (queue-61)

`bqueue stages` starts the row's lane wait at the first line.

## Strictness

- The refill parses and appends the very bytes it hashed.
- Prompts are read once, then checked unchanged since the approval.
- Their bytes must match their sha256 in the approval file.
- No file is read through a symlink.
- An approval file with an ACL is not read.
- A FIFO never blocks the runner.
- A broken `state/auto-refill.json` stops the refill.
- The day's count is unknown then.
- An error in a pass is logged once.
- It never stops the runner loop.

## Limits

- A drained queue stops the runner before the supply check.
- So the refill cannot fire then.
- `bqueue add` and `bqueue start` still work.
- The fan-in admission warnings of `bqueue add` are not run.
- They refuse nothing, and they read PR files through gh.
- That gh call would fall outside the loop's budget.
- Rows of one plan are checked one at a time.
- So a row may depend only on rows before it.

## Rollback

Set `auto_refill.enabled` to false.
Rows already added stay in `queue.tsv`.
Remove them by hand if needed.
