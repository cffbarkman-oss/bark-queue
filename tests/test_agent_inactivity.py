"""P1.2 agent and later_gates inactivity timeout.
Run: python3 -I tests/test_agent_inactivity.py (scratch BQ_HOME, real subprocesses, no network)."""
import os, sys, json, time, tempfile, shutil, subprocess, importlib.util, signal
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqidle-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
json.dump({"secret_scan": False, "agent_timeout_min": 5, "agent_inactivity_min": 20, "agent_poll_seconds": 0.1,
           "later_gates_inactivity_min": 20, "later_gates_timeout_s": 30},
          open(os.path.join(home, "settings.json"), "w"))
json.dump({"r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}},
          open(os.path.join(home, "repos.json"), "w"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
os.environ.update(BQ_HOME=home, BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"))
os.environ.pop("BQ_DRY", None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings(); bq.DRY = False
fails = []
def check(name, cond):
    if not cond: fails.append(name)
LOG = []; bq.log = LOG.append
STOPPED = []
bq.stop_unit = lambda unit: STOPPED.append(unit)

def alive(pid):
    try: os.kill(pid, 0); return True
    except OSError: return False

# ---- (a) silent wedged subprocess is killed and returns rc 124 ----
wt = os.path.join(home, "wt-silent"); os.makedirs(wt)
json_out = os.path.join(home, "logs", "silent.json")
bq.sdir("silent-1")
t0 = time.time()
rc = bq.run_cmd(["bash", "-c", "sleep 30"], wt, json_out, id="silent-1", poll_s=0.1, inactivity_min=0.03)
elapsed = time.time() - t0
check("a silent agent returns rc 124", rc == 124)
check("a silent agent is killed well before the 30s sleep", elapsed < 20)
check("a silent agent logs the inactivity kill", any("inactivity kill" in m and "rc 124" in m for m in LOG))
check("a silent agent stop_unit is attempted when id is set", "bqa-silent-1" in STOPPED)
pid_left = None
try: pid_left = int(open(bq.P("state", "silent-1", "agent.pid")).read())
except Exception: pid_left = None
check("a silent agent pid file is cleaned up", pid_left is None)

# ---- (b) stdout / stderr / worktree mtime progress resets the inactivity clock ----
wt2 = os.path.join(home, "wt-active"); os.makedirs(wt2)
json_out2 = os.path.join(home, "logs", "active.json")
# writes stdout every 0.15s for ~1.2s; inactivity is 0.4s so a silent run would die, an active one must finish
script = (
    "python3 -c \""
    "import time,sys,os\n"
    "wt=sys.argv[1]\n"
    "for i in range(8):\n"
    "    print('tick', i, flush=True)\n"
    "    open(os.path.join(wt,'progress.txt'),'w').write(str(i))\n"
    "    time.sleep(0.15)\n"
    "\" " + wt2
)
t0 = time.time()
rc = bq.run_cmd(["bash", "-c", script], wt2, json_out2, id=None, poll_s=0.1, inactivity_min=0.4 / 60)
elapsed = time.time() - t0
check("b active long run is not killed", rc == 0)
check("b active run lasted long enough to have been killed if the clock never reset", elapsed >= 1.0)
check("b stdout reached json_out", "tick 7" in open(json_out2).read())

# stderr progress also resets
wt3 = os.path.join(home, "wt-err"); os.makedirs(wt3)
json_out3 = os.path.join(home, "logs", "err.json")
script_err = (
    "python3 -c \""
    "import time,sys\n"
    "for i in range(8):\n"
    "    sys.stderr.write('e%d\\n' % i); sys.stderr.flush(); time.sleep(0.15)\n"
    "\""
)
rc = bq.run_cmd(["bash", "-c", script_err], wt3, json_out3, id=None, poll_s=0.1, inactivity_min=0.4 / 60)
check("b stderr progress keeps the run alive", rc == 0)

# worktree-only progress (no stdout/stderr) also resets
wt4 = os.path.join(home, "wt-files"); os.makedirs(wt4)
json_out4 = os.path.join(home, "logs", "files.json")
script_wt = (
    "python3 -c \""
    "import time,os,sys\n"
    "wt=sys.argv[1]\n"
    "for i in range(8):\n"
    "    open(os.path.join(wt,'f.txt'),'w').write(str(i)); time.sleep(0.15)\n"
    "\" " + wt4
)
rc = bq.run_cmd(["bash", "-c", script_wt], wt4, json_out4, id=None, poll_s=0.1, inactivity_min=0.4 / 60)
check("b worktree mtime progress keeps the run alive", rc == 0)

# ---- (c) later_gates inactivity guard kills a silent gate run ----
co = os.path.join(home, "later-co"); os.makedirs(co)
d = os.path.join(home, "later-d"); os.makedirs(d)
bq.SETTINGS["later_gates_inactivity_min"] = 0.03
bq.SETTINGS["agent_poll_seconds"] = 0.1
bq.SETTINGS["later_gates_timeout_s"] = 30
LOG.clear(); STOPPED.clear()
t0 = time.time()
rc, out = bq.later_gates_run("gate-1", co, d, "sleep 30", False, timeout=30)
elapsed = time.time() - t0
check("c silent later_gates returns rc 124", rc == 124)
check("c silent later_gates is killed promptly", elapsed < 20)
check("c silent later_gates logs inactivity", any("later_gates" in m and "inactivity" in m for m in LOG))

# later_gates_inactivity_min falls back to agent_inactivity_min
bq.SETTINGS.pop("later_gates_inactivity_min", None)
bq.SETTINGS["agent_inactivity_min"] = 0.03
check("c fallback inactivity seconds uses agent_inactivity_min", abs(bq._later_inactivity_s() - 0.03 * 60) < 0.01)

# ---- latest_worktree_mtime skips heavy dirs and survives missing paths ----
wtm = os.path.join(home, "wt-mtime"); os.makedirs(os.path.join(wtm, "src"))
os.makedirs(os.path.join(wtm, "node_modules", "pkg"))
os.makedirs(os.path.join(wtm, ".git", "objects"))
os.makedirs(os.path.join(wtm, "dist"))
open(os.path.join(wtm, "src", "a.ts"), "w").write("a\n")
open(os.path.join(wtm, "package-lock.json"), "w").write("{}\n")
open(os.path.join(wtm, "node_modules", "pkg", "index.js"), "w").write("x\n")
open(os.path.join(wtm, ".git", "objects", "pack"), "w").write("x\n")
base_mt = bq.latest_worktree_mtime(wtm)
future = time.time() + 3600
os.utime(os.path.join(wtm, "node_modules", "pkg", "index.js"), (future, future))
os.utime(os.path.join(wtm, ".git", "objects", "pack"), (future, future))
check("latest_worktree_mtime ignores files changed inside node_modules/", bq.latest_worktree_mtime(wtm) < future - 10)
check("latest_worktree_mtime ignores files changed inside .git/", bq.latest_worktree_mtime(wtm) < future - 10)
os.utime(os.path.join(wtm, "src", "a.ts"), (future, future))
check("latest_worktree_mtime still sees a source file write", bq.latest_worktree_mtime(wtm) >= future - 1)
os.utime(os.path.join(wtm, "dist"), (future + 10, future + 10))
check("latest_worktree_mtime still sees dist/", bq.latest_worktree_mtime(wtm) >= future + 9)
os.utime(os.path.join(wtm, "package-lock.json"), (future + 20, future + 20))
check("latest_worktree_mtime still sees package-lock.json", bq.latest_worktree_mtime(wtm) >= future + 19)
check("latest_worktree_mtime of a missing dir is 0", bq.latest_worktree_mtime(os.path.join(home, "no-such-wt")) == 0.0)
check("latest_worktree_mtime of None is 0", bq.latest_worktree_mtime(None) == 0.0)
check("latest_worktree_mtime baseline was readable", base_mt > 0)

if fails:
    print("FAIL:", *fails, sep="\n  "); print("scratch home kept:", home); sys.exit(1)
shutil.rmtree(home, ignore_errors=True)
print("all probes pass")
