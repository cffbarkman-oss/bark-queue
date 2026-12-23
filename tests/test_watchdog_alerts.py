"""P0.4 watchdog push alerting: heartbeat, stall-alert age, STOP > 30 min, alerts.jsonl, hook failures never crash.
Run: python3 -I tests/test_watchdog_alerts.py"""
import os, sys, json, time, tempfile, shutil, subprocess, importlib.util
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqwatch-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
json.dump({"secret_scan": False, "wait_for_processes": [], "stop_alert_minutes": 30, "alert_rate_limit_minutes": 30,
           "alert_cmd": None, "alert_webhook": None}, open(os.path.join(home, "settings.json"), "w"))
json.dump({}, open(os.path.join(home, "repos.json"), "w"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"))
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings()
fails = []
def check(name, cond):
    if not cond: fails.append(name)

# emit_alert always writes alerts.jsonl even with no cmd/webhook
rec = bq.emit_alert("probe", "hello", severity="P0", force=True)
check("emit_alert returns a record", rec.get("key") == "probe" and rec.get("message") == "hello")
lines = open(bq.P("state", "alerts.jsonl")).read().strip().splitlines()
check("alerts.jsonl has a JSON line", lines and json.loads(lines[-1])["key"] == "probe")
check("delivery records not-configured hooks", json.loads(lines[-1])["delivery"]["cmd"] == "not-configured")

# failing alert_cmd never raises
bq.SETTINGS["alert_cmd"] = [sys.executable, "-c", "raise SystemExit(7)"]
try:
    rec = bq.emit_alert("cmd-fail", "x", force=True)
    check("failing alert_cmd is recorded and does not raise", "exit 7" in str(rec["delivery"]["cmd"]))
except Exception as e:
    check(f"failing alert_cmd raised {type(e).__name__}", False)
bq.SETTINGS["alert_cmd"] = None

# failing webhook never raises
bq.SETTINGS["alert_webhook"] = "http://127.0.0.1:1/no-such-alert"
try:
    rec = bq.emit_alert("hook-fail", "x", force=True)
    check("failing webhook is recorded and does not raise", str(rec["delivery"]["webhook"]).startswith("error:"))
except Exception as e:
    check(f"failing webhook raised {type(e).__name__}", False)
bq.SETTINGS["alert_webhook"] = None

# rate limit: second emit within 30 min is rate_limited
bq.emit_alert("rate", "one", force=False)
rec2 = bq.emit_alert("rate", "two", force=False)
check("second alert of the same key is rate-limited", rec2.get("rate_limited") is True)

# watchdog: STOP older than 30 min without TTL emits; does not return before alerting
open(bq.STOPFILE, "w").write("legacy\n")
old = time.time() - 31 * 60
os.utime(bq.STOPFILE, (old, old))
# heartbeat fresh so that path is quiet
open(bq.HEARTBEAT_FILE, "w").write(str(int(time.time())) + "\n")
class A: pass
try:
    bq.cmd_watchdog(A())
    crashed = False
except Exception as e:
    crashed = True; check(f"watchdog raised {type(e).__name__}: {e}", False)
text = open(bq.P("state", "alerts.jsonl")).read()
check("watchdog alerts on non-TTL STOP older than 30 min", "stop-held" in text)
check("watchdog does not start the runner while STOP exists", os.path.exists(bq.STOPFILE))

# expired TTL STOP is removed and does not block
bq.write_stop(reason="ttl", ttl_min=1)
meta = json.load(open(bq.STOPFILE)); meta["expires_at"] = time.time() - 2
json.dump(meta, open(bq.STOPFILE, "w"))
bq.cmd_watchdog(A())
check("watchdog removes an expired TTL STOP", not os.path.exists(bq.STOPFILE))

# stale stall-alert
open(bq.P("state", "stall-alert"), "w").write("STALL: probe\n")
os.utime(bq.P("state", "stall-alert"), (time.time() - 700, time.time() - 700))
bq.cmd_watchdog(A())
check("watchdog alerts when stall-alert is older than 10 min", "stall-alert-stale" in open(bq.P("state", "alerts.jsonl")).read())

# heartbeat > 10 min: write stall-alert and alert. tmux is usually absent in this sandbox; the heartbeat branch
# requires tmux alive. Call emit path via a stale heartbeat file and, if tmux is missing, still require no crash.
open(bq.HEARTBEAT_FILE, "w").write(str(int(time.time() - 700)) + "\n")
try: bq.cmd_watchdog(A()); check("watchdog heartbeat path does not crash", True)
except Exception as e: check(f"watchdog heartbeat crashed: {e}", False)

if fails:
    print("FAIL:", *fails, sep="\n  "); print("scratch home kept:", home); sys.exit(1)
shutil.rmtree(home, ignore_errors=True)
print("all probes pass")
