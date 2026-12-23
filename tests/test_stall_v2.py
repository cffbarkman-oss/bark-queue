"""P0.3 check_stall v2: no-start stall for any cause, ZERO-LANES-ACTIVE, pool-reset pause exception.
Run: python3 -I tests/test_stall_v2.py"""
import os, sys, json, time, tempfile, shutil, importlib.util
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqstall-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
json.dump({"secret_scan": False, "wait_for_processes": [], "stall_alert_idle_minutes": 20, "stall_alert_minutes": 30,
           "zero_lanes_alert_minutes": 10, "claude_slots": 1}, open(os.path.join(home, "settings.json"), "w"))
json.dump({"r": {"path": "/x", "slug": "o/r", "trunk": "main"}}, open(os.path.join(home, "repos.json"), "w"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
open(os.path.join(home, "prompts", "p.md"), "w").write("x\n")
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"))
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings()
fails = []
def check(name, cond):
    if not cond: fails.append(name)

def item(id):
    return {"id": id, "repo": "r", "areas": "src/a/", "kind": "-", "prompt_file": "p.md", "model": "opus", "depends": "-", "base": "@trunk"}

pending = [item("q1")]
# force last start into the past
bq._LAST_START[0] = time.time() - 25 * 60
open(bq.LAST_START_FILE, "w").write(str(int(bq._LAST_START[0])) + "\n")

# idle 25 min, 0 workers: stall (20 min threshold) with cause STOP
open(bq.P("state", "stall-alert"), "w").write("")
bq.check_stall(pending, [], [], "STOP file present", workers={}, pending=pending, running={}, brake=False, unknown={}, lanes=1)
alert = open(bq.P("state", "stall-alert")).read() if os.path.exists(bq.P("state", "stall-alert")) else ""
check("no-start stall fires at 0 workers after 20 min", "STALL:" in alert and "cause: STOP" in alert)

# brake cause
bq._LAST_START[0] = time.time() - 25 * 60
bq.check_stall(pending, [], [], "", workers={}, pending=pending, running={}, brake=True, brake_why="brake: x", unknown={}, lanes=1)
alert = open(bq.P("state", "stall-alert")).read()
check("stall classifies brake", "cause: brake" in alert)

# unknown GitHub list
bq.check_stall(pending, [], [], "", workers={}, pending=pending, running={}, brake=False, unknown={"r": "unknown"}, lanes=1)
alert = open(bq.P("state", "stall-alert")).read()
check("stall classifies unknown open-PR list", "cause: unknown" in alert)

# drain-restart cause
bq.check_stall(pending, [], [], "draining for restart", workers={}, pending=pending, running={}, lanes=1)
alert = open(bq.P("state", "stall-alert")).read()
check("stall classifies drain-restart", "cause: drain-restart" in alert)

# lanes == 0
bq.check_stall(pending, [], [], "", workers={}, pending=pending, running={}, lanes=0)
alert = open(bq.P("state", "stall-alert")).read()
check("stall classifies lanes == 0", "cause: lanes == 0" in alert)

# 100%-blocked queue
bq.sset("q1", "waiting", "depends on other (not done)")
bq.check_stall(pending, [], [], "", workers={}, pending=pending, running={}, lanes=1)
alert = open(bq.P("state", "stall-alert")).read()
check("stall classifies 100%-blocked queue", "cause: 100%-blocked queue" in alert)

# host_guard
bq.check_stall(pending, [], ["q1"], "", workers={}, pending=pending, running={}, lanes=1)
alert = open(bq.P("state", "stall-alert")).read()
check("stall classifies host_guard", "cause: host_guard" in alert)

# ZERO-LANES-ACTIVE after 10 min
open(bq.ZERO_LANES_FILE, "w").write(str(time.time() - 11 * 60) + "\n")
bq._LAST_START[0] = time.time()  # no-start clock fresh; zero-lanes is independent
bq.check_stall(pending, [], [], "", workers={}, pending=pending, running={}, lanes=1)
alert = open(bq.P("state", "stall-alert")).read()
check("ZERO-LANES-ACTIVE P0 fires after 10 min with 0 workers and pending", "ZERO-LANES-ACTIVE" in alert)
check("ZERO-LANES writes stall-alert", os.path.exists(bq.P("state", "stall-alert")))

# intentional pool reset pause: all needed pools paused with future reset -> no ZERO-LANES
bq.set_pause(time.time() + 3600, "claude")
open(bq.ZERO_LANES_FILE, "w").write(str(time.time() - 11 * 60) + "\n")
if os.path.exists(bq.P("state", "stall-alert")): os.remove(bq.P("state", "stall-alert"))
bq.check_stall(pending, [], [], "", workers={}, pending=pending, running={}, lanes=1)
alert = open(bq.P("state", "stall-alert")).read() if os.path.exists(bq.P("state", "stall-alert")) else ""
check("ZERO-LANES does not fire during an intentional pool reset pause", "ZERO-LANES-ACTIVE" not in alert)

# workers > 0 uses 30 min threshold: 25 min idle is not a no-start stall
os.remove(bq.pause_file("claude")) if os.path.exists(bq.pause_file("claude")) else None
class Alive:
    def is_alive(self): return True
bq._LAST_START[0] = time.time() - 25 * 60
if os.path.exists(bq.ZERO_LANES_FILE): os.remove(bq.ZERO_LANES_FILE)
bq.check_stall(pending, ["q1"], [], "", workers={"q1": Alive()}, pending=pending, running={"q1": pending[0]}, lanes=1)
alert = open(bq.P("state", "stall-alert")).read() if os.path.exists(bq.P("state", "stall-alert")) else ""
check("25 min idle with workers > 0 is below the 30 min busy threshold", "STALL:" not in alert)

if fails:
    print("FAIL:", *fails, sep="\n  "); print("scratch home kept:", home); sys.exit(1)
shutil.rmtree(home, ignore_errors=True)
print("all probes pass")
