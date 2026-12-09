"""Probe tests for the queue runner (rev-bq-02). Run: python3 -I tests/test_bqueue.py (no network, scratch BQ_HOME)."""
import os, sys, tempfile, importlib.util, json, time, datetime
home = tempfile.mkdtemp(prefix="bqtest-")
os.makedirs(os.path.join(home, "state")); os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"))
json.dump({"overlap_ignore_running": ["fold-*"]}, open(os.path.join(home, "settings.json"), "w"))
spec = importlib.util.spec_from_file_location("bq", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
fails = []
def check(name, cond):
    if not cond: fails.append(name)
# labels (bq1-001): an open owner item always means needs-owner-decision
check("owner after fix rounds", bq.merge_signal_for("done-blocked", "review still blocking after 2 fix rounds (blocking=1 high=0 owner-decision=2); PR left draft") == "needs-owner-decision")
check("owner direct", bq.merge_signal_for("done-blocked", "needs Charlie's decision on 1 item(s)") == "needs-owner-decision")
check("plain blocked", bq.merge_signal_for("done-blocked", "review still blocking after 2 fix rounds (blocking=1 high=0 owner-decision=0)") == "needs-attention")
check("done", bq.merge_signal_for("done", "") == "ready-to-merge")
# limit detection (bq2-002/003)
check("success mentioning quota", not bq.is_limit_error({}, "Review: quota exceeded handling is wrong " + "x" * 500, "", 0))
check("success only limit text", bq.is_limit_error({}, "You've hit your session limit · resets 1am (Europe/Stockholm)", "", 0))
check("failed run about rate limits", not bq.is_limit_error({"is_error": True}, "rate limit backoff test failed: too many requests 429", "", 124))
check("failed structured", bq.is_limit_error({"is_error": True, "api_error_type": "rate_limit_error"}, "", "", 1))
check("failed reached your limit", bq.is_limit_error({"is_error": True}, "You've reached your Fable limit · resets Dec 10, 7am", "", 1))
check("failed out of extra usage", bq.is_limit_error({"is_error": True}, "You're out of extra usage · resets 3pm", "", 1))
check("opencode go limit", bq.is_limit_error({"is_error": True}, '{"type": "provider.go-limit", "message": "OpenCode Go weekly usage limit reached"}', "", 0))
# reset parsing
now = time.time()
for t in ["resets 1am (Europe/Stockholm)", "resets Dec 10, 7am (Europe/Stockholm)", "resets in 1h 15m", "resets at 07:00", "resets tomorrow at 7am", "resets tomorrow at 07:00"]:
    e = bq.parse_reset(t); check("parse " + t, e is not None and now < e < now + 400 * 86400)
check("parse none", bq.parse_reset("no time here") is None)
e1, e2 = bq.parse_reset("resets at 07:00"), bq.parse_reset("resets tomorrow at 07:00")
check("tomorrow is later or equal", e2 >= e1)
# overlap (bq2-001): fold one-way; protected register exclusive; research never blocks
def it(id, areas, kind="code"): return {"id": id, "repo": "r", "areas": areas, "kind": kind, "prompt_file": "p.md", "model": "opus", "depends": "-", "base": "@trunk"}
bq.REPOS["r"] = {"trunk": "t", "slug": "x/y", "path": "/nonexistent"}
open(os.path.join(home, "prompts", "p.md") if os.path.isdir(os.path.join(home, "prompts")) else (os.makedirs(os.path.join(home, "prompts")) or os.path.join(home, "prompts", "p.md")), "w").write("x")
bq.resolve_model = lambda m: {"runner": "claude", "model": "opus", "key": "opus"}
fold = it("fold-x", "packages/a/,docs/audit/"); prot = it("prot-x", "packages/b/,docs/audit/protected-changes.md"); other = it("other-x", "packages/a/")
r = lambda x, running: bq.item_reason(x, [], running, {"r": []})
check("fold waits for protected register", r(fold, {"prot-x": prot}) is not None)
check("protected waits for fold on register", r(prot, {"fold-x": fold}) is not None)
check("fold does not wait for other", r(fold, {"other-x": other}) is None)
check("other waits for fold", r(other, {"fold-x": fold}) is not None)
check("research never blocks", r(other, {"res-x": it("res-x", "packages/a/", "research")}) is None)
print("FAIL: " + ", ".join(fails) if fails else "all probes pass"); sys.exit(1 if fails else 0)
