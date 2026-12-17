# queue-52: the registers-stale local proof starts when main moves (T3, 16 Dec 2026)

Owner decision by T3 on 16 Dec 2026 at 13:10 CET, under Charlie's delegation: remove bottlenecks, never skip a required
check, and never treat stale registers as green when they are not.

## Before (measured 16 Dec)

`hooks/main-watch.sh` started `hooks/registers-stale.sh <run-id> <sha>` only after main's CI had failed, about 15 min after
the merge. The local proof then took another 15-18 min: npm ci, registers-refresh, index/counts/map, npm run build, selftest
and npm test. On ac4e7ebb MAIN-RED was written at 12:33 and the stale-only verdict came at 12:51, so every promotion was held
for 18 min after CI failed. Only `hooks/regstale.py` needs the failed run, and it takes seconds. The local proof does not
need the run at all.

main-watch also started a new verification on every 3-minute tick while one was running. Each of those exited with
"pending", and each one logged "verification started" again.

## After

- **`registers-stale.sh --prove <sha>`** runs only the local proof. The steps are the same as before: fetch, the commit is on
  origin/main, a private checkout, npm ci, `registers-refresh --check` reports stale, render, the changed set is a non-empty
  subset of the five aggregates, index/counts in `--mode=main`, map, npm run build, selftest and npm test. The proof uses
  the same `env -i` environment with a throwaway HOME, the same `REGSTALE_BUDGET_S` and per-step time-outs, and the same
  lock. It writes `registers-stale/<sha>.proof`, which holds one of:
  - `proof-ok <sha> script=<sha256 of registers-stale.sh> changed=<a,b>`, with a second line `took=<seconds>`
  - `proof-not <reason>`
  - `proof-current <sha>`, when refresh `--check` finds no staleness at all

  A transient failure (git, npm ci, mktemp) writes nothing, as before.
- **`registers-stale.sh <run-id> <sha>`** first runs `hooks/regstale.py` exactly as before. Anything other than stale-only
  is `not`, or `unknown` when regstale.py has no answer. Next it fetches and checks that the commit is on origin/main, as
  before. Only after both does it read the proof. It takes the stale-only verdict from the proof only if all of these
  hold:
  - line 1 is `proof-ok <this sha> script=<hash of the running registers-stale.sh> changed=<files>`
  - every changed file is one of the five aggregates, and there is at least one
  - line 2's `took` plus 2 s fits in what is left of this run's budget

  The verdict then says `proof precomputed at <UTC time>`. Any other proof runs the full local proof, exactly as before:
  `proof-not`, `proof-current`, another sha, another script hash, another file, a missing or too-large `took`, or an
  unreadable file. So a proof-not or proof-current can only lead to `not` through the full path. A proof is never a
  shortcut to green.
- **`hooks/main-watch.sh`** checks the lock before it starts a verification. While a verification or a proof holds the lock,
  it starts nothing and logs nothing. On each tick it also looks at the newest CI push run on main. A proof starts only
  when all of these hold:
  - that CI run is not finished yet (queued or in progress)
  - its sha T is `origin/main` in the BLOOM checkout (fetched if needed)
  - T has no `.proof` and no `.verdict`
  - no registers-stale.sh run holds the lock, and this tick has not just started a verification
  - `git diff T^1 T` touches `docs/registers.d/`, the only way the aggregates go stale

  The proof starts in the background as `registers-stale.sh --prove T` (setsid nohup timeout, as before), and main-watch
  logs one line. The proof changes no main-watch state.

Expected after: the proof starts within one tick (≤ 3 min) of the merge, while CI runs for about 15 min, so it is usually
done when CI fails. The stale-only verdict then comes on the first tick after the failure plus regstale.py's seconds,
about 3-6 min of MAIN-RED instead of 18. If the proof is not done yet, the verification waits for the lock and then
uses the proof.

Not covered: if T's own first-parent diff does not touch `docs/registers.d/`, no proof starts. For example, a burst merges
a registers PR and then an unrelated PR before CI starts. The verification then runs the full proof after CI fails, as it
did before queue-52.

## Why this is exactly as strict (the argument)

For the same sha and run, the new code gives stale-only only where the old code would have given stale-only:

1. **Step 1 is unchanged.** regstale.py classifies the failed run before any proof is read, with the same code, cap and
   answers. A `not` or `unknown` from it ends the run as before, with or without a proof.
2. **The commit is still on origin/main now.** The fetch and the ancestor check run in the verification before the proof is
   read, and they ran again inside the proof.
3. **The proof is step 2 itself.** `--prove` runs the same lines of the same script, so the same steps, environment,
   per-step caps and lock apply. The `script=` hash ties the proof to the script that is verifying now, so a changed script
   makes the old proof worthless. The sha ties it to the same commit, and `changed=` is checked again against the five
   aggregates.
4. **The budget.** The old step 2 had `REGSTALE_BUDGET_S` minus what regstale.py and the fetch used. The proof records its
   own elapsed `took`. The verification accepts it only if `took + 2` fits in what it has left at that point, so every step
   would also have fitted in this run's budget. The 2 s covers whole-second rounding on both sides.
5. **Everything else stays as it was.** proof-not, proof-current and every malformed proof fall through to the full path.
   MAIN-RED rules, REGSTALE_MAX_S and main-watch's state logic do not change. The proof only writes a `.proof` file.

As before, the local proof runs BLOOM's steps once. A flaky test that passes once passes once, whether that run comes
before or after CI fails. That is not new.

Tests: `tests/test_regstale_precompute.py` (stub BLOOM from `tests/test_regstale.py`, a fake gh, a local git origin, no
network).

## Undo

Revert the queue-52 commit. Old `.proof` files in `registers-stale/` are then ignored, and they can be deleted. To turn off
only the early start, delete the final `queue-52` block of `hooks/main-watch.sh`. With no `.proof` files, the verification
runs the full path as before.
