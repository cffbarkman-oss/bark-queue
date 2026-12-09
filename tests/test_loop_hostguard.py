"""Dry loop test: the real _loop_once with a forced host hold. Run: python3 -I tests/test_loop_hostguard.py"""
import os, sys, tempfile, importlib.util, json, time, threading
home = tempfile.mkdtemp(prefix="bqtest-loop-")
for d in ("state", "prompts"): os.makedirs(os.path.join(home, d))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"))
json.dump({"claude_slots": 5, "host_guard": {"claude_psi_hold": 0, "claude_busy_hold": 0, "claude_psi_release": -1, "claude_busy_release": -1, "trickle_minutes": 4}, "poll_seconds": 1}, open(os.path.join(home, "settings.json"), "w"))
fx = os.path.join(home, "fx.json"); json.dump({"prs": {"r": []}, "states": {}}, open(fx, "w")); os.environ["BQ_FIXTURE_PRS"] = fx
json.dump({"r": {"trunk": "t", "slug": "x/y", "path": "/nonexistent"}}, open(os.path.join(home, "repos.json"), "w"))
json.dump({"opus": {"runner": "claude", "model": "opus", "effort": "high", "review": "opus"}}, open(os.path.join(home, "models.json"), "w"))
open(os.path.join(home, "prompts", "p.md"), "w").write("x")
cols = ["id", "repo", "base", "model", "prompt_file", "areas", "depends", "commit_subject", "title", "adopt", "kind"]
rows = [dict(id=f"i{n}", repo="r", base="@t", model="opus", prompt_file="p.md", areas=f"a{n}/", depends="-" if n < 4 else "i0", commit_subject="x", title="t", adopt="-", kind="code") for n in range(5)]
open(os.path.join(home, "queue.tsv"), "w").write("#" + "\t".join(cols) + "\n" + "\n".join("\t".join(r[c] for c in cols) for r in rows) + "\n")
spec = importlib.util.spec_from_file_location("bq", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.log = lambda m: None
bq.run_item = lambda it: time.sleep(30)
bq.global_reason = lambda items: None
bq.opencode_usage_note = lambda: None
bq.sync_md = lambda: None
fails = []
def check(n, c):
    if not c: fails.append(n)
workers, running = {}, {}
bq._LAST_START[0] = time.time() - 45 * 60
bq._loop_once(workers, running)
check("one start passes the throttle", len(workers) == 1)
check("last start reset", time.time() - bq.last_start_ts() < 5)
bq._loop_once(workers, running)
check("second start throttled", len(workers) == 1)
held = [i["id"] for i in bq.parse_tsv(bq.QUEUE_TSV) if (bq.sget(i["id"], "waiting") or "").startswith("host busy")]
check("held items show the host reason, blocked items keep their real reason", len(held) == 3 and (bq.sget("i4", "waiting") or "").startswith("depends on"))
st = open(os.path.join(home, "STATUS.md")).read()
check("status has Host line", "- Host: CPU busy" in st and "- Last start:" in st and "- Waiting on:" in st)
check("throttle visible in status", "THROTTLING claude" in st)
bq._LAST_START[0] = time.time() - 45 * 60
bq._HOST["trickle"]["claude"] = time.time()   # a start just happened, so none is allowed now
bq._loop_once(workers, running)
check("stall alert raised (ready items held, nothing started 45 min)", bq.STALL_STATE["alert"].startswith("STALL") and "STALL" in open(os.path.join(home, "STATUS.md")).read())
print("FAIL: " + ", ".join(fails) if fails else "loop dry test ok"); sys.exit(1 if fails else 0)
