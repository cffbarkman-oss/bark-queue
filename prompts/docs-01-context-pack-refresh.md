# docs-01-context-pack-refresh

Repo: BLOOM · base: `main` · model: simple (MiniMax M4) · review: Gemini Argon
Commit subject: `docs(docs-01-context-pack-refresh): <summary>`

Owner decisions that bind this item are in `/home/bark/bark-context/DECISIONS.md` (read the 7 Dec and 8 Dec sections first). Hard rules: draft PR only, Charlie merges, no push to the trunk or `main`, devnet/localnet only, no keys, seeds, signing outside the capped devnet wallet, no mainnet, no real funds, never print or copy credentials. Do not change any fee amount, rate or split (7 Dec 17:22).

## Why

`docs/bark/context/BACKLOG.md` still ranks chart-UI work from 4 Dec, though the UI queue is paused (7 Dec 17:26 #4) and backend comes first. `/home/bark/code/bark-queue/reports/2026-12-08/research-06-backlog-grooming-proposal.md` contains a full proposed replacement (unified diff). The 8 Dec owner decisions (DECISIONS.md, PR #63) changed several of its rows.

## Steps

1. Apply research-06's proposed BACKLOG.md, then update it with the 8 Dec decisions: #18/#20/#21 dispositions (N1-N3), prot-* released one at a time (N8), the #11/#12 fold (I8), gate redesign items (G1-G10), zero-fee spec (F-picks), the devnet rehearsal settings (R1-R11), the bark-queue repo (Q1). Rank direction only; the queue (`QUEUE.md`) holds items.
2. `STATE.md`: trunk is `main` for BLOOM and `frontier/round3b-2026-12` for bark-recon; list open PRs from `gh pr list` on both repos (numbers and titles only).
3. `VISION.md`: fix "never stale main" / integration-branch wording to the new `main` (7 Dec 17:26 #2). Change nothing else in VISION.
4. Do not touch `DECISIONS.md` (PR #63 owns it).

## Repository rules (BLOOM)

- BLOOM trunk is `main`. Until the bark-recon import lands, BLOOM only gets import-planning and docs under `docs/bark/` (owner 8 Dec 11:27). Change only the files listed below.
- Do not modify bark-recon; read it with `git -C /home/bark/code/bark-recon show origin/frontier/round3b-2026-12:<path>` (or the branch named in this prompt).
- Plain, short English. Mark every unverified statement as unverified with its source and date. Missing evidence never reads as safety.
- Commit subject: `docs(<id>): <summary>`. One commit is fine.

## DONE when

The three files are consistent with DECISIONS.md (7-8 Dec), every claim of a PR state is dated, and `git status --porcelain` is empty.
