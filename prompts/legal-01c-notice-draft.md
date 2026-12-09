# legal-01c-notice-draft: NOTICE-DRAFT.md matches the corrected legal brief (Q8, Q9)

Repo: BLOOM · base: `main` · model: Opus 5.5 · kind: docs PR
Commit subject: `docs(legal-01c-notice-draft): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7, 8 and 9 Dec sections first; B9 and the 9 Dec late pick Q1). Hard rules: draft PR only, Charlie merges, docs only, no fee, money, signing or mainnet content, no secrets. Unknown is never shown as safe; every changed fact carries its source and date.

## Why

Owner pick Q1 (9 Dec late, A): BLOOM #93 (legal-01b, branch `queue/legal-01b-q8-q9-evidence-2026-12-09`) merges as is, and this follow-up must merge before Charlie sends the legal question pack. Legal reads `docs/bark/recon-import/LEGAL-BRIEF.md` and `docs/bark/recon-import/NOTICE-DRAFT.md` together. The #93 review (its "Needs Charlie's decision" row) found that `NOTICE-DRAFT.md` (around lines 135-144) still says "pump.fun program excerpts from a third-party mirror … as declared by the mirror" and lists `public-docs/` as "Licence: unknown (site terms not retained)". That contradicts corrected Q8 and Q9 rows 4-7 in #93.

## What to do

Read `LEGAL-BRIEF.md` as it stands on `origin/queue/legal-01b-q8-q9-evidence-2026-12-09` (`git show origin/queue/legal-01b-q8-q9-evidence-2026-12-09:docs/bark/recon-import/LEGAL-BRIEF.md`) and the evidence it cites. Then change only `docs/bark/recon-import/NOTICE-DRAFT.md`:

1. The pump.fun entry says "reconstruction; MIT from the reconstructor; upstream returns 404", with the Wayback URL the brief cites.
2. Split the `public-docs/` entry into the four Q9 groups with each group's licence status exactly as the brief states it (Raydium docs: conflicting MIT and CC-BY-4.0 statements; Meteora docs: Meteora Terms of Service; Solana docs: GPL-3.0; plus the remaining group as the brief gives it).
3. Add a CC-BY-4.0 attribution placeholder for the Raydium docs row, clearly marked as a placeholder for legal to confirm.
4. Keep every other line byte-unchanged. Do not touch `LEGAL-BRIEF.md`.

## Done when

- Only `NOTICE-DRAFT.md` changes; BLOOM's checks named in CLAUDE.md/AGENTS.md pass.
- Each changed statement matches the brief on `queue/legal-01b-q8-q9-evidence-2026-12-09` word for word where it states a licence.
- The PR text says it must merge before the pack goes to legal (owner Q1, 9 Dec late) and lists anything left unverified.
