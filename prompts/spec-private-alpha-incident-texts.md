# spec-private-alpha-incident-texts: draft the private-alpha measures (Q11) and the incident rules (Q16) for Charlie to edit and approve

Repo: BLOOM · base: `main` · model: Opus 5.5 high · docs only
Commit subject: `docs(spec-private-alpha-incident-texts): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec section, both 8 Dec sections and the "8 Dec 2026 evening" section first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

Owner pick B10 (8 Dec 23:10): T3 drafts both texts; Charlie edits and approves. Pick D6 B (8 Dec) left bark-recon's owner questions Q11 (private alpha) and Q16 (incidents) unanswered until their full text is in DECISIONS.md. The 6 Dec answers only say "B: adopt the proposed private-alpha measures" (#21) and "B: eligibility and security gates, with imminent user harm first in incidents" (#25). `res-launchpad-readiness-gaps` (`/home/bark/code/bark-queue/reports/2026-12-08/`) found that the invite and waitlist flow has no code and no written spec.

## What to write

One file: `docs/bark/product/private-alpha/DRAFT-Q11-Q16.md`, marked at the top "DRAFT for owner approval: nothing here is decided until Charlie approves it in DECISIONS.md".

1. **Sources first.** Find the original option text behind 6 Dec #21 and #25: search `/home/bark/bark-context/CHATGPT-HISTORY-DECISIONS.md`, `/workspace/bark-research/decisions/`, `/workspace/bark-research/reports/` and BLOOM `docs/bark/` (read-only). Quote what you find with its path. If the original text of an option cannot be found, say so plainly and mark that part "proposed by T3, not recovered".
2. **Q11 private-alpha measures**, as short numbered rules a build can implement: invitation, then a controlled waitlist; the approved pilot mix (30 experienced traders, 15 beginners, 10 creators, 5 community organizers; VISION.md); external-wallet pilot first (6 Dec #16); devnet or capped amounts only until the outside audit (7 Dec 16:44 #2); what a participant sees before joining (synthetic data labelled; no real funds); how access is granted, paused and removed; what is logged; who the named human is (Charlie up to devnet, 6 Dec #9); the exit criteria to the next gated milestone (6 Dec #24). Legal answers gate going public (pick B9).
2b. **Owner pick O6 (9 Dec 2026 00:16):** access measures and metric targets are two separate questions. Write the access measures only. Metric targets are set after the first alpha cohort gives real numbers; until then every metric is recorded and labelled "no target set". Do not propose target numbers.
3. **Q16 incident rules**: severity levels with examples; "imminent user harm first" as the ordering rule; who is paged and who decides (no agent is the only on-call backup, 6 Dec #9); the eligibility and security gates that pause launches, trades or claims; user-facing wording for "Outcome unknown. Don't retry." cases (6 Dec #7); what is recorded and published after an incident.
4. For every rule say which owner decision it rests on, or mark it "new: needs Charlie". End with a list "Questions for Charlie", each with three options and a recommendation.
5. Plain English, short sentences. No code, no fee figures, no dates promised.

## Constraints

- BLOOM gets docs only until the import (8 Dec 11:27). Change nothing outside `docs/bark/product/private-alpha/`.
- Run BLOOM's doc checks that apply (`python3 scripts/check-static.py`, `git diff --check`).

## Evidence for the commit message / PR text

- The finding IDs closed (and any left open, with why).
- What changed, file by file, and the commands above with their results.
- "Same-model review only; not an audit; nothing here is cleared for real funds."

End your final message with the line `DONE spec-private-alpha-incident-texts`.
