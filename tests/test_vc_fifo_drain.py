"""Worker-level probes for verified-cache slots, drain admission, startup failure and sandbox concurrency.
Run: python3 -I tests/test_vc_fifo_drain.py
"""
import os, sys, tempfile, importlib.util, json, threading, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqvcfifo-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
json.dump({"verified_cache": {"enabled": True, "max_running": 1}, "agent_cpus": 2}, open(os.path.join(home, "settings.json"), "w"))
json.dump({}, open(os.path.join(home, "repos.json"), "w"))
os.environ.update(BQ_HOME=home, BQ_DRY="1")
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
AG = sys.modules["bqlib.agents"]
fails = []
def check(name, ok):
    print(("ok: " if ok else "FAIL: ") + name)
    if not ok: fails.append(name)

AG._vc["line"] = ["spec-old", "need-a", "spec-new", "need-b"]
AG._vc["spec"] = {"spec-old", "spec-new"}
check("waiting check beats older speculative", AG._vc_turn("need-a") and not AG._vc_turn("spec-old"))
check("later waiting check does not jump the earlier waiting check", not AG._vc_turn("need-b"))
AG._vc["spec"] = {"spec-old", "spec-new", "need-a", "need-b"}
check("all speculative: earliest queued runs first", AG._vc_turn("spec-old") and not AG._vc_turn("spec-new"))

class Slow:
    def __init__(self): self.alive = True
    def is_alive(self): return self.alive
    def join(self, t=None): time.sleep(min(t or 0, 0.05))
th = Slow()
AG._vc["by_item"]["item"] = ("k", th, threading.Event(), "head")
drain = os.path.join(home, "state", "drain-restart")
open(drain, "w").write("{}")
t0 = time.time()
done = AG.vc_wait("item", "head", 30)
check("vc_wait returns during drain-restart", done is False and time.time() - t0 < 5 and th.alive)
os.remove(drain)
th.alive = False
check("vc_wait returns when the check ends", AG.vc_wait("item", "head", 5) is True)

cpus = AG.vc_cpus("verify-x")
check("verify unit gets 4 CPUs by default", cpus is None or len(cpus.split(",")) == 4)

src = open(os.path.join(ROOT, "bqlib", "github.py"), encoding="utf-8").read()
check("agent sandbox sets BARK_TEST_CONCURRENCY from agent_cpus", 'elif prefix == "bqa":' in src and "agent_cpus" in src)
check("only verify units take verified_cache cpus", 'str(id).startswith("verify-")' in src)

note_src = open(os.path.join(ROOT, "bqlib", "agents.py"), encoding="utf-8").read()
check("implement note forbids the full check while the verified cache is on", "do not run the full" in note_src and "scripts/affected.mjs" in note_src)
cli_src = open(os.path.join(ROOT, "bqlib", "cli.py"), encoding="utf-8").read()
check("verified CLI does not tell the agent to run the full check itself", "run the full check yourself" not in cli_src)

def inp(key, head="h"):
    return {"repo": "BLOOM", "key": key, "head": head, "tree": "t", "base": "b", "node": "22", "trunk": "main", "command": "check", "version": 1}

AG.vc_set_status = lambda *a, **k: None
AG.vc_prune = lambda *a, **k: None
AG.vc_ready = lambda *a, **k: False
started = []
release = threading.Event()
def fake_compute(id, inp, cancel=None, cold=False):
    started.append(inp["key"])
    release.wait(5)
    return "superseded"
AG.vc_compute = fake_compute

AG._vc.update(line=[], spec=set(), running=0, threads={}, by_item={})
cancel = threading.Event()
key = "a" * 64
thc = threading.Thread(target=AG._vc_work, args=("it", inp(key), cancel, None))
thc.start()
for _ in range(100):
    if started: break
    time.sleep(0.02)
check("worker entered compute", key in started)
cancel.set()
release.set()
thc.join(5)
check("cancelled worker releases its slot", AG._vc["running"] == 0 and not thc.is_alive())

started.clear(); release.clear()
AG._vc.update(line=[], spec=set(), running=1)
spec_key = "b" * 64
AG._vc["spec"].add(spec_key)
open(drain, "w").write("{}")
cancel2 = threading.Event()
ths = threading.Thread(target=AG._vc_work, args=("spec", inp(spec_key, "hs"), cancel2, None))
ths.start()
time.sleep(0.3)
AG._vc["running"] = 0
with AG._vc["cond"]:
    AG._vc["cond"].notify_all()
time.sleep(0.5)
check("queued speculative check does not start during drain", spec_key not in started and ths.is_alive())
os.remove(drain)
with AG._vc["cond"]:
    AG._vc["cond"].notify_all()
for _ in range(150):
    if spec_key in started: break
    time.sleep(0.02)
check("speculative check starts after drain ends", spec_key in started)
release.set()
ths.join(5)
check("speculative worker releases its slot", AG._vc["running"] == 0)

AG.DRY = False
AG._IS_RUNNER[0] = True
AG.vc_find = lambda *a, **k: None
class Boom(threading.Thread):
    def start(self):
        raise RuntimeError("no thread")
real_thread = threading.Thread
AG.threading.Thread = Boom
fail_key = "c" * 64
try:
    res = AG.vc_start("boom", inp(fail_key, "hb"))
except Exception as e:
    res = type(e).__name__
AG.threading.Thread = real_thread
check("failed thread start does not leave the key queued", res == "off" and fail_key not in AG._vc["line"])

print("FAILED" if fails else "all probes passed")
sys.exit(1 if fails else 0)
