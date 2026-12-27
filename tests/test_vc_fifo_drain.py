"""Worker-level probes for verified-cache slots, drain admission, startup failure and sandbox concurrency.
Run: python3 -I tests/test_vc_fifo_drain.py
"""
import os, sys, tempfile, importlib.util, json, threading, time, shutil, subprocess, atexit
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = os.path.realpath(tempfile.mkdtemp(prefix="bqvcfifo-"))
atexit.register(shutil.rmtree, home, True)
for d in ("state", "prompts", "logs", "reports"): os.makedirs(os.path.join(home, d))
VROOT = os.path.join(home, "verified")
json.dump({"verified_cache": {"enabled": True, "max_running": 1, "root": VROOT}, "agent_cpus": 2}, open(os.path.join(home, "settings.json"), "w"))
json.dump({}, open(os.path.join(home, "repos.json"), "w"))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0")
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
AG = sys.modules["bqlib.agents"]; GH = sys.modules["bqlib.github"]
fails = []
def check(name, ok):
    print(("ok: " if ok else "FAIL: ") + name)
    if not ok: fails.append(name)
def until(f, s=5.0):
    end = time.time() + s
    while time.time() < end:
        if f(): return True
        time.sleep(0.01)
    return f()
VC = AG.SETTINGS["verified_cache"]
drain = os.path.join(home, "state", "drain-restart")
def set_drain(on):
    if on: open(drain, "w").write("{}")
    elif os.path.exists(drain): os.remove(drain)
    with AG._vc["cond"]: AG._vc["cond"].notify_all()
def reset():
    AG._vc.update(line=[], spec=set(), running=0, threads={}, by_item={}, tries={}, shutdown=False); GH.VC_CPU_HELD.clear()
def inp(ch, head=None):
    return {"repo": "BLOOM", "key": ch * 64, "head": head or ch * 40, "tree": "t", "base": "b", "node": 22, "trunk": "main", "command": "check", "version": "1"}

AG._vc["line"] = ["spec-old", "need-a", "spec-new", "need-b"]
AG._vc["spec"] = {"spec-old", "spec-new"}
check("waiting check beats older speculative", AG._vc_turn("need-a") and not AG._vc_turn("spec-old"))
check("later waiting check does not jump the earlier waiting check", not AG._vc_turn("need-b"))
AG._vc["spec"] = {"spec-old", "spec-new", "need-a", "need-b"}
check("all speculative: earliest queued runs first", AG._vc_turn("spec-old") and not AG._vc_turn("spec-new"))
reset()

# restart recovery with real status and result files
pub, gone = inp("1"), inp("2")
AG.vc_set_status("BLOOM", pub["key"], "running", VROOT, item="r1", head=pub["head"], tree="t", base="b", node=22)
AG.vc_publish("BLOOM", pub["key"], {"check.txt": "ok\n", "exit-code": "0\n"}, dict(pub, item="r1", history_key="h" * 64), VROOT)
AG.vc_set_status("BLOOM", gone["key"], "queued", VROOT, item="r2", head=gone["head"], tree="t", base="b", node=22)
swept = AG.vc_sweep_stale(VROOT)
st = AG.vc_status("BLOOM", pub["key"], VROOT) or {}
check("restart keeps a result published before its status flipped", st.get("state") == "published" and st.get("head") == pub["head"] and st.get("history_key") == "h" * 64)
check("restart drops an unpublished queued status", gone["key"] in swept and AG.vc_status("BLOOM", gone["key"], VROOT) is None)

# sandbox arguments
AGROOT = os.path.join(home, "srv", "bark-work")
for d in (AGROOT + "/wt", AGROOT + "/repos", AGROOT + "/tmp"): os.makedirs(d)
bq.AGENT_ROOT = AGROOT
CL = os.path.join(AGROOT, "repos", "rq")
subprocess.run(["git", "init", "-q", "-b", "main", CL], check=True)
bq.REPOS["rq"] = {"trunk": "main", "slug": "o/rq", "path": os.path.join(home, "no-runner-clone")}
WTA = os.path.join(AGROOT, "wt", "bq-it-a"); os.makedirs(WTA)
open(os.path.join(home, "queue.tsv"), "w").write("it-a\trq\t@trunk\topus\tit-a.md\tdocs/x.md\t-\ts\tt\t-\tcode\n")
AG.SETTINGS["agent_user"] = {"enabled": True, "kinds": ["code"], "items": ["*"], "exclude": []}
REAL_RUN = subprocess.run
def fake_run(cmd, *a, **k):
    if list(cmd[:1]) == ["sudo"]: return subprocess.CompletedProcess(cmd, 0, "", "")
    return REAL_RUN(cmd, *a, **k)
bq.subprocess.run = fake_run
real_count = os.cpu_count
os.cpu_count = lambda: 16
bq.DRY = False
def conc(uid, wt, prefix):
    u = bq.sandbox_cmd(uid, wt, ["true"], prefix)
    ps = [u[i + 1] for i in range(u.index("--")) if u[i] == "-p"]
    v = [p.split("=", 2)[2] for p in ps if p.startswith("Environment=BARK_TEST_CONCURRENCY=")]
    return v[0] if v else None
check("agent unit concurrency matches agent_cpus", conc("it-a", WTA, "bqa") == "2" and len(AG.agent_cpus("it-a").split(",")) == 2)
check("verify unit concurrency matches its 4 CPUs", conc("verify-it-a", "/tmp/wt", "bqv") == "4" and len(AG.vc_cpus("verify-it-a").split(",")) == 4)
check("other units get no concurrency setting", conc("later-it-a", "/tmp/wt", "bqv") is None and conc("it-a", WTA, "bqs") is None)
os.cpu_count = lambda: 32
AG.SETTINGS["agent_cpus"] = 12; VC["cpus"] = 12; AG._cpu_picks.clear()
check("above 8 CPUs affinity and concurrency still agree",
      conc("it-a", WTA, "bqa") == "8" and len(AG.agent_cpus("it-a").split(",")) == 8
      and conc("verify-it-a", "/tmp/wt", "bqv") == "8" and len(AG.vc_cpus("verify-it-a").split(",")) == 8)
AG.SETTINGS["agent_cpus"] = 2; VC.pop("cpus"); AG._cpu_picks.clear()
os.cpu_count = lambda: 16
VC["max_running"] = 8
check("verify slots fit the host CPUs", AG.vc_slots() == 4)
VC["cpus"] = 16
check("a whole-host verify budget keeps a capacity limit", AG.vc_slots() == 2 and conc("verify-it-a", "/tmp/wt", "bqv") == "8")
VC["cpus"] = 0
check("a zero verify budget falls back to 4 CPUs", AG.vc_slots() == 4)
VC.pop("cpus"); VC["max_running"] = 1
AG.SETTINGS["agent_cpus"] = 12; AG._cpu_picks.clear()
check("baseline units keep agent_cpus as set", len(AG.agent_cpus("baseline-rq").split(",")) == 12)
AG.SETTINGS["agent_cpus"] = 2; AG._cpu_picks.clear()

# implement note
VC["repos"] = {"rq": {"install": "npm ci", "build": "npm run build", "check": "npm run check"}}
note = AG.vc_agent_note({"id": "it-a", "repo": "rq"}, WTA)
check("implement note forbids the full check while the verified cache is on", "do not run the full" in note and "scripts/affected.mjs" in note and "--wait" not in note)
VC["enabled"] = False
check("no implement note while the verified cache is off", AG.vc_agent_note({"id": "it-a", "repo": "rq"}, WTA) == "")
VC["enabled"] = True
cl = {"runner": "claude", "model": "opus", "effort": "high"}
def prompt_of(role, p, resuming=False): return bq.agent_cmd("it-a", role, cl, cl, WTA, p, "sid", resuming)[0][2]
check("a resumed implementer gets the current cache note", "do not run the full" in prompt_of("implement", "x", True))
check("a fix prompt built while the cache was off gets the note at invocation", prompt_of("fix", "fix body").count("Runner note (queue-51)") == 1)
check("the note is not doubled", prompt_of("implement", "body\n\n" + note).count("Runner note (queue-51)") == 1)
check("pre-review fix calls get the current cache note", "do not run the full" in prompt_of("pre-review-fix", "x", True) and "do not run the full" in prompt_of("pre-review-fix", "x"))
check("reviewers get no implement note", "Runner note (queue-51)" not in prompt_of("review", "rev"))
VC["enabled"] = False
check("a stale note is dropped when the cache is off at invocation", prompt_of("fix", "fix body\n\n" + note) == "fix body")
check("a resumed implementer hears the cache is off", "verified cache is off" in prompt_of("implement", "x", True))
VC["enabled"] = True; VC.pop("repos")

cli_src = open(os.path.join(ROOT, "bqlib", "cli.py"), encoding="utf-8").read()
check("verified CLI does not tell the agent to run the full check itself", "run the full check yourself" not in cli_src)

real_set_status = AG.vc_set_status
status = {}
def rec_status(repo, key, state, root=None, **info): status[key] = dict(info, state=state)
AG.vc_set_status = rec_status
AG.vc_prune = lambda *a, **k: None
AG.vc_ready = lambda *a, **k: False
AG.vc_find = lambda *a, **k: None
AG._IS_RUNNER[0] = True
started, live, overlap = [], {}, []
gate = threading.Event()
def fake_compute(id, inp, cancel=None, cold=False):
    if live.get(id): overlap.append(id)
    live[id] = True; started.append(inp["key"])
    end = time.time() + 10
    while not gate.is_set() and not cancel.is_set() and time.time() < end: time.sleep(0.01)
    if cancel.is_set(): time.sleep(0.2)   # a stopping unit takes a moment
    live[id] = False
    return "superseded" if cancel.is_set() else "setup-failed"
AG.vc_compute = fake_compute
def finish():
    gate.set()
    for t in list(AG._vc["threads"].values()): t.join(10)
    gate.clear()

# cancellation right after the slot is taken
class LateCancel(threading.Event):
    def is_set(self):
        if AG._vc["running"] > 0: self.set()
        return super().is_set()
reset(); started.clear()
lc = inp("3")
AG._vc_work("lc", lc, LateCancel(), None)
check("a cancel right after taking the slot releases it", AG._vc["running"] == 0 and lc["key"] not in started and status[lc["key"]]["state"] == "superseded")

# drain: nothing queued is promoted or started
reset(); started.clear()
a, b, c = inp("a"), inp("b"), inp("c")
check("first check starts", AG.vc_start("ia", a) == "started" and until(lambda: a["key"] in started))
check("speculative check queues", AG.vc_start("ib", b, speculative=True) == "started")
check("demand check queues", AG.vc_start("ic", c) == "started")
set_drain(True)
AG.vc_applies = lambda it, wt: True
AG.vc_inputs = lambda repo, wt, trunk, cfg=None: (b, "")
AG.vc_kick({"id": "ib", "repo": "BLOOM"}, WTA, "main", "implement")
check("vc_kick during drain keeps the check speculative", b["key"] in AG._vc["spec"])
t0 = time.time()
note = AG.vc_review_note({"id": "ib", "repo": "BLOOM"}, WTA, "main", b["head"])
check("vc_review_note returns at once during drain", note == "" and time.time() - t0 < 3)
check("vc_review_note during drain keeps the check speculative", b["key"] in AG._vc["spec"])
check("vc_wait during drain keeps the check speculative", AG.vc_wait("ib", b["head"], 30) is False and b["key"] in AG._vc["spec"])
check("no new check starts during drain", AG.vc_start("id", inp("d")) == "off")
check("drain leaves the running check alone", not AG._vc["by_item"]["ia"][2].is_set())
gate.set()
AG._vc["by_item"]["ia"][1].join(5)
gate.clear()
with AG._vc["cond"]: AG._vc["cond"].notify_all()
time.sleep(0.4)
check("no queued check takes a free slot during drain", started == [a["key"]] and AG._vc["running"] == 0)
set_drain(False)
check("after drain the demand check goes first", until(lambda: len(started) == 2) and started[1] == c["key"])
finish()
check("all slots released", AG._vc["running"] == 0 and AG._vc["line"] == [])

# switching the cache off ends queued checks and waits
reset(); started.clear()
e, f = inp("e"), inp("f")
AG.vc_start("ie", e); until(lambda: e["key"] in started)
AG.vc_start("if", f)
VC["enabled"] = False
check("vc_wait returns when the cache is switched off", AG.vc_wait("if", f["head"], 30) is False)
with AG._vc["cond"]: AG._vc["cond"].notify_all()
AG._vc["by_item"]["if"][1].join(5)
check("a queued check ends when the cache is switched off", status[f["key"]].get("why") == "off" and f["key"] not in started)
VC["enabled"] = True
finish()

# failed replacement keeps the predecessor
reset(); started.clear(); overlap.clear()
g, h = inp("4"), inp("5")
AG.vc_start("ig", g); until(lambda: g["key"] in started)
pred = AG._vc["by_item"]["ig"]
class Boom(threading.Thread):
    def start(self): raise RuntimeError("no thread")
real_thread = threading.Thread
AG.threading.Thread = Boom
try: r1 = AG.vc_start("ig", h); r2 = AG.vc_start("ig", h)
finally: AG.threading.Thread = real_thread
check("failed starts return off", r1 == "off" and r2 == "off")
check("failed replacement keeps the predecessor", AG._vc["by_item"]["ig"] is pred and not pred[2].is_set())
check("failed start refunds the attempt and ends its status", AG._vc["tries"].get(h["head"], 0) == 0 and status[h["key"]]["state"] == "not-published")
check("failed start leaves no line entry", h["key"] not in AG._vc["line"] and h["key"] not in AG._vc["threads"])
check("retry after a failed start works", AG.vc_start("ig", h) == "started" and until(lambda: h["key"] in started))
check("retry never overlaps the predecessor", overlap == [])
finish()

# an exception before thread startup cannot block the line
reset(); started.clear()
real_log = AG.log
def no_disk(*a, **k): raise OSError("no space")
AG.vc_set_status = no_disk; AG.log = no_disk
try: r = AG.vc_start("ix", inp("6"), speculative=True)
except Exception as ex: r = type(ex).__name__
finally: AG.vc_set_status = rec_status; AG.log = real_log
check("a status failure rolls back cleanly", r == "off" and AG._vc["line"] == [] and not AG._vc["spec"] and "ix" not in AG._vc["by_item"])
y = inp("7")
check("the next check still runs", AG.vc_start("iy", y, speculative=True) == "started" and until(lambda: y["key"] in started))
finish()

# drain arriving inside _vc_turn
reset(); started.clear()
real_turn = AG._vc_turn
def racy_turn(key):
    r = real_turn(key); open(drain, "w").write("{}"); return r
AG._vc_turn = racy_turn
z = inp("8")
AG.vc_start("iz", z)
until(lambda: os.path.exists(drain)); time.sleep(0.2)
AG._vc_turn = real_turn
check("drain arriving during admission starts nothing", started == [] and AG._vc["running"] == 0 and z["key"] in AG._vc["line"])
AG.vc_shutdown(True); set_drain(False); time.sleep(0.2)
check("the shutdown latch holds queued checks after the sentinel is gone", started == [] and AG.vc_start("iz2", inp("9")) == "off")
AG.vc_shutdown(False)
check("the check runs once the latch is off", until(lambda: z["key"] in started))
finish()

# reserved CPU budget survives a settings reload
reset(); started.clear()
VC["max_running"] = 8
ks = [inp(ch) for ch in "0123"]
for i, k_ in enumerate(ks): AG.vc_start("it-a" if i == 0 else f"cpu{i}", k_)
until(lambda: len(started) == 4)
VC["cpus"] = 8
check("admitted checks keep their reserved CPUs after a reload",
      conc("verify-it-a", "/tmp/wt", "bqv") == "4" and len(AG.vc_cpus("verify-it-a").split(",")) == 4 and sum(GH.VC_CPU_HELD.values()) == 16)
extra = inp("a", "e" * 40)
AG.vc_start("cpu9", extra); time.sleep(0.2)
check("no check is admitted past the reserved CPUs", extra["key"] not in started)
finish(); VC.pop("cpus"); VC["max_running"] = 1
check("reservations are released", GH.VC_CPU_HELD == {})

# rollback status write fails on disk
reset(); started.clear()
real_w = AG._tb_write
def full_disk(d, name, text):
    if "start-failed" in text: raise OSError(28, "No space left on device")
    return real_w(d, name, text)
AG.vc_set_status = real_set_status; AG._tb_write = full_disk; AG.threading.Thread = Boom
w_ = inp("b", "f" * 40)
try: r = AG.vc_start("iw", w_)
finally: AG.threading.Thread = real_thread; AG._tb_write = real_w; AG.vc_set_status = rec_status
check("a failed rollback write leaves no phantom queued record", r == "off" and AG.vc_status("BLOOM", w_["key"], VROOT) is None)

# the initial queued write fails on disk
reset(); started.clear()
def no_queue(d, name, text):
    if '"queued"' in text: raise OSError(28, "No space left on device")
    return real_w(d, name, text)
AG.vc_set_status = real_set_status; AG._tb_write = no_queue
q_ = inp("c", "9" * 40)
try: r = AG.vc_start("iq", q_)
finally: AG._tb_write = real_w; AG.vc_set_status = rec_status
check("a failed queued write is a failed start", r == "off" and AG._vc["tries"].get(q_["head"], 0) == 0 and q_["key"] not in started)

# a published result keeps its record when the published status cannot be written
pk = inp("d", "8" * 40)
real_ready = AG.vc_ready
real_set_status("BLOOM", pk["key"], "running", VROOT, item="ip", head=pk["head"], tree="t", base="b", node=22)
AG.vc_ready = lambda *a, **k: True
def no_write(*a, **k): raise OSError(28, "No space left on device")
AG._tb_write = no_write
try: real_set_status("BLOOM", pk["key"], "published", VROOT, item="ip")
finally: AG._tb_write = real_w; AG.vc_ready = real_ready
check("a published result keeps its status record after a failed write", (AG.vc_status("BLOOM", pk["key"], VROOT) or {}).get("head") == pk["head"])

# a cancelled replacement waiting on its predecessor does not hold the line
reset(); started.clear()
VC["max_running"] = 2
pa, pb, pc = inp("e", "7" * 40), inp("f", "6" * 40), inp("1", "5" * 40)
hold = threading.Event()
def slow_compute(id, inp, cancel=None, cold=False):
    if inp is pa:
        started.append(inp["key"]); hold.wait(10); return "superseded"
    return fake_compute(id, inp, cancel, cold)
AG.vc_compute = slow_compute
AG.vc_start("ip2", pa); until(lambda: pa["key"] in started)
AG.vc_start("ip2", pb); AG.vc_cancel("ip2")
AG.vc_start("ip3", pc)
check("a cancelled replacement does not stall the line", until(lambda: pc["key"] in started))
hold.set(); finish(); AG.vc_compute = fake_compute; VC["max_running"] = 1

# affinity and concurrency come from one list
u = AG.with_cpu_budget(["x", "-p", "Environment=BARK_TEST_CONCURRENCY=8", "--", "true"], "0,1")
check("concurrency follows the pinned CPUs", "Environment=BARK_TEST_CONCURRENCY=2" in u and "Environment=BARK_TEST_CONCURRENCY=8" not in u and "CPUAffinity=0 1" in u)
# overflowing or missing CPU settings fall back
VC["cpus"] = float("inf")
check("an overflowing verify budget falls back to 4 CPUs", GH.vc_cpu_want() == 4)
VC.pop("cpus")
AG.SETTINGS.pop("verified_cache")
check("a missing verified_cache setting falls back to 4 CPUs", GH.vc_cpu_want() == 4)
AG.SETTINGS["verified_cache"] = VC

# an admission exception ends the status and refunds the attempt
reset(); started.clear()
real_want = AG.vc_cpu_want
def bad_want(): raise AttributeError("gone")
AG.vc_cpu_want = bad_want
ad = inp("c", "4" * 40)
try:
    AG.vc_start("iad", ad); AG._vc["threads"][ad["key"]].join(5)
finally: AG.vc_cpu_want = real_want
check("an admission failure leaves a terminal status", status[ad["key"]]["state"] == "not-published" and status[ad["key"]]["why"] == "admission-failed")
check("an admission failure refunds the attempt and frees the line", AG._vc["tries"].get(ad["head"], 0) == 0 and AG._vc["line"] == [] and AG._vc["running"] == 0)

# drain skips cache discovery
set_drain(True)
real_inputs = AG.vc_inputs
def no_inputs(*a, **k): raise RuntimeError("cache discovery during drain")
AG.vc_inputs = no_inputs
try: dn = AG.vc_review_note({"id": "ib", "repo": "BLOOM"}, WTA, "main", b["head"])
except Exception as ex: dn = type(ex).__name__
finally: AG.vc_inputs = real_inputs; set_drain(False)
check("drain does no cache discovery", dn == "")
src_ = open(os.path.join(ROOT, "bqlib", "agents.py"), encoding="utf-8").read()
check("the review loop requeues on drain after the cache note", 'if vc_draining(): raise DrainRestart("draining for restart")' in src_)

# a failed prompt refresh keeps the full-check prohibition
VC["repos"] = {"rq": {"install": "npm ci", "build": "npm run build", "check": "npm run check"}}
real_parse = AG.parse_tsv
def bad_parse(*a, **k): raise PermissionError("unreadable")
AG.parse_tsv = bad_parse
try:
    lp = AG.vc_live_prompt("it-a", "fix", WTA, "fix body"); lr = AG.vc_live_prompt("it-a", "implement", WTA, "resume", True)
    AG.VC_ITEMS["it-a"] = {"id": "it-a", "repo": "rq", "kind": "code"}
    li = AG.vc_live_prompt("it-a", "fix", WTA, "fix body")
finally: AG.parse_tsv = real_parse; AG.VC_ITEMS.pop("it-a", None); VC.pop("repos")
check("an unreadable queue keeps the full-check prohibition", "do not run the full" in lp and "do not run the full" in lr)
check("the worker's own row needs no queue read", "scripts/affected.mjs" in li)

# a stop before the service is registered still waits for the service
class Launcher:
    pid = 4242; returncode = None
    def __init__(self, *a, **k): self.done = False
    def poll(self): return 0 if self.done else None
    def wait(self, s=None):
        if not self.done: raise subprocess.TimeoutExpired("x", s)
        return 0
    def communicate(self, timeout=None):
        while not self.done: time.sleep(0.01)
        self.returncode = 143; return "", ""
svc = {"up": False, "stops": 0}
def late_stop(u):
    svc["stops"] += 1
    if svc["stops"] > 1: svc["up"] = False
def late_kill(pid):
    svc["l"].done = True
    if svc["stops"] <= 1: svc["up"] = True   # registered after the first stop
def mk(*a, **k): svc["l"] = Launcher(); return svc["l"]
sv = (AG.sandbox_cmd, AG.vc_cpus, AG.subprocess.Popen, AG.stop_unit, AG.kill_group, AG.vc_unit_gone, AG.time.sleep)
AG.sandbox_cmd = lambda *a, **k: ["x", "--"]; AG.vc_cpus = lambda u: None; AG.subprocess.Popen = mk
AG.stop_unit = late_stop; AG.kill_group = late_kill; AG.vc_unit_gone = lambda u: not svc["up"]
AG.threading.Thread = Boom
try:
    try: AG.vc_run_step("it-a", WTA, "true", 5); rr = "returned"
    except RuntimeError: rr = "raised"
finally:
    AG.threading.Thread = real_thread
    AG.sandbox_cmd, AG.vc_cpus, AG.subprocess.Popen, AG.stop_unit, AG.kill_group, AG.vc_unit_gone, _s = sv
check("a failed reader start returns only after the service is gone", rr == "raised" and not svc["up"] and svc["stops"] >= 2)

os.cpu_count = real_count
print("FAILED" if fails else "all probes passed")
sys.exit(1 if fails else 0)
