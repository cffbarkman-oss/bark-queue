# Owner 9 Dec 22:28 (Charlie): apply steps for branch ops/2026-12-09-owner2228-routing

Prepared while the runner restart was in progress (STOP set 21:38). Nothing here was applied to the live runner files.
Base: ops/2026-12-09-opus-for-fable b97e79f (its bqueue.py is byte-identical to the live one at 22:30).

Already live (done 22:34, backup queue.tsv.bak-20261209-2234-owner2228-routing): queue.tsv model column, 14 Fable rows and
12 Haiku rows -> opus. These work with the current runner code.

## A. Runner code + settings (after the restart is finished: runner started after 21:38 and no STOP)
1. Check the live file is still the base: `cmp ~/code/bark-queue/bqueue.py ~/code/bark-queue-opus4fable/bqueue.py`.
   If it differs, merge instead of copying (`git -C ~/code/bark-queue-owner2228 diff b97e79f -- bqueue.py` is the patch).
2. `cp ~/code/bark-queue/bqueue.py ~/code/bark-queue/bqueue.py.bak-$(date +%Y%m%d-%H%M)-pre-owner2228`
   `cp ~/code/bark-queue-owner2228/bqueue.py ~/code/bark-queue/bqueue.py`
3. `python3 -I ~/code/bark-queue-owner2228/tests/test_bqueue.py` (all probes pass), then restart the runner the usual way
   (bqueue.py is read at start; settings.json every loop).
4. `python3 ~/code/bark-queue-owner2228/apply-owner-2228-settings.py` (backs up settings.json; `--undo` reverts the two flags).
   Order: code first, then settings. The flags are inert in the old code.

## B. Pacer bq6-001 (independent of the runner restart; the timer fires at :05 and :35)
1. `cp ~/code/bark-queue/hooks/pace.py ~/code/bark-queue/hooks/pace.py.bak-$(date +%Y%m%d-%H%M)-pre-bq6-001`
   `cp ~/code/bark-queue-owner2228/hooks/pace.py ~/code/bark-queue/hooks/pace.py`
2. `sudo install -D -m 0644 ~/code/bark-queue-owner2228/bark-pace-private-cwd.conf /etc/systemd/system/bark-pace.service.d/10-private-cwd.conf`
   `sudo systemctl daemon-reload`; `systemctl show bark-pace.service -p WorkingDirectory -p PrivateTmp`
3. Next run: `tail -2 ~/code/bark-queue/logs/pace.log` shows a normal "pace: week ..." line.
4. One-off: `ls -ld /tmp/.claude /tmp/CLAUDE.md /tmp/CLAUDE.local.md /tmp/.mcp.json` -> none should exist (none did at 22:40).

## C. Ledger check (later; not wired)
Daily, read-only: `python3 ~/bark-context/ledger/ledger_check.py --queue ~/code/bark-queue --ledger ~/bark-context/ledger/ledger.csv`
Wiring options: a `bark-ledger-check.timer` (daily 06:30) writing logs/ledger-check.log, or a call at the start of
`bqueue add` that warns (not blocks) when an added id has no ledger row. Do this after the import freeze.
