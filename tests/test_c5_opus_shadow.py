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

    # Record 5 distinct PRs; idempotent for same item
    for idx in range(1, 6):
        row_it = dict(it, id=f"c5-item-{idx}")
        ok1 = bq.c5_opus_shadow_record(row_it, f"https://github.com/cffbarkman-oss/BLOOM/pull/{700+idx}",
                                       [(0, (0, 0, 0), "ok"), (1, (0, 0, 0), "ok")], [{"model": "fable", "effort": "high"}, revs_on[0]])
        ok_dup = bq.c5_opus_shadow_record(row_it, f"https://github.com/cffbarkman-oss/BLOOM/pull/{700+idx}",
                                          [(0, (0, 0, 0), "ok"), (1, (0, 0, 0), "ok")], [{"model": "fable", "effort": "high"}, revs_on[0]])
        check(f"record slot {idx}/5 once (idempotent)", ok1 is True and ok_dup is False)

    entries = bq.c5_opus_shadow_entries(tracker)
    check("tracker has exactly 5 entries", len(entries) == 5 and entries[0][0] == "1/5" and entries[4][0] == "5/5")

    # 6th new C5 item no longer gets shadow reviewer once 5/5 reached
    it6 = dict(it, id="c5-item-6")
    revs_done = bq.reviewers_for(it6, runner)
    check("5/5 reached: 6th C5 item keeps Opus xhigh (zero Fable)", len(revs_done) == 1 and revs_done[0]["model"] == "opus" and revs_done[0].get("effort") == "xhigh")
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print("FAIL: " + ", ".join(fails) if fails else "all c5 shadow probes passed")
sys.exit(1 if fails else 0)
