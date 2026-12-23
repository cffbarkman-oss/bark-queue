"""P0.2 STOP --reason / --ttl-min, TTL expiry, legacy touch STOP, status display.
Run: python3 -I tests/test_stop_ttl.py"""
import os, sys, json, time, tempfile, shutil, subprocess, importlib.util
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqstop-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
json.dump({"secret_scan": False, "wait_for_processes": [], "stop_alert_minutes": 30}, open(os.path.join(home, "settings.json"), "w"))
json.dump({"r": {"path": "/x", "slug": "o/r", "trunk": "main"}}, open(os.path.join(home, "repos.json"), "w"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_PUBLISHED_AREAS="")
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
fails = []
def check(name, cond):
    if not cond: fails.append(name)

# CLI JSON STOP
r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "bqueue.py"), "stop", "--reason", "maintenance", "--ttl-min", "15"],
                   capture_output=True, text=True, env=dict(os.environ), timeout=30)
check("stop CLI exits 0", r.returncode == 0)
meta = json.load(open(bq.STOPFILE))
check("STOP JSON has requested_at, reason, ttl_min, expires_at",
      meta.get("reason") == "maintenance" and float(meta.get("ttl_min")) == 15 and meta.get("expires_at") and meta.get("requested_at"))
check("global_reason holds while TTL STOP is live", bq.global_reason([]) == "STOP file present")

# status shows reason / TTL, keeps STOP: True
st = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "bqueue.py"), "status"],
                    capture_output=True, text=True, env=dict(os.environ), timeout=30)
check("status shows STOP True with reason", st.returncode == 0 and "STOP: True" in st.stdout and "maintenance" in st.stdout)

# TTL expiry resumes
meta["expires_at"] = time.time() - 1
json.dump(meta, open(bq.STOPFILE, "w"))
check("expired TTL STOP is not a hold", bq.global_reason([]) is None)
check("expired TTL STOP is removed", not os.path.exists(bq.STOPFILE))

# legacy touch STOP / timestamp text still holds
open(bq.STOPFILE, "w").write("2026-12-23 00:00 CET\n")
check("legacy timestamp STOP still holds", bq.global_reason([]) == "STOP file present")
os.remove(bq.STOPFILE)
open(bq.STOPFILE, "w").close()
check("plain touch STOP still holds", bq.global_reason([]) == "STOP file present")
legacy = bq.read_stop_meta()
check("legacy STOP has no expires_at", legacy and legacy.get("expires_at") is None)

# resume
r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "bqueue.py"), "resume"],
                   capture_output=True, text=True, env=dict(os.environ), timeout=30)
check("resume removes STOP", r.returncode == 0 and not os.path.exists(bq.STOPFILE))

if fails:
    print("FAIL:", *fails, sep="\n  "); print("scratch home kept:", home); sys.exit(1)
shutil.rmtree(home, ignore_errors=True)
print("all probes pass")
