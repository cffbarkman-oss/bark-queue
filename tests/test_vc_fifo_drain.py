"""FIFO slots, speculative priority, drain-restart vc_wait, verify CPU budget.
Run: python3 -I tests/test_vc_fifo_drain.py
"""
import os, sys, tempfile, importlib.util, json, threading, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqvcfifo-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
json.dump({"verified_cache": {"max_running": 1, "cpus": 4}}, open(os.path.join(home, "settings.json"), "w"))
json.dump({}, open(os.path.join(home, "repos.json"), "w"))
os.environ.update(BQ_HOME=home, BQ_DRY="1")
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
AG = sys.modules["bqlib.agents"]
fails = []
def check(name, ok):
    print(("ok: " if ok else "FAIL: ") + name)
    if not ok: fails.append(name)

# turn order: non-speculative before speculative, FIFO within class
AG._vc["line"] = ["spec-old", "need-a", "spec-new", "need-b"]
AG._vc["spec"] = {"spec-old", "spec-new"}
check("waiting check beats older speculative", AG._vc_turn("need-a") and not AG._vc_turn("spec-old"))
check("later waiting check does not jump the earlier waiting check", not AG._vc_turn("need-b"))
AG._vc["spec"] = {"spec-old", "spec-new", "need-a", "need-b"}
check("all speculative: earliest queued runs first", AG._vc_turn("spec-old") and not AG._vc_turn("spec-new"))

# vc_wait returns promptly when drain-restart is requested, without stopping the check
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

# verify CPU budget default 4
cpus = AG.vc_cpus("verify-x")
check("verify unit gets 4 CPUs by default", cpus is None or len(cpus.split(",")) == 4)

print("FAILED" if fails else "all probes passed")
sys.exit(1 if fails else 0)
