# queue-10-trunk-baseline-cache: compute bark-recon trunk gate results once per trunk commit, for all reviewers

Repo: bark-queue · base: trunk · model: Opus 5.5 high · second reviewer: Fable (runner change) · areas: bqueue.py, templates/review.md, tests/, HOWTO.md

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (Q1 of 8 Dec: runner changes go through a draft PR and fresh review; P12 of 9 Dec: a protected-regions line on a branch that the trunk does not show is blocking). Hard rules: draft PR only, never merge, never print credentials.

## Why

T3's server audit (9 Dec 15:15) found CPU is the queue's limit: load 37 on 16 CPUs, 97% busy, and 71 items waiting for load to drop. `templates/review.md` point 4 tells every bark-recon reviewer to run the protected-regions check (gate 39) and `check-all.mjs --from audit-status` on `origin/{base}` in a throwaway clone. Every reviewer of every item (two for critical items) redoes this, and each gets the same result for the same trunk commit.

## Do

1. In the runner, per repo that needs it (bark-recon first) and per trunk commit SHA, compute the trunk baseline once: a clean worktree at that SHA, the repo's setup (`npm ci`, build), then `node scripts/check-protected.mjs` and `node scripts/check-all.mjs --from audit-status`, keeping full stdout, stderr and exit codes. Run it in the bark-agent sandbox like the other gates (`verify_later_gates` / `bqv` units), one at a time, never in parallel with itself.
2. Publish the results read-only for agents under `/srv/bark-queue/baseline/<repo>/<sha>/` (`protected.txt`, `check-from-audit-status.txt`, `exit-codes.json`, and `done` written last). Keep the last 20 SHAs per repo and remove older ones.
3. Change `templates/review.md` point 4: when `/srv/bark-queue/baseline/<repo>/<sha of origin/{base}>/done` exists, compare against those files instead of re-running the trunk checks. Otherwise fall back to today's method. The reviewer still runs every check on the branch itself, and P12's comparison rule is unchanged.
4. Start the baseline as soon as a new trunk SHA is seen (the runner already fetches), so it is usually ready before the first review on that SHA.
5. Tests in `tests/test_bqueue.py` (no network): path layout, `done`-last ordering, the 20-SHA prune, and the template fallback text. Document it in HOWTO.md.

## Done when

Reviews on bark-recon reuse one trunk run per trunk SHA, the P12 rule is unchanged, all probes pass, and HOWTO.md says how it works and how to switch it off (`trunk_baseline.enabled` in settings.json).
