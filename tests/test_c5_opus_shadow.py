"""Probe tests for C5 Opus 5.6 xhigh 5-PR shadow review tracking (Master Scaling A3)."""
import os, sys, tempfile, shutil
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="bq-c5-shadow-")
for _fn in ("models.json", "settings.json"):
    if os.path.isfile(os.path.join(ROOT, _fn)): shutil.copy(os.path.join(ROOT, _fn), os.path.join(TMP, _fn))
os.environ["BQ_HOME"] = TMP
os.environ["BQ_DRY"] = "1"
sys.path.insert(0, ROOT)
import bqueue as bq

fails = []
def check(name, ok):
    if not ok: fails.append(name); print("FAIL:", name)
    else: print("ok:", name)

try:
    tracker = os.path.join(TMP, "c5-opus-shadow-tracker.tsv")
    it = {"id": "w11-03-c5-test", "repo": "BLOOM", "base": "@trunk", "model": "money-astra",
          "prompt_file": "x.md", "areas": "packages/launch/test/x.test.ts", "depends": "-",
          "commit_subject": "test", "title": "C5 test", "adopt": "-", "kind": "code"}
    runner = bq.resolve_model("money-astra")

    # Disabled by default
    bq.SETTINGS["c5_opus_shadow_review"] = {"enabled": False, "target": 5, "model": "opus-xhigh", "tracker": tracker}
    revs_off = bq.reviewers_for(it, runner)
    check("disabled: money-astra gets Opus xhigh only (zero Fable)", len(revs_off) == 1 and revs_off[0]["model"] == "opus" and revs_off[0].get("effort") == "xhigh")

    # Enabled with 0/5 -> Fable high + Opus 5.6 xhigh
    bq.SETTINGS["c5_opus_shadow_review"] = {"enabled": True, "target": 5, "model": "opus-xhigh", "tracker": tracker}
    revs_on = bq.reviewers_for(it, runner)
    check("enabled 0/5: money-astra gets Opus xhigh (deduped, zero Fable)",
          len(revs_on) == 1 and revs_on[0]["model"] == "opus" and revs_on[0].get("effort") == "xhigh")

    check("zero Fable: the shadow cohort is retired", bq.c5_opus_shadow_active(it) is False)
    ok = bq.c5_opus_shadow_record(it, "https://github.com/cffbarkman-oss/BLOOM/pull/701", [(0, (0, 0, 0), "ok")], revs_on)
    check("zero Fable: the real reviewer list writes no tracker row", ok is False and bq.c5_opus_shadow_entries(tracker) == [])
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print("FAIL: " + ", ".join(fails) if fails else "all c5 shadow probes passed")
sys.exit(1 if fails else 0)
