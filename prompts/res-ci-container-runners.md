# res-ci-container-runners: design the fresh-container-per-job CI for the new CI server (owner M13)

Repo: bark-queue (report only) · kind: research · model: Opus 5.5 high, fresh session
Report: the path the runner gives you.

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read A5 of 9 Dec morning, bq2-004 of 9 Dec 02:00, Q2 and Q3 of 9 Dec late, **M12 and M13 of 9 Dec night**, and the GitHub row of 9 Dec evening). Hard rules: report only; install nothing, register nothing, change no service, no sign-ups, no spend; never read `~/.config/bark/*.env`, token files or runner `.credentials` files.

## Why

Charlie is ordering a netcup RS 8000 G12.5 (16 dedicated cores, 64 GB, 1 TB NVMe, Debian) as a CI-only server (Q2). M13: it starts with a **fresh throwaway container per job** from day one; a service outside the containers registers them; job types that cannot run in a container yet (for example Solana localnet) stay on one persistent runner until the import (A5). The design must be ready so setup takes hours, not days, when the server arrives.

## What to find out and write

1. **Today's CI, measured.** Read (do not change) the workflows of BLOOM (`main`), bark-recon (trunk `frontier/round3b-2026-12`, including the ci-05 change if merged) and bark-queue; list every job, its toolchain (Node 22/24, Python, Rust/Solana/Anchor, Foundry if any), its run time from `gh run list`/`gh run view` (Actions: read), its CPU and memory need, and what it reads from the host (for example `BARK_COMMIT_SCOPE_AREAS_FILE` at `/srv/bark-queue/commit-scope-areas.tsv`). Note how many jobs run at once at peak.
2. **Registration.** Compare (a) just-in-time runners via the REST API `generate-jitconfig` per job, (b) `config.sh --ephemeral` with a registration token, (c) any other official GitHub mechanism that works for repos owned by a personal account (no org, no Kubernetes). Say which credential the registering service needs, where it lives, and how a job inside a container can never read it.
3. **Containers.** Docker vs rootless Podman on Debian, from Debian packages; image contents per job type with pinned versions; npm cache handling that cannot be poisoned by one PR for the next; CPU and memory limits per container; network rules; how the areas file reaches gate 11 read-only.
4. **Solana localnet jobs.** Can they run in a container (validator ports, ledger size, time)? If not, the persistent-runner fallback and its isolation.
5. **Capacity plan.** How many concurrent jobs per repo on 16 cores and 64 GB, with a margin, and the expected wall-clock for a bark-recon PR run.
6. **Step-by-step setup and rollback**, ordered so CI never stops: build images, start the registering service, add the new runners, drain and remove the six old runners from netcup, and how to move back.
7. **Risks and open questions**, with the 1–10 × 1–10 triage (owner rule of 29 Oct).

Cite sources (GitHub docs URLs with access date, `gh` outputs). Mark anything unverified as **unverified**.
