"""queue-43-ci-cancelled-twin (T3 t285, 13 Dec 2026): the full-CI 8/8 read ignores a cancelled twin run that ran no step.
Run: python3 -I tests/test_ci_cancelled_twin.py

BLOOM #162-#169: each head had two CI runs created in the same second, a full run with 8/8 jobs that really ran and a twin
cancelled before any step. ci_full_run_state sorts by createdAt (a stable sort, so the tie keeps gh's list order) and read the
cancelled twin when it came first. A scratch BQ_HOME; gh is a fake that serves `gh run list` and `gh run view`. Probes:
 (1) the empty cancelled twin created in the same second as the full run: "pass" in both list orders, also with an empty
     step list or with steps that only got skipped, and with a label-only run on the head;
 (2) a newer run that really failed still gives its failed job names, also with an empty cancelled twin of its own;
 (3) a cancelled run that ran steps, tied with a pass (same createdAt), still counts as cancelled; a newer cancelled run
     with no failed job (steps cut, or none ran) over an earlier 8/8 pass is skipped since queue-44b: "pass";
 (4) a tie of empty cancelled runs only is read as before (8 cancelled names); the twin tied with a light run gives
     "pending", never "pass" (idle legs are not a full run);
 (t296) queue-45: the same twin rule on a two-tier run (CI result job, 7 required jobs, tests/test_ci_two_tier.py (l)).
Against the trunk before queue-43 every probe with the twin listed first fails (it reads the twin: 8 cancelled names)."""
import os, sys, json, shutil, tempfile, datetime, importlib.util
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqcitwin-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
json.dump({"secret_scan": False, "host_guard": {"enabled": False}}, open(os.path.join(home, "settings.json"), "w"))
json.dump({"BLOOM": {"path": "/nonexistent", "slug": "o/BLOOM", "trunk": "main", "check": "true"}}, open(os.path.join(home, "repos.json"), "w"))
open(os.path.join(home, "prompts", "p.md"), "w").write("Do the thing.\n")
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0")
for k in ("BQ_DRY_LEAK", "BQ_POLL", "BQ_FIXTURE_PRS"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings()
fails = []
def check(name, cond):
    if not cond: fails.append(name)

H = "fa7980be" + "0" * 32
URL = "https://github.com/o/BLOOM/pull/162"
class R:
    def __init__(s, rc=0, out="", err=""): s.returncode, s.stdout, s.stderr = rc, out, err
class FakeGH:
    def __init__(s, pairs): s.runs = [r for r, _ in pairs]; s.jobs = {str(r["databaseId"]): j for r, j in pairs}; s.viewed = []
    def __call__(s, cmd, cwd=None, env=None, timeout=300, input=None, ci_dispatch=False):
        cmd = [str(c) for c in cmd]
        if cmd[1:3] == ["run", "list"]: return R(0, json.dumps(s.runs))
        if cmd[1:3] == ["run", "view"]: s.viewed.append(cmd[3]); return R(0, json.dumps({"status": "completed", "jobs": s.jobs.get(cmd[3], [])}))
        return R(1, "", "unexpected gh call")
T0 = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
def at(sec): return (T0 + datetime.timedelta(seconds=sec)).strftime("%Y-%m-%dT%H:%M:%SZ")
RAN = [{"name": "Set up job", "conclusion": "success"}, {"name": "Run", "conclusion": "success"}, {"name": "Complete job", "conclusion": "success"}]
IDLE = [{"name": "Set up job", "conclusion": "success"}, {"name": "Run", "conclusion": "skipped"}, {"name": "Complete job", "conclusion": "success"}]
CUT = [{"name": "Set up job", "conclusion": "success"}, {"name": "Run", "conclusion": "cancelled"}]
def job(n, concl="success", steps=RAN): return {"name": n, "status": "completed", "conclusion": concl, "steps": steps}
def run(rid, sec, concl="success", status="completed"):
    return {"databaseId": rid, "createdAt": at(sec), "status": status, "conclusion": concl, "workflowName": "CI", "headSha": H, "event": "pull_request"}
FULL = [job(n) for n in bq.CI_FULL_JOBS]
EMPTY = [job(n, "cancelled", []) for n in bq.CI_FULL_JOBS]                                       # 0 steps in every job (#162)
NOSTEP = [job(n, "cancelled", [{"name": "Run", "conclusion": "skipped"}, {"name": "Set up job"}]) for n in bq.CI_FULL_JOBS]
CUTJOBS = [job(n, "cancelled", CUT) for n in bq.CI_FULL_JOBS]                                    # cancelled while running
LIGHT = [job(n, steps=RAN if n in bq.CI_LIGHT_JOBS else IDLE) for n in bq.CI_FULL_JOBS]
LABEL_ONLY = (run(9, 30, concl="skipped"), [{"name": n, "status": "completed", "conclusion": "skipped", "steps": []} for n in ("build", "unit", "system", "gates")])
def state(*pairs, since="any"):
    bq.sset("t43", "ci-full-at", since); gh = FakeGH(pairs); real = bq.sh; bq.sh = gh
    try: return bq.ci_full_run_state("t43", URL, H), gh
    finally: bq.sh = real

# ---- (1) the empty cancelled twin of the full run, same createdAt ----
ok = (run(49061590681, 0), FULL); twin = (run(49061590541, 0, "cancelled"), EMPTY)
st, gh = state(twin, ok)
check("(1) twin listed first: pass (before queue-43: 8 cancelled names)", st == "pass")
check("(1) twin listed first: the full run is the one read", gh.viewed[-1] == "49061590681")
st, _ = state(ok, twin)
check("(1) full run listed first: pass", st == "pass")
st, _ = state((run(2, 0, "cancelled"), NOSTEP), ok)
check("(1) twin whose steps only got skipped or have no conclusion: pass", st == "pass")
st, _ = state(LABEL_ONLY, twin, ok)
check("(1) a skipped label-only run on the head is still ignored: pass", st == "pass")
st, _ = state(twin, ok, since=at(-60))
check("(1) with a request time before both runs: pass", st == "pass")

# ---- (2) a newer run that really failed still counts ----
bad = [job(n, "failure" if n == "unit (22)" else "success") for n in bq.CI_FULL_JOBS]
st, _ = state((run(3, 20, "failure"), bad), ok)
check("(2) newer run with a real failure: its failed job name", st == ["unit (22)"])
st, _ = state((run(4, 20, "cancelled"), EMPTY), (run(3, 20, "failure"), bad), ok, twin)
check("(2) newer real failure with an empty cancelled twin of its own: still the failed job name", st == ["unit (22)"])

# ---- (3) a real cancel in the newest real run still counts ----
st, _ = state((run(5, 20, "cancelled"), CUTJOBS), ok)
check("(3) newest run cancelled after its steps started, earlier 8/8 pass: pass (queue-44b)", st == "pass")
st, _ = state((run(5, 0, "cancelled"), CUTJOBS), ok)
check("(3) a cancelled run that ran steps, tied with the pass: still cancelled", isinstance(st, list) and len(st) == 8)
st, _ = state((run(6, 20, "cancelled"), EMPTY), ok)
check("(3) an empty cancelled run newer than the full run (no tie), earlier 8/8 pass: pass (queue-44b)", st == "pass")

# ---- (4) no false pass ----
st, _ = state((run(7, 0, "cancelled"), EMPTY), (run(8, 0, "cancelled"), EMPTY))
check("(4) a tie of empty cancelled runs only: read as before (8 cancelled names)", isinstance(st, list) and len(st) == 8)
st, _ = state(twin, (run(10, 0), LIGHT))
check("(4) the twin tied with a light run: pending, never pass", st == "pending")
st, _ = state(twin, (run(11, 0, "", "in_progress"), [dict(job(n), status="in_progress", conclusion="") for n in bq.CI_FULL_JOBS]))
check("(4) the twin tied with a full run still going: pending", st == "pending")
check("ci_run_ran_nothing: no jobs is not called empty", not bq.ci_run_ran_nothing([]))

# ---- queue-45 (t296): the same rule on a two-tier run (a `CI result` job; 7 required, unit may skip its steps) ----
TT = [job("changes")] + [job(n, steps=IDLE if n.startswith("unit") else RAN) for n in bq.CI_FULL_JOBS] + [job("CI result")]
TT_EMPTY = [job(j["name"], "cancelled", []) for j in TT]
st, _ = state((run(12, 0, "cancelled"), TT_EMPTY), (run(13, 0), TT))
check("(t296) empty cancelled twin of a two-tier full run, twin listed first: pass", st == "pass")
st, _ = state((run(14, 0, "cancelled"), TT_EMPTY), (run(15, 0, "cancelled"), TT_EMPTY))
check("(t296) a tie of empty cancelled two-tier runs only: read as before (cancelled names)", isinstance(st, list) and "CI result" in st)

shutil.rmtree(home, ignore_errors=True)
if fails:
    print("FAIL:", *fails, sep="\n  "); sys.exit(1)
print("test_ci_cancelled_twin: all probes pass")
