#!/usr/bin/env python3
"""Merge the 9 Dec 21:45 owner settings into the LIVE ~/code/bark-queue/settings.json (re-read every runner loop).
Run only after the runner restart is finished. Backs up first; changes only these keys; idempotent.
  1. opus_for_fable_while_out = true  (needs the fable_standin code from branch ops/2026-12-09-opus-for-fable in the running bqueue.py)
  2. area_waivers["ci-04-check-all-keep-going"]: owner decision on #69 (gates timeout 60 + verification-local sentence)."""
import json, collections, shutil, time, sys
p = "/home/bark/code/bark-queue/settings.json"
s = json.load(open(p), object_pairs_hook=collections.OrderedDict)
shutil.copy(p, p + time.strftime(".bak-%Y%m%d-%H%M-owner2145"))
if "--no-standin" not in sys.argv:
    s["opus_for_fable_while_out"] = True
    s["_opus_for_fable_note"] = ("owner 2026-12-09 21:45 (Charlie): while the Fable allowance is out, Claude Opus 5.5 high does everything meant "
        "for Fable, P4 rev-fable re-reviews and money reviews included, and the Opus run counts. Needs the fable_standin code (bqueue.py); "
        "ends by itself when state/pause-fable expires.")
s.setdefault("area_waivers", {})["ci-04-check-all-keep-going"] = {
    "decision": "owner 9 Dec 21:45 (#69: gates job timeout 30 -> 60 min with its schema pin and test; fix docs/verification-local.md sentence)",
    "paths": [".github/workflows/ci.yml", "scripts/ci-workflow-schema.mjs", "scripts/ci-workflow-schema.synthetic.test.mjs", "docs/verification-local.md"]}
tmp = p + ".tmp"; json.dump(s, open(tmp, "w"), indent=2); open(tmp, "a").write("\n")
json.load(open(tmp)); import os; os.replace(tmp, p); print("settings updated")
