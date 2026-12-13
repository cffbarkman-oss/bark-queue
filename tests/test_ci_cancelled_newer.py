"""queue-44b-ci-read-cancelled-newer (T3 t285, 13 Dec 2026): the full-CI 8/8 read does not fail a PR because of a newer run
that was cancelled without a failed job, when the head already has an earlier run that passed 8/8.
Run: python3 -I tests/test_ci_cancelled_newer.py

BLOOM: seven workflow_dispatch full runs started by hand on heads that already had a passing 8/8 run could not be cancelled,
because ci_full_run_state read the newest run and a cancelled newest run counted as failed. A scratch BQ_HOME; gh is a fake
that serves `gh run list` and `gh run view`. Probes:
 (a) newest run cancelled with no failed job (steps cut, none ran, or a mix with success and skipped), a strictly earlier
     run on the same head 8/8 pass: "pass", in both list orders;
 (b) the same with a failed or timed-out job in the cancelled run: the failed names, as before; a clean cancelled run
     over a cancelled run with a failed or timed-out job over the pass: never "pass" (read as before, review round 1);
 (c) newest cancelled and no earlier pass (the earlier run failed, is a light run, is cancelled, or there is none): as before;
 (d) newest run queued or in progress over an earlier pass: "pending"; a real failure or a run still going between the
     cancelled run and the pass is the one read;
 (e) an earlier pass on another head sha is never used;
 (f) ci-full-at set and the earlier pass created before it: not used; created after it: used;
 (g) both list orders throughout;
 (h) the queue-43 same-second cases give the same answers, also the cancelled-with-steps run tied with the pass (stays
     cancelled when listed first);
 (t296) queue-45: the same rule on two-tier runs, each run read on its own layout (tests/test_ci_two_tier.py (l)).
Against the trunk before queue-44b every (a) probe fails (8 cancelled names)."""
import os, sys, json, shutil, tempfile, datetime, importlib.util
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqcinewer-")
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

H = "c44b0000" + "0" * 32
OTHER = "0be7" + "1" * 36
URL = "https://github.com/o/BLOOM/pull/165"
class R:
    def __init__(s, rc=0, out="", err=""): s.returncode, s.stdout, s.stderr = rc, out, err
class FakeGH:
    def __init__(s, pairs, broken=()):
        s.runs = [r for r, _ in pairs]; s.jobs = {str(r["databaseId"]): j for r, j in pairs}; s.viewed = []; s.broken = set(map(str, broken))
    def __call__(s, cmd, cwd=None, env=None, timeout=300, input=None, ci_dispatch=False):
        cmd = [str(c) for c in cmd]
        if cmd[1:3] == ["run", "list"]: return R(0, json.dumps(s.runs))
        if cmd[1:3] == ["run", "view"]:
            s.viewed.append(cmd[3])
            if cmd[3] in s.broken: return R(1, "", "HTTP 502")
            return R(0, json.dumps({"status": "completed", "jobs": s.jobs.get(cmd[3], [])}))
        return R(1, "", "unexpected gh call")
T0 = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
def at(sec): return (T0 + datetime.timedelta(seconds=sec)).strftime("%Y-%m-%dT%H:%M:%SZ")
RAN = [{"name": "Set up job", "conclusion": "success"}, {"name": "Run", "conclusion": "success"}, {"name": "Complete job", "conclusion": "success"}]
IDLE = [{"name": "Set up job", "conclusion": "success"}, {"name": "Run", "conclusion": "skipped"}, {"name": "Complete job", "conclusion": "success"}]
CUT = [{"name": "Set up job", "conclusion": "success"}, {"name": "Run", "conclusion": "cancelled"}]
def job(n, concl="success", steps=RAN, status="completed"): return {"name": n, "status": status, "conclusion": concl, "steps": steps}
def run(rid, sec, concl="success", status="completed", head=H, event="pull_request"):
    return {"databaseId": rid, "createdAt": at(sec), "status": status, "conclusion": concl, "workflowName": "CI", "headSha": head, "event": event}
N = bq.CI_FULL_JOBS
FULL = [job(n) for n in N]
EMPTY = [job(n, "cancelled", []) for n in N]                     # cancelled before any step
CUTJOBS = [job(n, "cancelled", CUT) for n in N]                  # cancelled while running
MIXED = [job(n, ("success", "cancelled", "skipped", "")[i % 4], RAN if i % 4 == 0 else CUT) for i, n in enumerate(N)]
LIGHT = [job(n, steps=RAN if n in bq.CI_LIGHT_JOBS else IDLE) for n in N]
def with_job(jobs, name, concl): return [dict(j, conclusion=concl) if j["name"] == name else j for j in jobs]
BAD = with_job(FULL, "unit (22)", "failure")
GOING = [job(n, "", status="in_progress") for n in N]
QUEUED = [job(n, "", [], status="queued") for n in N]
def state(*pairs, since="any", broken=()):
    bq.sset("t44", "ci-full-at", since); gh = FakeGH(pairs, broken); real = bq.sh; bq.sh = gh
    try: return bq.ci_full_run_state("t44", URL, H), gh
    finally: bq.sh = real
def both(*pairs, **kw):
    """The answer in gh's list order and in the reverse order; both must agree (g)."""
    a, _ = state(*pairs, **kw); b, _ = state(*reversed(pairs), **kw)
    return a if a == b else ("ORDER", a, b)
cancelled8 = lambda st: isinstance(st, list) and len(st) == 8

PASS = (run(500, 0), FULL)
DISPATCH_PASS = (run(501, 0, event="workflow_dispatch"), FULL)

# ---- (a) a redundant cancelled run over an earlier pass ----
check("(a) newest cancelled before any step, earlier 8/8 pass: pass", both((run(510, 600, "cancelled", event="workflow_dispatch"), EMPTY), PASS) == "pass")
check("(a) newest cancelled while running (steps cut), earlier pass: pass", both((run(511, 600, "cancelled"), CUTJOBS), PASS) == "pass")
check("(a) cancelled run whose jobs are success, cancelled, skipped or none: pass", both((run(512, 600, "cancelled"), MIXED), PASS) == "pass")
check("(a) the earlier pass is a dispatched run: pass", both((run(513, 600, "cancelled"), CUTJOBS), DISPATCH_PASS) == "pass")
check("(a) one second earlier is earlier: pass", both((run(514, 1, "cancelled"), CUTJOBS), PASS) == "pass")
check("(a) two cancelled runs over the pass: pass", both((run(515, 900, "cancelled"), CUTJOBS), (run(516, 600, "cancelled"), EMPTY), PASS) == "pass")
st, gh = state((run(510, 600, "cancelled"), EMPTY), PASS)
check("(a) the earlier pass is the run read, each run viewed once", gh.viewed == ["510", "500"])
check("(a) a gh error while reading the earlier run: None", state((run(510, 600, "cancelled"), EMPTY), PASS, broken=[500])[0] is None)

# ---- (b) a cancelled run with a failed job still counts ----
st = both((run(520, 600, "cancelled"), BAD), PASS)
check("(b) cancelled run with a failed job, earlier pass: the failed name", st == ["unit (22)"])
st = both((run(521, 600, "cancelled"), with_job(CUTJOBS, "system (22)", "timed_out")), PASS)
check("(b) cancelled run with a timed-out job: still read (8 names)", cancelled8(st) and "system (22)" in st)
st = both((run(522, 600, "cancelled"), with_job(FULL, "gates (22)", "startup_failure")), PASS)
check("(b) any other conclusion fails closed: the job name", st == ["gates (22)"])
# review fix (round 1): a cancelled run with a failed job under a clean cancel (t265 L1 skips it at k>0) is never stepped
# over to reach the pass; the newer cancelled run is read as before (needs-attention), never "pass".
for top in (CUTJOBS, EMPTY):
    st = both((run(523, 900, "cancelled"), top), (run(524, 600, "cancelled"), BAD), PASS)
    check(f"(b) clean cancel over a cancelled run with a failed job over the pass: not pass ({top[0]['steps'] and 'cut' or 'empty'})", cancelled8(st))
st = both((run(525, 900, "cancelled"), CUTJOBS), (run(526, 600, "cancelled"), with_job(CUTJOBS, "system (22)", "timed_out")), PASS)
check("(b) clean cancel over a cancelled run with a timed-out job over the pass: not pass", cancelled8(st))
st = both((run(527, 900, "cancelled"), CUTJOBS), (run(528, 700, "cancelled"), EMPTY), (run(529, 600, "cancelled"), BAD), PASS)
check("(b) two clean cancels over a cancelled failed run over the pass: not pass", cancelled8(st))

# ---- (c) no earlier pass: as before ----
check("(c) lone cancelled run: 8 cancelled names", cancelled8(both((run(530, 600, "cancelled"), CUTJOBS))))
check("(c) earlier run failed: the cancelled run is read (8 names)", cancelled8(both((run(531, 600, "cancelled"), CUTJOBS), (run(532, 0, "failure"), BAD))))
check("(c) earlier run is a light run (idle legs): 8 names", cancelled8(both((run(533, 600, "cancelled"), CUTJOBS), (run(534, 0), LIGHT))))
check("(c) earlier run cancelled too: 8 names", cancelled8(both((run(535, 600, "cancelled"), CUTJOBS), (run(536, 0, "cancelled"), EMPTY))))
check("(c) earlier run still going: 8 names", cancelled8(both((run(537, 600, "cancelled"), CUTJOBS), (run(538, 0, "", "in_progress"), GOING))))
short = [j for j in FULL if j["name"] != "unit (22)"]
check("(c) earlier run missing a job name: 8 names", cancelled8(both((run(539, 600, "cancelled"), CUTJOBS), (run(540, 0), short))))
bad_ts = dict(run(541, 0), createdAt="not a time")   # sorts last; never taken as earlier (fails closed)
check("(c) the earlier pass's createdAt unreadable: not used (8 names)", cancelled8(both((run(542, 600, "cancelled"), CUTJOBS), (bad_ts, FULL))))
far = [(run(560 + i, 600 - i, "cancelled"), EMPTY) for i in range(6)]
check("(c) the earlier pass beyond the runs the read reaches: read as before", cancelled8(state(*far, PASS)[0]))

# ---- (d) a newer run that is queued, going or failed is still read ----
check("(d) newest run queued, earlier pass: pending", both((run(550, 600, "", "queued"), QUEUED), PASS) == "pending")
check("(d) newest run in progress, earlier pass: pending", both((run(551, 600, "", "in_progress"), GOING), PASS) == "pending")
check("(d) newest really failed, earlier pass: the failed name", both((run(552, 600, "failure"), BAD), PASS) == ["unit (22)"])
check("(d) cancelled, then a run in progress, then the pass: pending",
      both((run(553, 900, "cancelled"), EMPTY), (run(554, 600, "", "in_progress"), GOING), PASS) == "pending")
check("(d) cancelled, then a real failure, then the pass: the failed name",
      both((run(555, 900, "cancelled"), EMPTY), (run(556, 600, "failure"), BAD), PASS) == ["unit (22)"])
st, gh = state((run(555, 900, "cancelled"), EMPTY), (run(556, 600, "failure"), BAD), PASS)
check("(d) no run is viewed twice", len(gh.viewed) == len(set(gh.viewed)))

# ---- (e) another head sha ----
check("(e) earlier pass on another head sha: not used (8 names)", cancelled8(both((run(570, 600, "cancelled"), CUTJOBS), (run(571, 0, head=OTHER), FULL))))

# ---- (f) ci-full-at ----
check("(f) earlier pass created before ci-full-at: not used (8 names)", cancelled8(both((run(580, 600, "cancelled"), CUTJOBS), PASS, since=at(300))))
check("(f) earlier pass created after ci-full-at: pass", both((run(581, 600, "cancelled"), CUTJOBS), PASS, since=at(-60)) == "pass")

# ---- (h) queue-43 same-second cases unchanged ----
twin = (run(590, 0, "cancelled"), EMPTY)
check("(h) empty cancelled twin, same second as the pass: pass in both orders", both(twin, PASS) == "pass")
st, _ = state((run(591, 0, "cancelled"), CUTJOBS), PASS)
check("(h) cancelled run with steps, same second as the pass, listed first: still cancelled", cancelled8(st))
st, _ = state(PASS, (run(591, 0, "cancelled"), CUTJOBS))
check("(h) the same tie with the pass listed first: pass (queue-43 answer)", st == "pass")
check("(h) a tie of empty cancelled runs only: 8 names", cancelled8(both((run(592, 0, "cancelled"), EMPTY), (run(593, 0, "cancelled"), EMPTY))))
check("(h) the twin tied with a light run: pending, never pass", both(twin, (run(594, 0), LIGHT)) == "pending")
check("(h) a newer real failure with its own empty twin: the failed name",
      both((run(595, 20, "cancelled"), EMPTY), (run(596, 20, "failure"), BAD), PASS, twin) == ["unit (22)"])

# ---- queue-45 (t296): the same rule on two-tier runs (a `CI result` job; 7 required, unit may skip its steps) ----
TT = [job("changes")] + [job(n, steps=IDLE if n.startswith("unit") else RAN) for n in N] + [job("CI result")]
TT_CUT = [job(j["name"], "cancelled", CUT) for j in TT]
check("(t296) newer two-tier run cancelled with no failed job over an earlier two-tier full pass: pass", both((run(600, 600, "cancelled"), TT_CUT), (run(601, 0), TT)) == "pass")
check("(t296) the earlier two-tier run had a failed unit job: no earlier pass",
      isinstance(both((run(602, 600, "cancelled"), TT_CUT), (run(603, 0, "failure"), with_job(TT, "unit (22)", "failure"))), list))

# ---- helpers ----
check("ci_run_cancel_only: cancelled/skipped/success/none", bq.ci_run_cancel_only(MIXED) and bq.ci_run_cancel_only(EMPTY))
check("ci_run_cancel_only: failure is not", not bq.ci_run_cancel_only(BAD))
check("ci_run_full_pass: 8/8 that really ran", bq.ci_run_full_pass(FULL, N) and not bq.ci_run_full_pass(LIGHT, N) and not bq.ci_run_full_pass(short, N))

shutil.rmtree(home, ignore_errors=True)
if fails:
    print("FAIL:", *fails, sep="\n  "); sys.exit(1)
print("test_ci_cancelled_newer: all probes pass")
