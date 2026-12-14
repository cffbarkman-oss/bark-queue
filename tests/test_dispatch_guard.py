"""queue-46-dispatch-guard (T3, DECISIONS "CI cuts round 2", 13 Dec 2026, t228u): `bqueue dispatch-full <repo> <pr>` dispatches full
CI by hand only when no CI run on the PR head already passed full and none is queued or in progress. Run:
python3 -I tests/test_dispatch_guard.py (no network: a scratch BQ_HOME, gh is a fake that serves gh pr view, gh run list, gh run view
and records gh workflow run).

Cases (the item prompt's list): passed legacy 8/8 -> refuse; passed two-tier full -> refuse; in-progress (and queued) run -> refuse;
only a light run passed (two-tier light, legacy light with idle legs) -> allow; failed full run -> allow; MAIN-RED without --main-fix
-> refuse (with it -> allow); gh error (pr view, run list, run view, a timeout) -> refuse (fail closed); --dry-run (and BQ_DRY)
never dispatches. Plus: a passing run older than a failed one still refuses; closed, cross-repository or trunk-branch PRs refuse;
run as the agent user refuses; the one gh call is exactly the queue-30e shape with ci_dispatch=True; a failed dispatch exits 1 and
records nothing; the state file and the runner.log line; never gh api, gh auth or gh run cancel.
queue-46b (T3 t313): with state/<id>/ci-full-at only the merge gate's own read (ci_full_run_state) of "pass" refuses, so the gate
never waits on a full run the guard refuses; a recorded dispatch under 10 minutes old with no CI run listed since refuses a repeat."""
import os, sys, io, json, shutil, tempfile, datetime, argparse, subprocess, contextlib, importlib.util
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqdisp-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
json.dump({"secret_scan": False, "host_guard": {"enabled": False}}, open(os.path.join(home, "settings.json"), "w"))
json.dump({"BLOOM": {"path": "/nonexistent", "slug": "o/BLOOM", "trunk": "main", "check": "true"}}, open(os.path.join(home, "repos.json"), "w"))
open(os.path.join(home, "prompts", "p.md"), "w").write("Do the thing.\n")
os.environ.update(BQ_HOME=home, BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0")
for k in ("BQ_DRY", "BQ_DRY_LEAK", "BQ_POLL", "BQ_FIXTURE_PRS"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings()
bq.AGENT_USER = "bqdisp-no-such-agent"   # the checks of this repo run as the agent user; the guard for it is probed below
fails = []
def check(name, cond):
    if not cond: fails.append(name)

H = "4600" + "ab" * 18
BR = "queue/x-46-2026-12-14"
URL = "https://github.com/o/BLOOM/pull/46"
ID = "x-46"
open(os.path.join(home, "queue.tsv"), "w").write(bq.HEADER + "\t".join([ID, "BLOOM", "main", "opus", "p.md", "docs/", "-", "ci(x-46): s", "t", "-", "code"]) + "\n")
bq.sset(ID, "pr", URL)
MAIN_RED = os.path.join(home, "MAIN-RED")

class R:
    def __init__(s, rc=0, out="", err=""): s.returncode, s.stdout, s.stderr = rc, out, err
class FakeGH:
    def __init__(s, pairs, pr=None, pr_rc=0, list_rc=0, view_rc=0, dispatch_rc=0, timeout_on=None):
        s.runs = [r for r, _ in pairs]; s.jobs = {str(r["databaseId"]): j for r, j in pairs}; s.calls = []; s.dispatched = []
        s.pr = dict({"number": 46, "url": URL, "state": "OPEN", "headRefName": BR, "headRefOid": H, "isCrossRepository": False}, **(pr or {}))
        s.pr_rc, s.list_rc, s.view_rc, s.dispatch_rc, s.timeout_on = pr_rc, list_rc, view_rc, dispatch_rc, timeout_on
    def __call__(s, cmd, cwd=None, env=None, timeout=300, input=None, ci_dispatch=False):
        cmd = [str(c) for c in cmd]; s.calls.append(cmd)
        if s.timeout_on and cmd[1:3] == s.timeout_on: raise subprocess.TimeoutExpired(cmd, timeout)
        if cmd[1:3] == ["pr", "view"]: return R(s.pr_rc, json.dumps(s.pr) if s.pr_rc == 0 else "", "" if s.pr_rc == 0 else "HTTP 502")
        if cmd[1:3] == ["run", "list"]: return R(s.list_rc, json.dumps(s.runs) if s.list_rc == 0 else "", "" if s.list_rc == 0 else "HTTP 502")
        if cmd[1:3] == ["run", "view"]: return R(s.view_rc, json.dumps({"jobs": s.jobs.get(cmd[3], [])}) if s.view_rc == 0 else "", "HTTP 502")
        if cmd[1:3] == ["workflow", "run"]:
            s.dispatched.append((cmd, ci_dispatch)); return R(s.dispatch_rc, "", "" if s.dispatch_rc == 0 else "HTTP 422: no workflow_dispatch")
        return R(1, "", "unexpected gh call")

T0 = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
def at(sec): return (T0 + datetime.timedelta(seconds=sec)).strftime("%Y-%m-%dT%H:%M:%SZ")
RAN = [{"name": "Set up job", "conclusion": "success"}, {"name": "Run", "conclusion": "success"}, {"name": "Complete job", "conclusion": "success"}]
IDLE = [{"name": "Set up job", "conclusion": "success"}, {"name": "Run", "conclusion": "skipped"}, {"name": "Complete job", "conclusion": "success"}]
def job(n, concl="success", steps=RAN, status="completed"): return {"name": n, "status": status, "conclusion": concl, "steps": steps}
def skipjob(n): return {"name": n, "status": "completed", "conclusion": "skipped", "steps": []}
def run(rid, sec, concl="success", status="completed"):
    return {"databaseId": rid, "createdAt": at(sec), "status": status, "conclusion": concl, "workflowName": "CI", "headSha": H, "event": "pull_request"}
LEG = bq.CI_FULL_JOBS
UNIT = ["unit (22)", "unit (24)"]
LEG_FULL = [job(n) for n in LEG]
LEG_LIGHT = [job(n, steps=RAN if n in bq.CI_LIGHT_JOBS else IDLE) for n in LEG]
LEG_FAILED = [job(n, "failure" if n == "system (24)" else "success") for n in LEG]
TT_FULL = [job("changes"), skipjob("light")] + [job(n, steps=IDLE if n in UNIT else RAN) for n in LEG] + [job("CI result")]
TT_LIGHT = [job("changes"), job("light")] + [job(n, steps=IDLE) for n in LEG] + [job("CI result")]
TT_HEAVY = [job("changes"), skipjob("light")] + [job(n, steps=RAN if n in bq.CI_LIGHT_JOBS else IDLE) for n in LEG] + [job("CI result")]
TT_FAILED = [dict(j, conclusion="failure") if j["name"] == "gates (24)" else j for j in TT_FULL]

def go(gh, reason="probe", main_fix=False, dry_run=False):
    """Run `bqueue dispatch-full BLOOM 46` with gh faked: (exit code, stdout)."""
    a = argparse.Namespace(repo="BLOOM", pr=46, reason=reason, main_fix=main_fix, dry_run=dry_run)
    real = bq.sh; bq.sh = gh; out = io.StringIO(); rc = 0
    try:
        with contextlib.redirect_stdout(out):
            try: rc = bq.cmd_dispatch_full(a) or 0
            except SystemExit as e: rc = e.code
    finally: bq.sh = real
    return rc, out.getvalue()
STATE_FILE = os.path.join(home, "state", ID, f"dispatch-{H[:12]}")
def clean():
    if os.path.exists(STATE_FILE): os.remove(STATE_FILE)
    if os.path.exists(MAIN_RED): os.remove(MAIN_RED)
def refused(name, gh, rc, out, word):
    check(f"{name}: exit 2 ({rc})", rc == 2)
    check(f"{name}: one line, says why ({out!r})", out.startswith("refused: ") and out.count("\n") == 1 and word in out)
    check(f"{name}: no dispatch", not gh.dispatched and not any(c[1:3] == ["workflow", "run"] for c in gh.calls))
    check(f"{name}: no state file", not os.path.exists(STATE_FILE))
def allowed(name, gh, rc, out):
    check(f"{name}: exit 0 ({rc}, {out!r})", rc == 0)
    check(f"{name}: exactly one dispatch", len(gh.dispatched) == 1)
    if gh.dispatched:
        cmd, flag = gh.dispatched[0]
        check(f"{name}: the queue-30e shape ({cmd})", cmd == ["gh", "workflow", "run", "ci.yml", "-R", "o/BLOOM", "--ref", BR] and bq.gh_dispatch_ok(cmd))
        check(f"{name}: sent with ci_dispatch=True", flag is True)

# ---- refuse: a run on the head already passed the full rule ----
clean(); gh = FakeGH([(run(1, 0), LEG_FULL)]); rc, out = go(gh); refused("legacy 8/8 passed", gh, rc, out, "already passed full (8/8)")
clean(); gh = FakeGH([(run(2, 0), TT_FULL)]); rc, out = go(gh); refused("two-tier full passed", gh, rc, out, f"already passed full ({bq.CI_TIER_FULL_WORDS})")
clean(); gh = FakeGH([(run(4, 60, "failure"), LEG_FAILED), (run(3, 0), LEG_FULL)]); rc, out = go(gh)
refused("a passing full run older than a failed one", gh, rc, out, "CI run 3")
clean(); gh = FakeGH([(run(5, 60), LEG_LIGHT), (run(6, 0), TT_FULL)]); rc, out = go(gh)
refused("a light run newer than a passing full run", gh, rc, out, "CI run 6")

# ---- refuse: a CI run on the head is queued or in progress ----
clean(); gh = FakeGH([(run(7, 0, "", "in_progress"), [job(n, "", status="in_progress") for n in LEG])]); rc, out = go(gh)
refused("in-progress run", gh, rc, out, "in_progress")
clean(); gh = FakeGH([(run(8, 0, "", "queued"), [])]); rc, out = go(gh); refused("queued run", gh, rc, out, "queued")
clean(); gh = FakeGH([(run(9, 60, "", "in_progress"), []), (run(10, 0, "failure"), LEG_FAILED)]); rc, out = go(gh)
refused("in-progress run next to a failed one", gh, rc, out, "wait for it")

# ---- allow: only a light run passed, or the full run failed ----
clean(); gh = FakeGH([(run(11, 0), TT_LIGHT)]); rc, out = go(gh, reason="flaky\tsystem (24)\nretry"); allowed("only a two-tier light run passed", gh, rc, out)
check("allow: state/<id>/dispatch-<head12> holds time, reason, result", os.path.exists(STATE_FILE)
      and open(STATE_FILE).read().strip().split("\t")[1:] == ["flaky system (24) retry", "ok"]
      and open(STATE_FILE).read().startswith(T0.strftime("%Y-%m-%d")))
log = open(os.path.join(home, "logs", "runner.log")).read()
check("allow: one dispatch-full line in runner.log", log.count("dispatch-full: o/BLOOM#46") == 1 and f"item {ID}" in log and "reason: flaky system (24) retry" in log)
check("allow: the output names the state file", f"state/{ID}/dispatch-{H[:12]}" in out)
clean(); gh = FakeGH([(run(12, 0), LEG_LIGHT)]); rc, out = go(gh); allowed("only a legacy light run passed (idle legs)", gh, rc, out)
clean(); gh = FakeGH([(run(13, 0), TT_HEAVY)]); rc, out = go(gh); allowed("only a two-tier heavy run passed", gh, rc, out)
clean(); gh = FakeGH([(run(14, 0, "failure"), LEG_FAILED)]); rc, out = go(gh); allowed("failed legacy full run", gh, rc, out)
clean(); gh = FakeGH([(run(15, 0, "failure"), TT_FAILED)]); rc, out = go(gh); allowed("failed two-tier full run", gh, rc, out)
clean(); gh = FakeGH([]); rc, out = go(gh); allowed("no CI run on the head at all", gh, rc, out)
clean(); gh = FakeGH([(run(16, 0, "cancelled"), [job(n, "cancelled", []) for n in LEG])]); rc, out = go(gh); allowed("a cancelled full run", gh, rc, out)

# ---- MAIN-RED ----
clean(); open(MAIN_RED, "w").write("CI deadbeef failure https://github.com/o/BLOOM/actions/runs/1\n")
gh = FakeGH([(run(17, 0), TT_LIGHT)]); rc, out = go(gh); refused("MAIN-RED without --main-fix", gh, rc, out, "--main-fix")
check("MAIN-RED: refused before any gh call", not gh.calls)
gh = FakeGH([(run(17, 0), TT_LIGHT)]); rc, out = go(gh, main_fix=True); allowed("MAIN-RED with --main-fix", gh, rc, out)
check("MAIN-RED with --main-fix: the log line says so", "; --main-fix (queue-46)" in open(os.path.join(home, "logs", "runner.log")).read())
os.remove(STATE_FILE); gh = FakeGH([(run(18, 0), LEG_FULL)]); rc, out = go(gh, main_fix=True)
refused("MAIN-RED with --main-fix still refuses a head that passed full", gh, rc, out, "already passed")

# ---- gh errors: fail closed ----
clean(); gh = FakeGH([(run(19, 0), TT_LIGHT)], pr_rc=1); rc, out = go(gh); refused("gh pr view fails", gh, rc, out, "fail closed")
clean(); gh = FakeGH([(run(19, 0), TT_LIGHT)], list_rc=1); rc, out = go(gh); refused("gh run list fails", gh, rc, out, "fail closed")
clean(); gh = FakeGH([(run(19, 0), TT_LIGHT)], view_rc=1); rc, out = go(gh); refused("gh run view fails", gh, rc, out, "fail closed")
clean(); gh = FakeGH([(run(19, 0), TT_LIGHT)], timeout_on=["pr", "view"]); rc, out = go(gh); refused("gh pr view times out", gh, rc, out, "timed out")
clean(); gh = FakeGH([(run(19, 0), TT_LIGHT)], timeout_on=["run", "list"]); rc, out = go(gh); refused("gh run list times out", gh, rc, out, "fail closed")
clean(); gh = FakeGH([(run(19, 0), TT_LIGHT)], timeout_on=["run", "view"]); rc, out = go(gh); refused("gh run view times out", gh, rc, out, "fail closed")
clean(); gh = FakeGH([(run(19, 0), TT_LIGHT)], pr={"headRefOid": ""}); rc, out = go(gh); refused("gh gives no head", gh, rc, out, "no head commit")

# ---- other refusals ----
clean(); gh = FakeGH([], pr={"state": "MERGED"}); rc, out = go(gh); refused("a merged PR", gh, rc, out, "not open")
clean(); gh = FakeGH([], pr={"isCrossRepository": True}); rc, out = go(gh); refused("a fork PR", gh, rc, out, "not in o/BLOOM")
clean(); gh = FakeGH([], pr={"isCrossRepository": None}); rc, out = go(gh); refused("gh did not say cross-repository", gh, rc, out, "did not say")
for b in ("main", "integration/x", "refs/heads/x", "-x"):
    clean(); gh = FakeGH([], pr={"headRefName": b}); rc, out = go(gh); refused(f"branch {b}", gh, rc, out, "may be dispatched on")
a = argparse.Namespace(repo="NOPE", pr=46, reason="", main_fix=False, dry_run=False)
with contextlib.redirect_stdout(io.StringIO()) as o:
    try: rc = bq.cmd_dispatch_full(a)
    except SystemExit as e: rc = e.code
check("unknown repo: exit 2", rc == 2 and "unknown repo NOPE" in o.getvalue())
bq.AGENT_USER = __import__("getpass").getuser()
clean(); gh = FakeGH([]); rc, out = go(gh); refused("run as the agent user", gh, rc, out, "agents never dispatch")
check("agent user: refused before any gh call", not gh.calls)
bq.AGENT_USER = "bqdisp-no-such-agent"

# ---- dry run never dispatches ----
clean(); gh = FakeGH([(run(20, 0), TT_LIGHT)]); rc, out = go(gh, dry_run=True)
check(f"dry run: exit 0 and prints the command ({out!r})", rc == 0 and out.startswith("dry run, nothing sent; would run: gh workflow run ci.yml -R o/BLOOM --ref " + BR))
check("dry run: no dispatch, no state file", not gh.dispatched and not os.path.exists(STATE_FILE))
gh = FakeGH([(run(21, 0), LEG_FULL)]); rc, out = go(gh, dry_run=True); refused("dry run of a refused head", gh, rc, out, "already passed")
bq.DRY = True; gh = FakeGH([(run(22, 0), TT_LIGHT)]); rc, out = go(gh); bq.DRY = False
check("BQ_DRY: no dispatch", rc == 0 and not gh.dispatched and out.startswith("dry run"))

# ---- a failed dispatch ----
clean(); n0 = open(os.path.join(home, "logs", "runner.log")).read().count("dispatch-full:")
gh = FakeGH([(run(23, 0), TT_LIGHT)], dispatch_rc=1); rc, out = go(gh)
check(f"failed dispatch: exit 1 ({rc}, {out!r})", rc == 1 and "failed: HTTP 422" in out)
check("failed dispatch: no state file", not os.path.exists(STATE_FILE))
check("failed dispatch: logged", open(os.path.join(home, "logs", "runner.log")).read().count("dispatch-full:") == n0 + 1)
clean(); gh = FakeGH([(run(24, 0), TT_LIGHT)], timeout_on=["workflow", "run"]); rc, out = go(gh)
check("dispatch timeout: exit 1, recorded (the run may exist)", rc == 1 and os.path.exists(STATE_FILE) and "timed out" in open(STATE_FILE).read())

# ---- a PR no queue item names: dispatched, no state file ----
clean(); bq.sset(ID, "pr", "https://github.com/o/BLOOM/pull/999")
gh = FakeGH([(run(25, 0), TT_LIGHT)]); rc, out = go(gh); allowed("a PR of no queue item", gh, rc, out)
check("a PR of no queue item: no state file", not os.path.exists(STATE_FILE))
bq.sset(ID, "pr", URL)

# ---- queue-46b (round-0 medium): with state/<id>/ci-full-at, only the merge gate's own read of "pass" refuses ----
CFA = os.path.join(home, "state", ID, "ci-full-at")
clean(); bq.sset(ID, "ci-full-at", at(30))
gh = FakeGH([(run(30, 60), LEG_LIGHT), (run(31, 0), LEG_FULL)]); rc, out = go(gh)
allowed("ci-full-at after a passing full run, newer light run: the gate reads pending, so allowed", gh, rc, out)
clean(); bq.sset(ID, "ci-full-at", at(30)); real = bq.sh; bq.sh = FakeGH([(run(30, 60), LEG_LIGHT), (run(31, 0), LEG_FULL)])
try: dd = bq.dispatch_full_decision("BLOOM", 46)
finally: bq.sh = real
check(f"ci-full-at after the pass: the decision says the gate does not read run 31 ({dd['why']!r})",
      dd["ok"] and dd["item"] == ID and "CI run 31" in dd["why"] and "does not read it (pending)" in dd["why"])
clean(); bq.sset(ID, "ci-full-at", at(30)); gh = FakeGH([(run(32, 0), LEG_FULL)]); rc, out = go(gh)
allowed("ci-full-at after the only passing full run: the gate sees no run yet, so allowed", gh, rc, out)
clean(); bq.sset(ID, "ci-full-at", "any"); gh = FakeGH([(run(33, 60), TT_LIGHT), (run(34, 0), TT_FULL)]); rc, out = go(gh)
allowed("ci-full-at any, a light run newer than a two-tier full pass: the gate reads the light run, so allowed", gh, rc, out)
clean(); bq.sset(ID, "ci-full-at", at(-30)); gh = FakeGH([(run(35, 0), LEG_FULL)]); rc, out = go(gh)
refused("ci-full-at before a passing full run the gate reads", gh, rc, out, "merge gate of item x-46 reads a pass")
clean(); bq.sset(ID, "ci-full-at", "any"); gh = FakeGH([(run(36, 0), TT_FULL)]); rc, out = go(gh)
refused("ci-full-at any, the newest run passed two-tier full", gh, rc, out, "reads a pass")
clean(); bq.sset(ID, "ci-full-at", at(-30)); gh = FakeGH([(run(37, 60, "failure"), LEG_FAILED), (run(38, 0), LEG_FULL)]); rc, out = go(gh)
allowed("ci-full-at before both, a failed full run newer than a pass: the gate reads the failure, so allowed", gh, rc, out)
clean(); bq.sset(ID, "ci-full-at", "not a time"); gh = FakeGH([(run(39, 0), LEG_FULL)]); rc, out = go(gh)
refused("ci-full-at unreadable: the gate read fails", gh, rc, out, "fail closed")
os.remove(CFA)
clean(); gh = FakeGH([(run(40, 60), LEG_LIGHT), (run(41, 0), LEG_FULL)]); rc, out = go(gh)
refused("no ci-full-at: any passing full run on the head still refuses", gh, rc, out, "CI run 41")

# ---- queue-46b (round-0 low): a recorded dispatch a moment ago with no run listed since refuses a repeat ----
clean(); gh = FakeGH([(run(42, -900), TT_LIGHT)]); rc, out = go(gh); allowed("first dispatch", gh, rc, out)
gh = FakeGH([(run(42, -900), TT_LIGHT)]); rc, out = go(gh)
check(f"repeat seconds later, no new run listed: exit 2 ({rc}, {out!r})", rc == 2 and "dispatched on" in out and "wait for it" in out)
check("repeat: no second dispatch", not gh.dispatched)
gh = FakeGH([(run(43, 5), TT_LIGHT), (run(42, -900), TT_LIGHT)]); rc, out = go(gh)
allowed("repeat after GitHub lists a new (finished, light) run since the dispatch", gh, rc, out)
clean(); bq.sset(ID, f"dispatch-{H[:12]}", f"{at(-1200)}\told\tok"); gh = FakeGH([(run(44, -1300), TT_LIGHT)]); rc, out = go(gh)
allowed("a recorded dispatch older than the repeat window", gh, rc, out)
clean(); bq.sset(ID, f"dispatch-{H[:12]}", f"{at(-10)}\tx\tfailed: HTTP 422"); gh = FakeGH([]); rc, out = go(gh)
allowed("a recorded failed dispatch does not hold a repeat", gh, rc, out)
clean()

# ---- never gh api, gh auth or a cancel; the real sh still refuses the dispatch without ci_dispatch ----
src = open(os.path.join(ROOT, "bqlib", "cli.py"), encoding="utf-8").read()
blk = src.split("def dispatch_full_decision", 1)[1].split("\ndef main", 1)[0]
check("source: the dispatch code names no gh api, gh auth or cancel", '"api"' not in blk and '"auth"' not in blk and "cancel" not in blk)
r = bq.sh(["gh", "workflow", "run", "ci.yml", "-R", "o/BLOOM", "--ref", BR])
check("sh without ci_dispatch still refuses the dispatch (queue-30)", r.returncode == 1 and "refused" in r.stderr)

# ---- the command is wired ----
p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "bqueue.py"), "dispatch-full", "--help"], capture_output=True, text=True,
                   env=dict(os.environ), timeout=60)
check("bqueue dispatch-full --help", p.returncode == 0 and "usage: bqueue dispatch-full" in p.stdout and "--main-fix" in p.stdout and "--dry-run" in p.stdout)

shutil.rmtree(home, ignore_errors=True)
if fails:
    print(f"FAIL ({len(fails)}):"); [print(" -", f) for f in fails]; sys.exit(1)
print("all dispatch-guard probes passed")
