#!/usr/bin/env python3
"""Merge the 9 Dec 22:28 owner settings (Charlie) into the LIVE ~/code/bark-queue/settings.json (re-read every runner loop).
Run only after the runner restart is finished AND the running bqueue.py has the code from branch
ops/2026-12-09-owner2228-routing (review_same_model, haiku_retired). Backs up first; changes only these keys; idempotent.
  1. review_same_model = true: Claude work is reviewed by the model that implemented it; second_review rows get a fresh
     second session of that same model; M10's automatic extra Fable review is off (Fable-built items already get Fable).
  2. haiku_retired = true: every Haiku row resolves to Opus 5.5 high; `bqueue add` refuses new Haiku rows.
--undo sets both back to false."""
import json, collections, shutil, time, sys, os
p = "/home/bark/code/bark-queue/settings.json"
s = json.load(open(p), object_pairs_hook=collections.OrderedDict)
on = "--undo" not in sys.argv
shutil.copy(p, p + time.strftime(".bak-%Y%m%d-%H%M-owner2228"))
s["review_same_model"] = on
s["haiku_retired"] = on
s["_owner_2228_note"] = ("owner 2026-12-09 22:28 (Charlie): Fable only for hard money code and very hard engineering; Claude work is "
    "reviewed by the same Claude model that implemented it (Opus-built -> Opus, Fable-built -> Fable, Opus stand-in while Fable is out); "
    "OpenCode work keeps Gemini Argon (+ Opus on money paths); Haiku retired, its rows run on Opus 5.5 high. second_review globs now "
    "mean 'a second fresh review by the implementing model' (the model named per glob is ignored while review_same_model is true).")
tmp = p + ".tmp"; json.dump(s, open(tmp, "w"), indent=2); open(tmp, "a").write("\n")
json.load(open(tmp)); os.replace(tmp, p); print("settings updated: review_same_model=%s haiku_retired=%s" % (on, on))
