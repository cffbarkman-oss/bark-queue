"""TCW (25 Dec 2026, agent-wait audit): the runner-side changes that cut how long agents sit waiting on the full check.
Run: python3 -I tests/test_tcw_waits.py

Probes, all offline with a scratch BQ_HOME and stubbed check runs:
 (1) verified_cache defaults: fifo order, review wait from the check's start and the green point-4 note on; hand-off, cpus,
     cpu_weight, nice and env off (today's units, keys and prompts);
 (2) env: only BARK_GATE_JOBS / BARK_TEST_CONCURRENCY with small whole numbers; it joins the key through the version and is
     exported next to the pinned base; no env keeps version "1" and the old export line byte for byte;
 (3) CPUs: unset = agent_cpus as before; n = disjoint n-CPU windows by check slot; 0 = no pin; cpu_weight / nice as unit props;
 (4) fifo: with one slot, checks run in the order they were queued; a cancelled check leaves the line; order "any" still works;
 (5) the review's wait clock starts when the check gets its slot: a check that queues longer than the timeout is still waited for
     (from_start), while the old clock gives up;
 (6) point 4: a green published check tells the reviewer not to clone or run the trunk; a red one names the base and the gates;
     green_answers_point4 = false gives the old note;
 (7) hand-off: the agent note says not to wait or poll; vc_handoff_fix runs one fix session for a red check (prompt names the
     folder, base and gates), pushes, is never repeated after a restart, and does nothing for a green check or when off."""
import os, sys, tempfile, importlib.util, json, shutil, threading, time, types
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqtcw-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
VROOT = os.path.join(home, "verified")
json.dump({"claude_slots": 5, "verified_cache": {"root": VROOT, "settle_s": 1, "poll_s": 1,
                                                 "repos": {"vr": {"install": "npm ci", "build": "npm run build", "check": "npm run check",
                                                                  "summary": "dist/gate-summary.json"}}}},
          open(os.path.join(home, "settings.json"), "w"))
json.dump({"vr": {"path": "/nonexistent", "slug": "o/vr", "trunk": "main", "check": "npm run check"}}, open(os.path.join(home, "repos.json"), "w"))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0")
for k in ("BQ_DRY_LEAK", "BQ_POLL", "BQ_FIXTURE_PRS"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings()
AG = sys.modules["bqlib.agents"]
fails = []
def check(name, cond):
    if not cond: fails.append(name)
LOG = []
bq.log = AG.log = lambda m: LOG.append(m)
bq.DRY = AG.DRY = False; bq._IS_RUNNER[0] = True
VC = bq.SETTINGS["verified_cache"]
def setv(**kw):
    for k, v in kw.items():
        if v is None: VC.pop(k, None)
        else: VC[k] = v

# (1) defaults
c = AG.vc_cfg()
check("defaults: fifo, review wait from start, green note off (owner call)", c["order"] == "fifo" and c["review_wait_from_start"] and not c["green_answers_point4"])
check("defaults: hand-off, cpus, weight, nice, env off; version unchanged",
      c["handoff"] is False and c["handoff_fixes"] == 1 and c["cpus"] is None and c["cpu_weight"] is None and c["nice"] is None
      and c["env"] == {} and c["version"] == "1")
setv(order="any", review_wait_from_start=False, green_answers_point4=False, handoff=True, handoff_fixes=0)
c = AG.vc_cfg()
check("switches: any / off / on / 0 fixes", c["order"] == "any" and not c["review_wait_from_start"] and not c["green_answers_point4"]
      and c["handoff"] and c["handoff_fixes"] == 0)
setv(order=None, review_wait_from_start=None, green_answers_point4=None, handoff="yes", handoff_fixes=9)
check("hand-off needs exactly true; an out-of-range fix count is the default 1", AG.vc_cfg()["handoff"] is False and AG.vc_cfg()["handoff_fixes"] == 1)
setv(handoff=None, handoff_fixes=None)

# (2) env joins the key and the export line
B = "b" * 40
check("no env: the export line is tb_pinned's", AG.vc_pinned("npm run check", B) == AG.tb_pinned("npm run check", B))
setv(env={"BARK_GATE_JOBS": 2, "BARK_TEST_CONCURRENCY": "4", "PATH": "/evil", "NODE_OPTIONS": "--x", "BARK_X": 1})
c = AG.vc_cfg()
check("env: only the two known names", c["env"] == {"BARK_GATE_JOBS": "2", "BARK_TEST_CONCURRENCY": "4"})
check("env: in the version, so in the key", c["version"] == "1+env:BARK_GATE_JOBS=2,BARK_TEST_CONCURRENCY=4"
      and AG.vc_key("vr", "a" * 40, "c" * 40, B, 22, "x", c["version"]) != AG.vc_key("vr", "a" * 40, "c" * 40, B, 22, "x", "1"))
check("env: exported with the pinned base",
      AG.vc_pinned("npm run check", B) == f"export BARK_BASE_REF={B} BARK_COMMIT_SCOPE_BASE={B} BARK_GATE_JOBS=2 BARK_TEST_CONCURRENCY=4; npm run check")
for bad in ("0", "100", "2;rm", " 2", "-1", True):
    setv(env={"BARK_GATE_JOBS": bad}); check(f"env: refuses {bad!r}", AG.vc_cfg()["env"] == {} and AG.vc_cfg()["version"] == "1")
setv(env=None)

# (3) CPUs and unit properties
_ac = AG.agent_cpus; AG.agent_cpus = lambda uid: f"cpu-of-{uid}"
check("cpus unset: agent_cpus of the unit, as before", AG.vc_cpus("x") == "cpu-of-verify-x")
AG.agent_cpus = _ac
n = os.cpu_count() or 1
setv(cpus=0); check("cpus 0: no pin", AG.vc_cpus("x") is None)
setv(cpus=n); check("cpus = every CPU: no pin", AG.vc_cpus("x") is None)
if n >= 4:
    setv(cpus=2); AG._vc["slot_of"].update({"s0": 0, "s1": 1})
    w0, w1 = set(AG.vc_cpus("s0").split(",")), set(AG.vc_cpus("s1").split(","))
    check("cpus 2: two slots get disjoint windows", len(w0) == 2 and len(w1) == 2 and not w0 & w1)
    AG._vc["slot_of"].clear()
setv(cpus=None)
check("no weight or nice: no extra unit property", AG.vc_unit_props() == [])
setv(cpu_weight=200, nice=0); check("weight and nice as unit properties", AG.vc_unit_props() == ["CPUWeight=200", "Nice=0"])
setv(cpu_weight=0, nice=-5); check("out-of-range weight and nice are ignored", AG.vc_unit_props() == [])
setv(cpu_weight=None, nice=None)
seen = {}
_saved = (AG.sandbox_cmd, AG.agent_cpus, AG.subprocess.Popen)
class FakePopen:
    def __init__(self, cmd, **kw): seen["cmd"] = cmd; self.returncode = 0
    def communicate(self, timeout=None): return "out\n", ""
AG.sandbox_cmd = lambda uid, wt, cmd, prefix, **kw: ["systemd-run", "-p", "CPUWeight=25", "--"] + cmd
AG.agent_cpus = lambda uid: "3,4"; AG.subprocess.Popen = FakePopen
try:
    AG.vc_run_step("ra", "/x/wt", "true", 10)
    check("vc_run_step unchanged by default: affinity only, before --", seen["cmd"][:6] == ["systemd-run", "-p", "CPUWeight=25", "-p", "CPUAffinity=3 4", "--"])
    setv(cpu_weight=300, nice=2); AG.vc_run_step("ra", "/x/wt", "true", 10)
    check("vc_run_step: weight and nice after every other property", seen["cmd"][:10] == ["systemd-run", "-p", "CPUWeight=25", "-p", "CPUAffinity=3 4",
                                                                                      "-p", "CPUWeight=300", "-p", "Nice=2", "--"])
finally:
    AG.sandbox_cmd, AG.agent_cpus, AG.subprocess.Popen = _saved; setv(cpu_weight=None, nice=None)

# (4) fifo admission
ORDER = []; GO = {}
def fake_compute(id, inp, cancel=None, cold=False):
    ORDER.append(id); ev = GO.setdefault(id, threading.Event())
    while not ev.is_set() and not (cancel and cancel.is_set()): time.sleep(0.01)
    return "superseded" if cancel and cancel.is_set() else "error"
_comp = AG.vc_compute; AG.vc_compute = fake_compute
def inp_of(i, head): return {"repo": "vr", "key": f"{i:064x}", "head": head, "tree": "c" * 40, "base": B, "node": 22}
def wait_for(cond, s=10):
    t = time.time() + s
    while time.time() < t and not cond(): time.sleep(0.01)
    return cond()
try:
    setv(max_running=1)
    ins = {f"f{i}": inp_of(i + 1, f"{i + 1:040x}") for i in range(4)}
    check("fifo: the first check starts", AG.vc_start("f0", ins["f0"]) == "started" and wait_for(lambda: ORDER == ["f0"]))
    for i in (1, 2, 3):
        AG.vc_start(f"f{i}", ins[f"f{i}"]); wait_for(lambda: len(AG._vc["line"]) == i)
    check("fifo: three wait in line", len(AG._vc["line"]) == 3)
    check("fifo: the queued time is recorded", all(ins[k]["key"] in AG._vc["queued_at"] for k in ("f1", "f2", "f3")))
    AG.vc_cancel("f2")
    check("fifo: a cancelled check leaves the line", wait_for(lambda: len(AG._vc["line"]) == 2, 5))
    for k in ("f0", "f1", "f3"): GO.setdefault(k, threading.Event()).set()
    for k in ins: AG._vc["threads"][ins[k]["key"]].join(10)
    check("fifo: run in queue order, the cancelled one never ran", ORDER == ["f0", "f1", "f3"])
    check("fifo: slots and timers are released", AG._vc["running"] == 0 and not AG._vc["slots"] and not AG._vc["run_at"] and not AG._vc["queued_at"])
    check("fifo: the cancelled check is recorded as superseded", (AG.vc_status("vr", ins["f2"]["key"]) or {}).get("state") == "superseded")
    # order any: still one at a time, everything runs
    setv(order="any"); ORDER.clear(); GO.clear()
    ins2 = {f"a{i}": inp_of(10 + i, f"{10 + i:040x}") for i in range(3)}
    for k in ins2: AG.vc_start(k, ins2[k])
    for _ in range(3):
        wait_for(lambda: len(ORDER) > len([g for g in GO.values() if g.is_set()]))
        GO[ORDER[-1]].set()
    for k in ins2: AG._vc["threads"][ins2[k]["key"]].join(10)
    check("order any: every check runs once", sorted(ORDER) == ["a0", "a1", "a2"] and AG._vc["running"] == 0)
    setv(order=None)

    # (5) the review's wait clock starts with the run
    ORDER.clear(); GO.clear()
    q1, q2 = inp_of(30, "3" * 40), inp_of(31, "4" * 40)
    AG.vc_start("w1", q1); wait_for(lambda: ORDER == ["w1"]); AG.vc_start("w2", q2); wait_for(lambda: len(AG._vc["line"]) == 1)
    t0 = time.time()
    check("old clock: gives up while the check still queues", AG.vc_wait("w2", q2["head"], 0.3) is False and time.time() - t0 < 2)
    threading.Timer(1.0, GO["w1"].set).start()
    threading.Timer(1.5, lambda: GO.setdefault("w2", threading.Event()).set()).start()
    t0 = time.time()
    done = AG.vc_wait("w2", q2["head"], 1.2, from_start=True)
    check("from start: waits out the queue and the run", done is True and ORDER == ["w1", "w2"] and time.time() - t0 >= 1.4)
    GO.clear(); ORDER.clear()
    AG.vc_start("w3", inp_of(32, "5" * 40)); wait_for(lambda: ORDER == ["w3"]); t0 = time.time()
    check("from start: a running check still times out after the timeout", AG.vc_wait("w3", "5" * 40, 0.4, from_start=True) is False
          and 0.3 < time.time() - t0 < 3)
    GO["w3"].set(); AG._vc["threads"][inp_of(32, "5" * 40)["key"]].join(10)
    check("vc_wait: no check of that head is done at once", AG.vc_wait("w3", "6" * 40, 5, from_start=True) is True)
finally:
    AG.vc_compute = _comp; setv(max_running=None)

# (6) point 4 note
D = os.path.join(home, "pub"); os.makedirs(D)
setv(green_answers_point4=True)
open(os.path.join(D, "exit-code"), "w").write("0\n")
inp = {"repo": "vr", "trunk": "main", "head": "a" * 40, "tree": "c" * 40, "base": B, "node": 22, "command": "x", "key": "k" * 64}
g4 = AG.vc_note(inp, D)
check("green: point 4 answered, no trunk clone or trunk checks", "point 4 is answered by that folder" in g4 and "do not clone the trunk" in g4
      and "check-all.mjs --from audit-status" in g4 and "Runner note (queue-51)" in g4)
open(os.path.join(D, "exit-code"), "w").write("1\n")
r4 = AG.vc_note(inp, D)
check("red: only the failing gates, at the check's own base", "is red (exit code 1)" in r4 and f"at base `{B}`" in r4 and "point 4 is answered" not in r4)
setv(green_answers_point4=None)
check("off: the note from before", "Point 4 (TCW)" not in AG.vc_note(inp, D) and AG.vc_note(inp, D).endswith("Targeted tests are still yours to run."))
setv(green_answers_point4=True)
os.remove(os.path.join(D, "exit-code"))
check("unreadable exit code: the note from before", "Point 4 (TCW)" not in AG.vc_note(inp, D))
setv(green_answers_point4=None)

# (7) hand-off
it = {"id": "ho-a", "repo": "vr", "base": "@trunk", "areas": "x/", "kind": "code", "prompt_file": "p.md", "model": "opus", "depends": "-",
      "commit_subject": "queue(ho-a): <summary>", "title": "t", "adopt": "-"}
_app = AG.vc_applies; AG.vc_applies = lambda it_, wt_: True
try:
    old_note = AG.vc_agent_note(it, "/wt")
    check("agent note off: the old wait protocol", "--wait 540" in old_note and "hand-off" not in old_note)
    setv(handoff=True)
    hn = AG.vc_agent_note(it, "/wt")
    check("agent note on: do not wait or poll, the runner fixes a red check", "hand-off" in hn and "--wait 540" not in hn
          and "do not wait or poll" in hn and "fix session" in hn and "full check: left to the runner" in hn)
    # vc_handoff_fix with stubs: a red published check
    PUB = os.path.join(home, "red"); os.makedirs(PUB)
    open(os.path.join(PUB, "exit-code"), "w").write("1\n")
    json.dump({"gates": [{"name": "unit tests", "status": "fail"}, {"name": "secret scan", "status": "pass"}, {"name": "cli", "status": "skipped"}]},
              open(os.path.join(PUB, "gate-summary.json"), "w"))
    S = {"head": "1" * 40, "ahead": 1, "runs": [], "pushes": 0, "dirty": False, "commit_on_run": True}
    def fake_git(wt, *a, **k): return types.SimpleNamespace(returncode=0, stdout=S["head"] + "\n", stderr="")
    def fake_run_agent(id, role, runner, wt, prompt, tag, note, report=None):
        S["runs"].append((role, tag, prompt))
        if S["commit_on_run"]: S["ahead"] += 1; S["head"] = f"{len(S['runs']) + 1}" * 40
        return True, "DONE"
    def fake_push(it_, wt_, br): S["pushes"] += 1; bq.sset(it_["id"], "pushed-sha", S["head"]); return True
    stubs = dict(git=fake_git, run_agent=fake_run_agent, push=fake_push, commits_ahead=lambda wt, b: S["ahead"], is_dirty=lambda wt: S["dirty"],
                 vc_inputs=lambda repo, wt, trunk, cfg=None: ({"repo": "vr", "trunk": "main", "head": S["head"], "tree": "c" * 40, "base": B,
                                                               "node": 22, "command": "x", "version": "1", "key": "e" * 64}, ""),
                 vc_start=lambda id, inp_, wt=None: "done", vc_find=lambda inp_, wt, c=None: {"state": "done", "key": "e" * 64, "base": B, "status": {}},
                 vc_dir=lambda repo, key, root=None: PUB, vc_kick=lambda *a, **k: None, setstatus=lambda *a, **k: None)
    class vw:
        def __init__(self, *a): pass
        def __enter__(self): return self
        def __exit__(self, *e): return False
    stubs["vc_watch"] = vw
    saved = {k: getattr(AG, k) for k in stubs}
    for k, v in stubs.items(): setattr(AG, k, v)
    try:
        r = AG.vc_handoff_fix(it, "/wt", "main", "queue/ho-a", {"key": "opus"}, "FIXT", "ITEMP", "NOTE", 0)
        check("red: one check-fix session, then push, then the review", r is None and len(S["runs"]) == 1 and S["runs"][0][:2] == ("fix", "checkfix0")
              and S["pushes"] == 1)
        p = S["runs"][0][2]
        check("red: the prompt names the folder, the base and the failing gates", p.startswith("FIXT") and f"{PUB}/check.txt" in p and B in p
              and "unit tests, cli" in p and "secret scan" not in p.split("Failing gates:")[1].split(".")[0] and p.endswith("ITEMP"))
        check("red: the session is marked so a restart never repeats it", bq.sget("ho-a", "handoff-checkfix0") == "1" * 40)
        r = AG.vc_handoff_fix(it, "/wt", "main", "queue/ho-a", {"key": "opus"}, "FIXT", "ITEMP", "NOTE", 0)
        check("restart: no second session, nothing to push", r is None and len(S["runs"]) == 1 and S["pushes"] == 1)
        S["head"] = "9" * 40
        r = AG.vc_handoff_fix(it, "/wt", "main", "queue/ho-a", {"key": "opus"}, "FIXT", "ITEMP", "NOTE", 0)
        check("restart: a marked session's unpushed commit is pushed", r is None and len(S["runs"]) == 1 and S["pushes"] == 2)
        # a fix session that commits nothing: the review reads the red check
        S["commit_on_run"] = False
        r = AG.vc_handoff_fix(it, "/wt", "main", "queue/ho-a", {"key": "opus"}, "FIXT", "ITEMP", "NOTE", 1)
        check("no commit: back to the review, no push", r is None and len(S["runs"]) == 2 and S["runs"][1][1] == "checkfix1" and S["pushes"] == 2)
        # green: nothing runs
        open(os.path.join(PUB, "exit-code"), "w").write("0\n")
        r = AG.vc_handoff_fix(it, "/wt", "main", "queue/ho-a", {"key": "opus"}, "FIXT", "ITEMP", "NOTE", 2)
        check("green: no session", r is None and len(S["runs"]) == 2)
        # failed push ends the item
        open(os.path.join(PUB, "exit-code"), "w").write("1\n"); S["commit_on_run"] = True
        AG.push = lambda *a: False
        r = AG.vc_handoff_fix(it, "/wt", "main", "queue/ho-a", {"key": "opus"}, "FIXT", "ITEMP", "NOTE", 3)
        check("push failure: the item ends failed", r == ("failed", "push failed after checkfix3"))
        AG.push = fake_push
        setv(handoff_fixes=0)
        r = AG.vc_handoff_fix(it, "/wt", "main", "queue/ho-a", {"key": "opus"}, "FIXT", "ITEMP", "NOTE", 4)
        check("handoff_fixes 0: no session", r is None and not [x for x in S["runs"] if x[1] == "checkfix4"])
    finally:
        for k, v in saved.items(): setattr(AG, k, v)
    setv(handoff=None, handoff_fixes=None)
    # the run loop only calls it when hand-off is on
    src = open(os.path.join(ROOT, "bqlib", "agents.py"), encoding="utf-8").read()
    check("_run_item calls vc_handoff_fix only behind verified_cache.handoff",
          'if vc_cfg()["handoff"]:   # TCW' in src and src.count("end = vc_handoff_fix(it, wt, base, branch, runner, fix_t, item_prompt, resume_note, rnd)") == 1)
finally:
    AG.vc_applies = _app

print("FAIL: " + ", ".join(fails) if fails else "all probes passed"); sys.exit(1 if fails else 0)
