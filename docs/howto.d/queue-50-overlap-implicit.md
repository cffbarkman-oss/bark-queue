# queue-50: generated registers never serialise items (Charlie t253u, 16 Dec 2026)

Overlap, fan-in, the planning gate and the `bqueue add` overlap warning compare `overlap_areas(it)`: the item's areas
(`areas_of`) without its repo's implicit areas (queue-49: README.md, docs/package-index.md, docs/architecture.md,
docs/state-of-the-project.md, docs/research/bark-map.md, docs/review/attack-surface.md for BLOOM). A row that also declares one
of those registers by hand no longer waits for every open PR that regenerated it; it regenerates them after its rebase like
every other item.

Measured on 16 Dec 2026 01:28 CET with `bqueue plan-check`: blockers holding more than 3 queued items went from 27 to 3
(mainnet-01-read-gating, docs-ci-plan-a-merge-rule, gate-inventories-ci-built and venue-fee-live-read were each held by 25-27
PRs through README.md / attack-surface.md / package-index.md alone).

Unchanged: the declared areas the prompts name (`scope_areas`), the gate-11 areas file, money and Fable path checks,
never_parallel_files, and any real shared file (a row that declares `packages/x.ts` still meets a PR or item on it).
