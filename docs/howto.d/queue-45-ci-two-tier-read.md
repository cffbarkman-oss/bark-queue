# Two-tier CI read: light / heavy / full instead of 8/8 (queue-45, t296)

Sources: T3 t296 (13 Dec 2026), coupled with BLOOM `ci-07-two-tier-workflow`. Code: `bqlib/github.py`, `bqlib/models.py`,
`bqlib/status.py`. Probes: `tests/test_ci_two_tier.py`. Policy text: `docs/ci-policy.md`, "Two-tier CI (t296)".

- **Per run.** A CI run with a job named `CI result` is a two-tier run. Any other run is read exactly as before (8/8,
  build (22) + gates (22), queue-43, queue-44b). The runner goes live before the BLOOM workflow merges.
- **Mode.** origin/main's ci.yml with `bark-ci-tiers: v1` gives mode `two-tier`. It is kept like the other modes, and
  every plan-A rule (who gets full-ci, label timing, withdraw, MAIN-RED, dispatch) stays.
- **Full-ci PR:** build, system and gates on 22 and 24 plus `CI result` (7 jobs) must really run. unit may skip its steps
  but must not fail. Notes say "full (7 required, t296)".
- **Ordinary PR:** read from the newest run's jobs. `CI result` plus build (22) + gates (22) passes (heavy). `CI result`
  plus `light` passes only when the runner also calls every changed file light (`ci_light_eligible`: Markdown under
  docs/ or at the root, never docs/audit|review|frontier, protected-changes, .github, scripts, packages, apps, programs,
  CI_FULL_PATHS or fable_paths, never a doc on BLOOM's `HEAVY_READ_DOCS`, mirrored as `CI_LIGHT_HEAVY_READ_DOCS`;
  plain paths only, as BLOOM). The old path of a renamed file counts too. Otherwise the PR
  goes `needs-attention`: "light CI run on a PR the runner classifies heavy: push again or add full-ci (t296)".
- **No `CI result` but a `changes` or `light` job:** never green (pending while the run goes, then `needs-attention`).
- **T3:** a PR held by that note needs a new push (BLOOM classifies it again) or the `full-ci` label. The runner's
  allowlist may only be stricter than BLOOM's `scripts/ci-tier.mjs`; change both together. `CI_LIGHT_HEAVY_READ_DOCS`
  holds ci-07's 19 `HEAVY_READ_DOCS` entries (13 Dec 2026); add any new BLOOM entry here first, and check the list once
  more before ci-07 merges.
