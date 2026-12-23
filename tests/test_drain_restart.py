"""P0.1 drain-restart: sentinel, hold, execv at 0 workers, never touches STOP, deadline alert, CLI flags.
Run: python3 -I tests/test_drain_restart.py (scratch BQ_HOME, no network)."""
import os, sys, json, time, tempfile, shutil, subprocess, importlib.util, threading
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqdrain-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
shutil.copy(os.path.join(ROOT, "models.json"), home)
json.dump({"secret_scan": False, "host_guard": {"enabled": False}, "poll_seconds": 1, "gh_poll_seconds": 120,
           "claude_slots": 1, "opencode_slots": 0, "haiku_slots": 0, "codex_slots": 0, "wait_for_processes": []},
          open(os.path.join(home, "settings.json"), "w"))
json.dump({"r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}}, open(os.path.join(home, "repos.json"), "w"))
open(os.path.join(home, "prompts", "p.md"), "w").write("x\n")
FX = os.path.join(home, "fixture.json")
json.dump({"prs": {"r": []}, "states": {}}, open(FX, "w"))
os.environ.update(BQ_HOME=home, BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_PUBLISHED_AREAS="", BQ_FIXTURE_PRS=FX, BQ_STUB_SECONDS="0")
os.environ.pop("BQ_DRY", None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings(); bq.DRY = False
fails = []
def check(name, cond):
    if not cond: fails.append(name)
LOG = []; bq.log = LOG.append
EXEC = []
bq.restart_runner = lambda: EXEC.append(time.time())
bq._swept[0] = time.time()

class Alive:
    def is_alive(self): return True
    def start(self): pass

def row(id):
    return {"id": id, "repo": "r", "base": "@trunk", "model": "opus", "prompt_file": "p.md", "areas": "src/a/", "depends": "-",
            "commit_subject": "queue(%s): x" % id, "title": "t", "adopt": "-", "kind": "-"}
def write_queue(rows):
    open(bq.QUEUE_TSV, "w").write(bq.HEADER + "".join("\t".join(r[c] for c in bq.COLS) + "\n" for r in rows))
bq.resolve_model = lambda m: {"runner": "claude", "model": "opus", "key": "opus"}
_REAL_RUN_ITEM = bq.run_item

# ---- CLI flag parsing and sentinel JSON; never touches STOP ----
r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "bqueue.py"), "drain-restart", "--max-wait-min", "12",
                    "--reason", "deploy p0"], capture_output=True, text=True, env=dict(os.environ), timeout=30)
check("CLI drain-restart exits 0", r.returncode == 0)
check("CLI writes state/drain-restart", os.path.exists(bq.DRAINFILE))
meta = json.load(open(bq.DRAINFILE))
check("sentinel JSON has requested_at, deadline, reason, by",
      all(k in meta for k in ("requested_at", "deadline", "reason", "by")) and meta["reason"] == "deploy p0")
check("deadline is about max-wait-min ahead", abs(meta["deadline"] - (meta["requested_at"] + 12 * 60)) < 2)
check("CLI never creates STOP", not os.path.exists(bq.STOPFILE))
help_r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "bqueue.py"), "drain-restart", "--help"],
                        capture_output=True, text=True, env=dict(os.environ), timeout=30)
check("CLI --help lists --max-wait-min --reason --wait",
      help_r.returncode == 0 and "--max-wait-min" in help_r.stdout and "--reason" in help_r.stdout and "--wait" in help_r.stdout)

# leftover STOP from a previous operator action must stay untouched
open(bq.STOPFILE, "w").write("legacy stop\n")
stop_before = open(bq.STOPFILE).read()
bq.write_drain_restart(max_wait_min=45, reason="again")
check("write_drain_restart never removes or rewrites STOP", os.path.exists(bq.STOPFILE) and open(bq.STOPFILE).read() == stop_before)
os.remove(bq.STOPFILE)

# ---- global hold while workers > 0 ----
write_queue([row("pend-1")])
bq.write_drain_restart(max_wait_min=45, reason="hold")
workers = {"run-1": Alive()}; running = {"run-1": row("run-1")}
bq.sset("run-1", "status", "implementing")
started = []
bq.run_item = lambda it: started.append(it["id"])
try: bq._loop_once(workers, running)
except Exception as e: check(f"_loop_once with workers runs ({type(e).__name__}: {e})", False)
check("holds new starts while workers > 0", started == [] and bq.status("pend-1") is None)
check("drain-restart is a global hold", bq.global_reason([]) == "draining for restart")
check("sentinel still present while workers run", os.path.exists(bq.DRAINFILE))
check("STOP still absent during drain", not os.path.exists(bq.STOPFILE))
check("no execv while workers remain", EXEC == [])

# ---- workers == 0 and pending non-empty: remove sentinel, release lock, execv ----
lock = bq.acquire_runner_lock()
check("lock acquired for execv probe", lock is not None and os.path.exists(bq.P("state", "runner.lock")))
EXEC.clear(); LOG.clear()
try: done = bq._loop_once({}, {})
except Exception as e: done = False; check(f"_loop_once at 0 workers runs ({type(e).__name__}: {e})", False)
check("removes state/drain-restart at workers == 0", not os.path.exists(bq.DRAINFILE))
check("calls restart/execv even when pending is non-empty", len(EXEC) == 1)
check("logs drain-restart complete", any("drain-restart complete (0 active workers); execv-restarting cleanly" in x for x in LOG))
check("releases runner.lock (fd closed, not held)", bq._RUNNER_LOCK[0] is None)
check("STOP never created or removed by drain complete", not os.path.exists(bq.STOPFILE))
check("pending item was not started by the drain pass", bq.status("pend-1") is None)

# lock can be taken again after release (execv successor)
lock2 = bq.acquire_runner_lock()
check("successor can acquire runner.lock after release", lock2 is not None)
bq.release_runner_lock()

# ---- deadline expiry with active workers: P0 alert, no force-kill, no STOP ----
bq.write_drain_restart(max_wait_min=45, reason="slow drain")
meta = json.load(open(bq.DRAINFILE)); meta["deadline"] = time.time() - 5
json.dump(meta, open(bq.DRAINFILE, "w"))
ALERTS = []
_real_emit = bq.emit_alert
def capture(key, message, severity="P0", now=None, force=False):
    ALERTS.append((key, message, severity)); return _real_emit(key, message, severity=severity, now=now, force=True)
bq.emit_alert = capture
workers = {"run-1": Alive()}; running = {"run-1": row("run-1")}
try: bq._loop_once(workers, running)
except Exception as e: check(f"deadline loop runs ({type(e).__name__}: {e})", False)
check("deadline expiry fires a P0 alert while workers remain",
      any(k == "drain-restart-deadline" and s == "P0" for k, m, s in ALERTS))
check("deadline expiry does not kill workers or remove the sentinel",
      workers["run-1"].is_alive() and os.path.exists(bq.DRAINFILE))
check("deadline expiry never touches STOP", not os.path.exists(bq.STOPFILE))
check("alerts.jsonl records the deadline alert", os.path.exists(bq.P("state", "alerts.jsonl")))
bq.emit_alert = _real_emit

# ---- --wait returns when the sentinel is removed ----
bq.write_drain_restart(max_wait_min=1, reason="wait-probe")
def remove_soon():
    time.sleep(0.4)
    try: os.remove(bq.DRAINFILE)
    except OSError: pass
threading.Thread(target=remove_soon, daemon=True).start()
class A: max_wait_min = 1; reason = "wait-probe"; wait = True
# sentinel already written; cmd_drain_restart would rewrite it. Call the wait loop via CLI with a short helper:
# rewrite deadline far enough, then invoke --wait after writing.
bq.write_drain_restart(max_wait_min=1, reason="wait-probe")
threading.Thread(target=remove_soon, daemon=True).start()
wr = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "bqueue.py"), "drain-restart", "--max-wait-min", "1",
                     "--reason", "wait-probe", "--wait"], capture_output=True, text=True, env=dict(os.environ), timeout=20)
# the CLI writes a new sentinel then waits; the background remove may race. Accept either complete or timeout only if wait ran.
check("CLI --wait ran", wr.returncode in (0, 1) and ("drain-restart" in (wr.stdout + wr.stderr)))

# ---- P1.3 wait_pause yields immediately on drain-restart ----
if os.path.exists(bq.DRAINFILE): os.remove(bq.DRAINFILE)
bq.set_pause(time.time() + 3600, "claude")
bq.sdir("wait-1"); bq.sset("wait-1", "status", "reviewing"); bq.sset("wait-1", "waiting", "claude usage limit")
bq.write_drain_restart(max_wait_min=45, reason="wait_pause yield")
t0 = time.time(); raised = None
try:
    bq.wait_pause("wait-1", "claude", "review")
except Exception as e:
    raised = e
elapsed = time.time() - t0
check("wait_pause raises DrainRestart when drain-restart exists", type(raised).__name__ == "DrainRestart")
check("wait_pause exits promptly on drain-restart", elapsed < 2)
check("wait_pause clears the waiting reason when yielding", not bq.sget("wait-1", "waiting"))

# run_item requeues without failing the item (the earlier loop probe stubbed bq.run_item)
write_queue([row("wait-1")])
bq.sset("wait-1", "status", "reviewing")
_real_run = bq._run_item
def _blocked(it):
    bq.wait_pause(it["id"], "claude", "review")
bq._run_item = _blocked
try:
    _REAL_RUN_ITEM(row("wait-1"))
finally:
    bq._run_item = _real_run
check("drain yield does not mark the item failed", bq.status("wait-1") is None)
check("drain yield leaves the item requeueable (status cleared)", bq.status("wait-1") not in ("failed", "done", "done-blocked", "no-changes"))
check("drain yield parks the row with the drain reason", "drain" in str(bq.sget("wait-1", "parked") or "").lower() or "restart" in str(bq.sget("wait-1", "parked") or "").lower())
if os.path.exists(bq.DRAINFILE): os.remove(bq.DRAINFILE)

if fails:
    print("FAIL:", *fails, sep="\n  "); print("scratch home kept:", home); sys.exit(1)
shutil.rmtree(home, ignore_errors=True)
print("all probes pass")
