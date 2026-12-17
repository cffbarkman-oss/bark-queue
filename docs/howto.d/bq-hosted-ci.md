# bq-hosted-ci: bark-queue is public and its CI runs on GitHub-hosted runners

Decision: Charlie t261u, 16 Dec 2026 13:48 CET. This replaces the 9 Dec owner rule "GitHub-hosted runners are never used" for bark-queue only.

- 16 Dec 14:05 CET: bark-queue was made public after a scan found no secrets in its full git history (every blob on every ref), its commit metadata, its 116 Actions run logs (only GitHub's `***` masks), and its PR and issue texts. The repo never uploaded artifacts.
- PR #39 (merged 14:11 CET): `runner-tests` uses `runs-on: ubuntu-latest`. The job name, steps, timeout, pinned checkout and permissions are unchanged, so the required check is the same.
- Hosted jobs are free on public repos. While the repo was private, GitHub refused hosted jobs ("recent account payments have failed..."). If the repo is ever made private again, hosted jobs stop until billing allows them.
- The self-hosted runner `netcup-queue` (user bark-ci, `/srv/actions-runners/bark-queue`) was stopped and disabled on 16 Dec 14:20 CET (the only older PR branch, #37, already had its CI result). A public repo must not keep a self-hosted runner, because a fork PR can choose `runs-on`. A PR branch made before #39 needs a main merge (no force-push) to get a hosted runner.
- Undo, only if the repo is made private again first (never re-enable a self-hosted runner on a public repo): put back `runs-on: [self-hosted, bark-queue]`, then `sudo systemctl enable --now actions.runner.cffbarkman-oss-bark-queue.netcup-queue.service`.
- BLOOM (public, all jobs on ubuntu-latest since #284) kept 4 registered self-hosted runners; T3 stopped and disabled them on 16 Dec 14:15 CET for the same reason (re-enable only if BLOOM is private again: `sudo systemctl enable --now actions.runner.cffbarkman-oss-BLOOM.netcup-bloom{,-2,-3,-4}.service`). The HOWTO.md line "GitHub-hosted runners are never used" is superseded by this note.
