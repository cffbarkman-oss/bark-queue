"""queue-45-ci-two-tier-read (T3 t296, 13 Dec 2026): the runner reads BLOOM's two-tier CI (light / heavy / full) instead of 8/8.
Run: python3 -I tests/test_ci_two_tier.py

A run whose jobs include `CI result` is a two-tier run (per run). Full-ci: the 7 of CI_TIER_FULL_JOBS must really run, unit may
skip its steps but must not fail. Ordinary: CI result plus build (22) + gates (22) (heavy), or plus light when the runner's own
classifier (ci_light_eligible) also calls every changed file light. Runs without CI result are read exactly as before. A scratch
BQ_HOME; gh is a fake that serves `gh run list`, `gh run view` and `gh pr checks`. Cases (the item prompt's list):
 (a) legacy 8-job runs: the same answers as before (full 8/8, idle legs pending, ordinary read from gh pr checks);
 (b) two-tier full run, unit step-skipped: pass;            (c) two-tier full run, gates (24) step-skipped: not pass;
 (d) two-tier full run, unit failed or cancelled: failed;   (e) a run with a changes or light job but no CI result: never pass
                                                                (light-shaped and heavy-shaped, going and finished);
 (f) light pass, runner agrees light: pass;                 (g) light pass, a scripts/ file in the PR (also as the old
                                                                path of a rename): needs-attention;
 (h) light pass, file or rename list unknown: needs-attention; (i) heavy pass: pass;
 (j) CI result failed while build/gates passed: failed;     (k) mode detection with and without the marker, kept on a failed read;
 (l) queue-43 empty twin and queue-44b cancelled-newer on two-tier runs;
 (m) classifier: docs/foo.md light, docs/audit/x.md heavy, README.md light, docs/x.json heavy, .github/x.md heavy,
     protected-changes heavy, a path that is not plain (space, non-ASCII) heavy like BLOOM's; the default lists are pinned.
Plus: notes say "full (7 required, t296)" for a two-tier run, bqueue ci-load counts a two-tier full run as full, and the
plan-a rules (who gets full-ci, label withdraw) hold in two-tier mode."""
import os, sys, json, shutil, tempfile, datetime, importlib.util
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqci2t-")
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

H = "2e7a0000" + "0" * 32
URL = "https://github.com/o/BLOOM/pull/180"
class R:
    def __init__(s, rc=0, out="", err=""): s.returncode, s.stdout, s.stderr = rc, out, err
class FakeGH:
    def __init__(s, pairs, checks=None, list_rc=0):
        s.runs = [r for r, _ in pairs]; s.jobs = {str(r["databaseId"]): j for r, j in pairs}; s.viewed = []; s.calls = []
        s.checks, s.list_rc = checks, list_rc
    def __call__(s, cmd, cwd=None, env=None, timeout=300, input=None, ci_dispatch=False):
        cmd = [str(c) for c in cmd]; s.calls.append(cmd)
        if cmd[1:3] == ["run", "list"]: return R(s.list_rc, json.dumps(s.runs) if s.list_rc == 0 else "", "" if s.list_rc == 0 else "HTTP 502")
        if cmd[1:3] == ["run", "view"]: s.viewed.append(cmd[3]); return R(0, json.dumps({"status": "completed", "jobs": s.jobs.get(cmd[3], [])}))
        if cmd[1:3] == ["pr", "checks"] and s.checks is not None: return R(0, json.dumps(s.checks))
        return R(1, "", "unexpected gh call")
T0 = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
def at(sec): return (T0 + datetime.timedelta(seconds=sec)).strftime("%Y-%m-%dT%H:%M:%SZ")
RAN = [{"name": "Set up job", "conclusion": "success"}, {"name": "Run", "conclusion": "success"}, {"name": "Complete job", "conclusion": "success"}]
IDLE = [{"name": "Set up job", "conclusion": "success"}, {"name": "Run", "conclusion": "skipped"}, {"name": "Complete job", "conclusion": "success"}]
CUT = [{"name": "Set up job", "conclusion": "success"}, {"name": "Run", "conclusion": "cancelled"}]
def job(n, concl="success", steps=RAN, status="completed"): return {"name": n, "status": status, "conclusion": concl, "steps": steps}
def skipjob(n): return {"name": n, "status": "completed", "conclusion": "skipped", "steps": []}
def run(rid, sec, concl="success", status="completed"):
    return {"databaseId": rid, "createdAt": at(sec), "status": status, "conclusion": concl, "workflowName": "CI", "headSha": H, "event": "pull_request"}
def with_job(jobs, name, **kw): return [dict(j, **kw) if j["name"] == name else j for j in jobs]
LEG = bq.CI_FULL_JOBS
UNIT = ["unit (22)", "unit (24)"]
# BLOOM ci-07 layouts: changes -> light / build / unit / system / gates (22, 24) -> CI result
TT_FULL = [job("changes"), skipjob("light")] + [job(n, steps=IDLE if n in UNIT else RAN) for n in LEG] + [job("CI result")]
TT_HEAVY = [job("changes"), skipjob("light")] + [job(n, steps=RAN if n in bq.CI_LIGHT_JOBS else IDLE) for n in LEG] + [job("CI result")]
TT_LIGHT = [job("changes"), job("light")] + [job(n, steps=IDLE) for n in LEG] + [job("CI result")]
LEG_FULL = [job(n) for n in LEG]
LEG_LIGHT = [job(n, steps=RAN if n in bq.CI_LIGHT_JOBS else IDLE) for n in LEG]
TT_EMPTY = [job(j["name"], "cancelled", []) for j in TT_FULL]
TT_CUT = [job(j["name"], "cancelled", CUT) for j in TT_FULL]
def full(*pairs, since="any", id="t45"):
    bq.sset(id, "ci-full-at", since); gh = FakeGH(pairs); real = bq.sh; bq.sh = gh
    try: return bq.ci_full_run_state(id, URL, H), gh
    finally: bq.sh = real
def both(*pairs, **kw):
    a, _ = full(*pairs, **kw); b, _ = full(*reversed(pairs), **kw)
    return a if a == b else ("ORDER", a, b)
FILES = {"files": ["docs/foo.md"], "old": []}
bq.pr_changed_files = lambda id, head=None: None if FILES["files"] is None else list(FILES["files"])
real_renamed_from = bq.pr_renamed_from
bq.pr_renamed_from = lambda url, head: None if FILES["old"] is None else list(FILES["old"])
def ordinary(*pairs, checks=None, files=("docs/foo.md",), list_rc=0, id="t45o", old=()):
    FILES["files"] = None if files is None else list(files)
    FILES["old"] = None if old is None else list(old)
    gh = FakeGH(pairs, checks, list_rc); real = bq.sh; bq.sh = gh
    try: return bq.ci_ordinary_run_state(id, URL, H), gh
    finally: bq.sh = real
def ck(name, bucket): return {"name": name, "bucket": bucket, "workflow": "CI", "link": "", "state": ""}
PASS_CHECKS = [ck(n, "pass") for n in LEG]

# ---- (a) legacy runs read exactly as before ----
check("(a) legacy 8/8 that really ran: pass", both((run(1, 0), LEG_FULL)) == "pass")
check("(a) legacy light run (idle legs) in the full read: pending", both((run(2, 0), LEG_LIGHT)) == "pending")
check("(a) legacy unit (22) failed: the name", both((run(3, 0, "failure"), with_job(LEG_FULL, "unit (22)", conclusion="failure"))) == ["unit (22)"])
check("(a) legacy unit step-skipped (no CI result): pending, unit is still required", both((run(4, 0), with_job(LEG_FULL, "unit (22)", steps=IDLE))) == "pending")
check("(a) legacy run missing gates (24): the name", both((run(5, 0), LEG_FULL[:-1])) == ["gates (24) (not in run 5)"])
check("(a) ci_run_full_pass with the 8 names unchanged", bq.ci_run_full_pass(LEG_FULL, LEG) and not bq.ci_run_full_pass(LEG_LIGHT, LEG))
check("(a) ci_full_names: legacy run -> the 8", bq.ci_full_names(LEG_FULL) == LEG)
st, gh = ordinary((run(6, 0), LEG_LIGHT), checks=PASS_CHECKS)
check("(a) legacy ordinary: read from gh pr checks as before (pass)", st == "pass" and any(c[1:3] == ["pr", "checks"] for c in gh.calls))
st, _ = ordinary((run(6, 0), LEG_LIGHT), checks=[ck("build (22)", "pass"), ck("gates (22)", "fail")])
check("(a) legacy ordinary: red gates (22) -> its name", st == ["gates (22)"])
st, _ = ordinary((run(6, 0), LEG_LIGHT), checks=[ck("build (22)", "pass"), ck("gates (22)", "pending")])
check("(a) legacy ordinary: pending gates (22) -> pending", st == "pending")
check("(a) legacy ordinary: no CI run on the head -> pending (fail closed)", ordinary(checks=PASS_CHECKS)[0] == "pending")
check("(a) legacy ordinary: gh run list error -> None", ordinary((run(6, 0), LEG_LIGHT), checks=PASS_CHECKS, list_rc=1)[0] is None)
check("(a) legacy run: no two-tier layout recorded", bq.ci_read_layout("t45o", H) == "legacy")

# ---- (b)-(d) two-tier full read ----
check("ci_run_two_tier: CI result job", bq.ci_run_two_tier(TT_FULL) and not bq.ci_run_two_tier(LEG_FULL) and not bq.ci_run_two_tier([]))
check("ci_full_names: two-tier run -> the 7", bq.ci_full_names(TT_FULL) == bq.CI_TIER_FULL_JOBS and len(bq.CI_TIER_FULL_JOBS) == 7)
check("CI_TIER_FULL_JOBS pinned", bq.CI_TIER_FULL_JOBS == ["build (22)", "build (24)", "system (22)", "system (24)", "gates (22)", "gates (24)", "CI result"])
check("(b) two-tier full run, unit step-skipped: pass", both((run(10, 0), TT_FULL)) == "pass")
check("(b) ... also with the unit jobs skipped at job level", both((run(11, 0), [j if j["name"] not in UNIT else skipjob(j["name"]) for j in TT_FULL])) == "pass")
check("(b) ci_run_full_pass on the run's own layout", bq.ci_run_full_pass(TT_FULL) and not bq.ci_run_full_pass(TT_HEAVY))
check("(b) layout recorded as two-tier", full((run(10, 0), TT_FULL))[0] == "pass" and bq.ci_read_layout("t45", H) == "two-tier")
check("(c) two-tier full run, gates (24) step-skipped: not pass (pending)", both((run(12, 0), with_job(TT_FULL, "gates (24)", steps=IDLE))) == "pending")
check("(c) a two-tier heavy run (24 legs idle) in the full read: not pass", both((run(13, 0), TT_HEAVY)) == "pending")
check("(c) a two-tier light run in the full read: not pass", both((run(14, 0), TT_LIGHT)) == "pending")
check("(c) CI result step-skipped (no step ran): not pass", both((run(15, 0), with_job(TT_FULL, "CI result", steps=IDLE))) != "pass")
check("(c) system (22) missing from the finished run: its name", both((run(16, 0), [j for j in TT_FULL if j["name"] != "system (22)"])) == ["system (22) (not in run 16)"])
check("(d) two-tier unit (22) failed: failed", both((run(17, 0, "failure"), with_job(TT_FULL, "unit (22)", conclusion="failure"))) == ["unit (22)"])
check("(d) two-tier unit (24) cancelled: failed", both((run(18, 0, "cancelled"), with_job(TT_FULL, "unit (24)", conclusion="cancelled", steps=CUT))) == ["unit (24)"])
check("(d) two-tier unit timed out: failed", both((run(19, 0, "failure"), with_job(TT_FULL, "unit (22)", conclusion="timed_out"))) == ["unit (22)"])
check("(d) two-tier unit still going: pending", both((run(20, 0, "", "in_progress"), with_job(TT_FULL, "unit (22)", status="in_progress", conclusion=""))) == "pending")
check("(d) ci_run_full_pass: a failed unit job is no pass", not bq.ci_run_full_pass(with_job(TT_FULL, "unit (22)", conclusion="failure")))
check("(d) two-tier CI result failed: failed", both((run(21, 0, "failure"), with_job(TT_FULL, "CI result", conclusion="failure"))) == ["CI result"])

# ---- (e) a light job without CI result: never pass ----
NO_RESULT = [j for j in TT_LIGHT if j["name"] != "CI result"]
NO_RESULT_HEAVY = [j for j in TT_HEAVY if j["name"] != "CI result"]
NO_RESULT_FULL = [j for j in TT_FULL if j["name"] != "CI result"]
check("(e) full read: light job, no CI result, finished: CI result missing, not pass", both((run(30, 0), NO_RESULT)) == ["CI result (not in run 30)"])
check("(e) full read: full-looking run with unit idle and no CI result, finished: not pass", both((run(31, 0), NO_RESULT_FULL)) == ["CI result (not in run 31)"])
check("(e) full read: a full run whose unit jobs really ran, no CI result yet, going: pending, never pass",
      both((run(35, 0, "", "in_progress"), [job("changes"), skipjob("light")] + LEG_FULL)) == "pending")
check("(e) full read: the same run finished: CI result missing, never pass",
      both((run(36, 0), [job("changes"), skipjob("light")] + LEG_FULL)) == ["CI result (not in run 36)"])
check("(e) ci_run_tier_incomplete: changes or light without CI result; never a legacy or a full two-tier run",
      bq.ci_run_tier_incomplete(NO_RESULT) and bq.ci_run_tier_incomplete([job("changes")] + LEG_FULL)
      and not bq.ci_run_tier_incomplete(LEG_FULL) and not bq.ci_run_tier_incomplete(TT_FULL) and not bq.ci_run_tier_incomplete([]))
check("(e) ci_run_full_pass: a run with changes but no CI result is no pass", not bq.ci_run_full_pass([job("changes"), skipjob("light")] + LEG_FULL))
st, gh = ordinary((run(32, 0), NO_RESULT), checks=PASS_CHECKS)
check("(e) ordinary: light job, no CI result, finished, build/gates idle: needs-attention, never pass",
      isinstance(st, tuple) and st[0] == "attention" and "CI result" in st[1])
st, _ = ordinary((run(33, 0, "", "in_progress"), [j for j in NO_RESULT] + []), checks=PASS_CHECKS)
check("(e) ordinary: the same run still going (CI result not listed yet): pending", st == "pending")
st, _ = ordinary((run(34, 0), [j if j["name"] not in bq.CI_LIGHT_JOBS else skipjob(j["name"]) for j in NO_RESULT]),
                 checks=[ck("build (22)", "skipping"), ck("gates (22)", "skipping"), ck("light", "pass")])
check("(e) ordinary: build/gates skipped at job level, light passed, no CI result: not pass (the light job is not accepted)", st != "pass")
st, gh = ordinary((run(37, 0, "", "in_progress"), NO_RESULT_HEAVY), checks=PASS_CHECKS)
check("(e) ordinary: heavy two-tier run, build/gates (22) really passed, CI result not listed yet: pending, never pass",
      st == "pending" and not any(c[1:3] == ["pr", "checks"] for c in gh.calls))
st, gh = ordinary((run(38, 0), NO_RESULT_HEAVY), checks=PASS_CHECKS)
check("(e) ordinary: the same heavy run finished without CI result: needs-attention, never pass",
      isinstance(st, tuple) and st[0] == "attention" and "CI result" in st[1] and not any(c[1:3] == ["pr", "checks"] for c in gh.calls))
st, _ = ordinary((run(39, 0), [job("changes")] + [job(n, steps=RAN if n in bq.CI_LIGHT_JOBS else IDLE) for n in LEG]), checks=PASS_CHECKS)
check("(e) ordinary: a changes job (no light job listed) and no CI result: needs-attention, never pass", isinstance(st, tuple) and st[0] == "attention")
check("(e) ordinary: a finished incomplete run is no earlier pass for queue-44b (the cancelled newer run is read)",
      isinstance(ordinary((run(29, 600, "cancelled"), TT_CUT), (run(28, 0), NO_RESULT_HEAVY), checks=PASS_CHECKS)[0], list))

# ---- (f)-(j) two-tier ordinary read ----
st, gh = ordinary((run(40, 0), TT_LIGHT), files=["docs/foo.md", "README.md", "docs/guides/a.md"])
check("(f) light pass, runner agrees light: pass", st == "pass")
check("(f) ... read from the run, never from gh pr checks", not any(c[1:3] == ["pr", "checks"] for c in gh.calls))
check("(f) layout recorded as two-tier", bq.ci_read_layout("t45o", H) == "two-tier")
st, _ = ordinary((run(41, 0), TT_LIGHT), files=["docs/foo.md", "scripts/check-x.mjs"])
check("(g) light pass, a scripts/ file in the PR: needs-attention with the t296 note", st == ("attention", bq.CI_TIER_LIGHT_NOTE))
check("(g) note text", bq.CI_TIER_LIGHT_NOTE == "light CI run on a PR the runner classifies heavy: push again or add full-ci (t296)")
check("(g) light pass, a docs/audit/ file: needs-attention", ordinary((run(42, 0), TT_LIGHT), files=["docs/audit/x.md"])[0] == ("attention", bq.CI_TIER_LIGHT_NOTE))
st, _ = ordinary((run(61, 0), TT_LIGHT), files=["docs/foo.md"], old=["scripts/check-foo.mjs"])
check("(g) light pass, docs/foo.md renamed from scripts/check-foo.mjs: needs-attention (BLOOM --no-renames: heavy)", st == ("attention", bq.CI_TIER_LIGHT_NOTE))
check("(g) light pass, a rename inside docs/: pass", ordinary((run(62, 0), TT_LIGHT), files=["docs/new.md"], old=["docs/old.md"])[0] == "pass")
check("(h) light pass, renamed files unknown: needs-attention", ordinary((run(63, 0), TT_LIGHT), old=None)[0] == ("attention", bq.CI_TIER_LIGHT_NOTE))
check("(i) heavy pass, renamed files unknown: pass (not read)", ordinary((run(64, 0), TT_HEAVY), old=None)[0] == "pass")
check("(h) light pass, file list unknown: needs-attention", ordinary((run(43, 0), TT_LIGHT), files=None)[0] == ("attention", bq.CI_TIER_LIGHT_NOTE))
check("(h) light pass, empty file list: needs-attention (stricter)", ordinary((run(44, 0), TT_LIGHT), files=[])[0] == ("attention", bq.CI_TIER_LIGHT_NOTE))
st, gh = ordinary((run(45, 0), TT_HEAVY), files=["packages/a/src/x.ts"])
check("(i) heavy pass: pass (no file list needed)", st == "pass" and not any(c[1:3] == ["pr", "checks"] for c in gh.calls))
check("(i) heavy pass with an unknown file list: pass", ordinary((run(46, 0), TT_HEAVY), files=None)[0] == "pass")
check("(i) a full run read for an ordinary PR: pass", ordinary((run(47, 0), TT_FULL), files=None)[0] == "pass")
check("(j) CI result failed while build/gates passed: failed", ordinary((run(48, 0, "failure"), with_job(TT_HEAVY, "CI result", conclusion="failure")))[0] == ["CI result"])
check("(j) gates (22) failed: its name (and CI result)", ordinary((run(49, 0, "failure"), with_job(with_job(TT_HEAVY, "gates (22)", conclusion="failure"), "CI result", conclusion="failure")))[0] == ["gates (22)", "CI result"])
check("(j) light failed: its name", ordinary((run(50, 0, "failure"), with_job(with_job(TT_LIGHT, "light", conclusion="failure"), "CI result", conclusion="failure")))[0] == ["light", "CI result"])
check("(j) a cancelled job: its name", ordinary((run(51, 0, "cancelled"), with_job(TT_HEAVY, "build (22)", conclusion="cancelled", steps=CUT)))[0] == ["build (22)"])
check("two-tier ordinary: CI result still going: pending", ordinary((run(52, 0, "", "in_progress"), with_job(TT_HEAVY, "CI result", status="queued", conclusion="", steps=[])))[0] == "pending")
check("two-tier ordinary: light still going: pending", ordinary((run(53, 0, "", "in_progress"), with_job(with_job(TT_LIGHT, "light", status="in_progress", conclusion=""), "CI result", status="queued", conclusion="", steps=[])))[0] == "pending")
st, _ = ordinary((run(54, 0), with_job(TT_HEAVY, "build (22)", steps=IDLE)))
check("two-tier ordinary: CI result green but neither heavy nor light really ran: needs-attention", isinstance(st, tuple) and "neither" in st[1])
st, _ = ordinary((run(55, 0), with_job(TT_HEAVY, "CI result", steps=IDLE)))
check("two-tier ordinary: CI result green without a step: needs-attention", isinstance(st, tuple) and "without running a step" in st[1])
check("two-tier ordinary: CI result skipped: failed", ordinary((run(56, 0), with_job(TT_HEAVY, "CI result", conclusion="skipped", steps=[])))[0] == ["CI result (skipped)"])
LABEL_ONLY = (run(57, 30), [skipjob(n) for n in ("changes", "light", "build", "unit", "system", "gates", "CI result")])
check("two-tier ordinary: a newer label-only run is passed over", ordinary(LABEL_ONLY, (run(58, 0), TT_HEAVY))[0] == "pass")
check("two-tier ordinary: the newest run decides (a newer failure over an older pass)",
      ordinary((run(59, 60, "failure"), with_job(TT_HEAVY, "CI result", conclusion="failure")), (run(60, 0), TT_HEAVY))[0] == ["CI result"])

# ---- ci_policy_gate in two-tier mode (the ordinary path and the notes) ----
MODE = {"m": "two-tier"}; FULLITEM = [False]
real_mode, real_fci, real_red = bq.ci_mode, bq.full_ci_item, bq.main_red
bq.ci_mode = lambda repo: MODE["m"]; bq.full_ci_item = lambda id, it, head: FULLITEM[0]; bq.main_red = lambda: False
IT = {"id": "g45", "repo": "BLOOM", "areas": "docs/x/"}
def gate(*pairs, files=("docs/foo.md",), have=(), id="g45"):
    FILES["files"] = None if files is None else list(files)
    gh = FakeGH(pairs); real = bq.sh; bq.sh = gh
    try: return bq.ci_policy_gate(id, dict(IT, id=id), URL, H, set(have))
    finally: bq.sh = real
check("gate: two-tier light, runner agrees: ready-to-merge", gate((run(70, 0), TT_LIGHT)) == ("ready-to-merge", None))
w, n = gate((run(71, 0), TT_LIGHT), files=["docs/foo.md", "scripts/x.mjs"])
check("gate (g): two-tier light, runner heavy: needs-attention with the t296 note", w == "needs-attention" and bq.CI_TIER_LIGHT_NOTE in n)
w, n = gate((run(72, 0), TT_LIGHT), files=None)
check("gate (h): unknown file list: needs-attention", w == "needs-attention" and bq.CI_TIER_LIGHT_NOTE in n)
w, n = gate((run(73, 0, "failure"), with_job(TT_HEAVY, "CI result", conclusion="failure")))
check("gate (j): CI result failed: needs-attention naming it and the t296 rule", w == "needs-attention" and "CI result" in n and "t296" in n)
check("gate: two-tier heavy pending: in-progress", gate((run(74, 0, "", "in_progress"), with_job(TT_HEAVY, "CI result", status="queued", conclusion="", steps=[])))[0] == "in-progress")
MODE["m"] = "plan-a"
check("gate: plan-a mode, a two-tier run on the head (the BLOOM PR that brings it): read two-tier", gate((run(75, 0), TT_LIGHT), files=["scripts/ci-tier.mjs"])[0] == "needs-attention")
MODE["m"] = "two-tier"
# full-ci PR in two-tier mode: the notes say "full (7 required, t296)"
FULLITEM[0] = True
bq.sset("g45f", "status", "done"); bq.sset("g45f", "reviewed-sha", H); bq.sset("g45f", "ci-full-sha", H); bq.sset("g45f", "ci-full-at", "any")
w, n = gate((run(76, 0, "failure"), with_job(TT_FULL, "unit (22)", conclusion="failure")), have={"full-ci"}, id="g45f")
check("gate full: unit failed: needs-attention, note says full (7 required, t296), not 8/8",
      w == "needs-attention" and "not full (7 required, t296)" in n and "8/8" not in n and "unit (22)" in n)
w, n = gate((run(77, 0), TT_HEAVY), have={"full-ci"}, id="g45f")
check("gate full: heavy run only: in-progress, note says full (7 required, t296)", w == "in-progress" and "full (7 required, t296)" in n)
check("gate full: full run: ready-to-merge", gate((run(78, 0), TT_FULL), have={"full-ci"}, id="g45f") == ("ready-to-merge", None))
bq.sset("g45l", "status", "done"); bq.sset("g45l", "reviewed-sha", H); bq.sset("g45l", "ci-full-sha", H); bq.sset("g45l", "ci-full-at", "any")
w, n = gate((run(79, 0, "failure"), with_job(LEG_FULL, "unit (22)", conclusion="failure")), have={"full-ci"}, id="g45l")
check("gate full: a legacy run read in two-tier mode keeps saying 8/8", w == "needs-attention" and "not 8/8" in n)
check("ci_full_words: no run read yet, two-tier mode", bq.ci_full_words("nobody", H, "two-tier") == "full (7 required, t296)" and bq.ci_full_words("nobody", H, "plan-a") == "8/8")
FULLITEM[0] = False
bq.ci_mode, bq.full_ci_item, bq.main_red = real_mode, real_fci, real_red

# ---- (k) mode detection ----
YML = {"t": None}
real_yml = bq.ci_main_yml; bq.ci_main_yml = lambda repo: YML["t"]
PLANA = "on:\n  pull_request:\n    types: [opened, synchronize, labeled]\n# full-ci label: plan A\n"
TWO = PLANA + "# bark-ci-tiers: v1\njobs:\n  ci-result:\n    name: CI result\n"
bq._CI_MODE_LAST.clear()
try: os.remove(bq.P("state", "ci-mode-BLOOM"))
except OSError: pass
YML["t"] = PLANA
check("(k) without the marker: plan-a", bq.ci_mode("BLOOM") == "plan-a")
YML["t"] = TWO
check("(k) with the marker: two-tier (checked before plan-a)", bq.ci_mode("BLOOM") == "two-tier")
check("(k) persisted in state/ci-mode-BLOOM", open(bq.P("state", "ci-mode-BLOOM")).read().strip() == "two-tier")
YML["t"] = None
check("(k) a failed read keeps the last mode", bq.ci_mode("BLOOM") == "two-tier")
bq._CI_MODE_LAST.clear()
check("(k) after a restart the state file gives two-tier back", bq.ci_mode("BLOOM") == "two-tier")
YML["t"] = "# bark-ci-tiers: v2\n# full-ci\n"
check("(k) another marker version is not v1: plan-a", bq.ci_mode("BLOOM") == "plan-a")
YML["t"] = "# ready-to-merge\n"
check("(k) the trunk rule still reads as before", bq.ci_mode("BLOOM") == "trunk")
# plan-a rules hold in two-tier mode: full-ci at creation and the withdraw before a push
YML["t"] = TWO
check("two-tier mode: a gate-path item gets full-ci at creation like plan-a", bq.wants_full_ci({"id": "w1", "repo": "BLOOM", "areas": ".github/workflows/ci.yml"}))
check("two-tier mode: a docs item does not", not bq.wants_full_ci({"id": "w2", "repo": "BLOOM", "areas": "docs/x/"}))
class LabelGH:
    def __init__(s): s.labels = {"full-ci", "in-progress"}; s.calls = []
    def __call__(s, cmd, **kw):
        cmd = [str(c) for c in cmd]; s.calls.append(cmd)
        if cmd[1:3] == ["pr", "view"]: return R(0, json.dumps({"state": "OPEN", "isDraft": False, "labels": [{"name": l} for l in s.labels], "headRefOid": H}))
        if cmd[1:3] == ["pr", "edit"]:
            for i, w in enumerate(cmd):
                if w == "--remove-label": s.labels.discard(cmd[i + 1])
            return R(0)
        return R(0)
bq.sset("w3", "pr", URL); lg = LabelGH(); real = bq.sh; bq.sh = lg
try: bq.ci_withdraw_before_push("w3", {"id": "w3", "repo": "BLOOM"})
finally: bq.sh = real
check("two-tier mode: full-ci withdrawn before a push, no back-to-draft (plan-a rule)", "full-ci" not in lg.labels and not any(c[1:3] == ["pr", "ready"] for c in lg.calls))
bq.sset("w4", "cleared", "T3 13 Dec: fine"); bq.sset("w4", "status", "done-blocked")
nw = bq.ci_request_block_note("w4", H, "two-tier")
check("two-tier mode: the cleared-item note gives the plan-a T3 step, worded for two-tier", "add the full-ci label by hand" in nw and "full (7 required, t296)" in nw)
bq.ci_main_yml = real_yml

# ---- (l) queue-43 empty twin and queue-44b cancelled-newer on two-tier runs ----
PASS = (run(80, 0), TT_FULL)
check("(l) queue-43: empty cancelled twin of a two-tier full run, same second: pass in both orders", both((run(81, 0, "cancelled"), TT_EMPTY), PASS) == "pass")
check("(l) queue-43: a tie of empty cancelled two-tier runs only: read as before (cancelled names)", isinstance(both((run(82, 0, "cancelled"), TT_EMPTY), (run(83, 0, "cancelled"), TT_EMPTY)), list))
check("(l) queue-43: the twin tied with a two-tier heavy run: pending, never pass", both((run(84, 0, "cancelled"), TT_EMPTY), (run(85, 0), TT_HEAVY)) == "pending")
check("(l) queue-44b: newer two-tier run cancelled with no failed job over an earlier two-tier full pass: pass", both((run(86, 600, "cancelled"), TT_CUT), PASS) == "pass")
check("(l) queue-44b: newer cancelled with a failed unit job: the failed names, never pass",
      both((run(87, 600, "cancelled"), with_job(TT_CUT, "unit (22)", conclusion="failure")), PASS) != "pass")
check("(l) queue-44b: the earlier two-tier run had a failed unit: no earlier pass, read as before",
      isinstance(both((run(88, 600, "cancelled"), TT_CUT), (run(89, 0, "failure"), with_job(TT_FULL, "unit (24)", conclusion="failure"))), list))
check("(l) queue-44b: the earlier run is a two-tier heavy run: no earlier full pass", isinstance(both((run(90, 600, "cancelled"), TT_CUT), (run(91, 0), TT_HEAVY)), list))
check("(l) queue-44b: a legacy 8/8 earlier pass under a cancelled two-tier run: pass (each run on its own layout)", both((run(92, 600, "cancelled"), TT_CUT), (run(93, 0), LEG_FULL)) == "pass")
check("(l) queue-44b ordinary: cancelled newer two-tier run over a heavy pass: pass", ordinary((run(94, 600, "cancelled"), TT_CUT), (run(95, 0), TT_HEAVY))[0] == "pass")
check("(l) queue-43 ordinary: empty cancelled twin of a light pass: pass", ordinary((run(96, 0, "cancelled"), TT_EMPTY), (run(97, 0), TT_LIGHT))[0] == "pass")
check("(l) ordinary: a lone cancelled two-tier run: its cancelled names", isinstance(ordinary((run(98, 0, "cancelled"), TT_CUT))[0], list))

# ---- (m) the runner's classifier ----
for f, want in [("docs/foo.md", True), ("README.md", True), ("CHANGELOG.md", True), ("docs/guides/deep/x.md", True),
                ("docs/audit/x.md", False), ("docs/review/x.md", False), ("docs/frontier/x.md", False), ("docs/x.json", False),
                (".github/x.md", False), ("scripts/x.md", False), ("packages/a/README.md", False), ("apps/w/README.md", False),
                ("programs/p/README.md", False), ("docs/audit/protected-changes.d/x.md", False), ("docs/protected-changes.md", False),
                ("protected-changes.md", False), ("docs/audit/protected-changes.md", False), ("docs/Audit/x.md", False),
                ("docs/x.MD", False), ("docs/x.md.txt", False), ("src/x.md", False), ("/docs/x.md", False), ("docs/../scripts/x.md", False),
                ("", False), (None, False), ("docs\\x.md", False), ("docs/a b.md", False), ("docs/caf\u00e9.md", False),
                (" docs/x.md", False), ("docs/x.md ", False), ("docs/./x.md", False), ("./docs/x.md", False), ("docs//x.md", False),
                ("docs/a_b-c.1.md", True), ("docs/" + "a/" * 2100 + "x.md", False)]:
    check(f"(m) ci_light_eligible({f!r}) is {want}", bq.ci_light_eligible(f) is want)
check("(m) the default allowlist is pinned", bq.CI_LIGHT_PATHS == ["*.md", "docs/**/*.md"])
check("(m) the exclusions are pinned", bq.CI_LIGHT_EXCLUDE == ["docs/audit/", "docs/review/", "docs/frontier/", ".github/", "scripts/", "packages/", "apps/", "programs/"])
check("(m) BLOOM HEAVY_READ_DOCS mirror pinned (ci-07 ci-tier.mjs, 13 Dec 2026)", bq.CI_LIGHT_HEAVY_READ_DOCS == [
    "docs/api-changelog.md", "docs/api-launchpad.md", "docs/bark/recon-import/combined-gate-scope.md", "docs/embed-widget.md",
    "docs/env.md", "docs/eval/", "docs/evidence/", "docs/fixtures/", "docs/frontier-todos.md", "docs/gates.md", "docs/lifecycle.md",
    "docs/oracles/", "docs/package-index.md", "docs/recon/", "docs/research/bark-map.md", "docs/routes.md",
    "docs/runbooks/alerts.md", "docs/serve.md", "docs/state-of-the-project.md"])
for f, want in [("docs/routes.md", False), ("docs/serve.md", False), ("docs/recon/x.md", False), ("docs/eval/a.md", False),
                ("docs/evidence/a/b.md", False), ("docs/env.md", False), ("docs/api-changelog.md", False),
                ("docs/research/bark-map.md", False), ("docs/research/other.md", True), ("docs/routes2.md", True),
                ("docs/reconx.md", True), ("docs/environment.md", True)]:
    check(f"(m) HEAVY_READ_DOCS: ci_light_eligible({f!r}) is {want}", bq.ci_light_eligible(f) is want)
_heavy_read_saved = list(bq.CI_LIGHT_HEAVY_READ_DOCS)
bq.CI_LIGHT_HEAVY_READ_DOCS.extend(["docs/gate-read.md", "docs/walked/"])
check("(m) a HEAVY_READ_DOCS file or folder is heavy", not bq.ci_light_eligible("docs/gate-read.md") and not bq.ci_light_eligible("docs/walked/a/b.md")
      and bq.ci_light_eligible("docs/gate-read2.md") and bq.ci_light_eligible("docs/walkedx.md"))
bq.CI_LIGHT_HEAVY_READ_DOCS[:] = _heavy_read_saved
check("(m) CI_FULL_PATHS still excluded", all(p in bq.CI_FULL_PATHS for p in [".github/", "scripts/check-*", "docs/audit/protected-changes*"]))
bq.SETTINGS["fable_paths"] = ["docs/money/"]
check("(m) a settings.fable_paths path is heavy", not bq.ci_light_eligible("docs/money/fees.md") and bq.ci_light_eligible("docs/other.md"))
bq.SETTINGS["ci_light_paths"] = ["docs/guides/*.md"]
check("(m) settings.ci_light_paths replaces the allowlist", bq.ci_light_eligible("docs/guides/a.md") and not bq.ci_light_eligible("docs/foo.md") and not bq.ci_light_eligible("README.md"))
bq.SETTINGS["ci_light_paths"] = ["docs/audit/*.md", "scripts/*"]
check("(m) ... but the exclusions still apply", not bq.ci_light_eligible("docs/audit/a.md") and not bq.ci_light_eligible("scripts/x.mjs"))
bq.SETTINGS.pop("ci_light_paths"); bq.SETTINGS.pop("fable_paths")

# ---- pr_renamed_from: the old paths from the full gh pr diff, at the reviewed head ----
DIFF = ("diff --git a/scripts/check-foo.mjs b/docs/foo.md\nsimilarity index 90%\nrename from scripts/check-foo.mjs\nrename to docs/foo.md\n"
        "--- a/scripts/check-foo.mjs\n+++ b/docs/foo.md\n@@ -1 +1 @@\n-rename from not/a/header.md\n+x\n"
        "diff --git a/docs/a.md b/docs/a.md\n--- a/docs/a.md\n+++ b/docs/a.md\n@@ -1 +1 @@\n-a\n+b\n")
class DiffGH:
    def __init__(s, diff_rc=0, head=H): s.diff_rc, s.head, s.calls = diff_rc, head, []
    def __call__(s, cmd, **kw):
        cmd = [str(c) for c in cmd]; s.calls.append(cmd)
        if cmd[1:3] == ["pr", "diff"]: return R(s.diff_rc, DIFF if s.diff_rc == 0 else "", "" if s.diff_rc == 0 else "HTTP 502")
        if cmd[1:3] == ["pr", "view"]: return R(0, json.dumps({"state": "OPEN", "isDraft": False, "labels": [], "headRefOid": s.head}))
        return R(1, "", "unexpected gh call")
def renamed(gh, url=URL, head=H):
    real, dry = bq.sh, bq.DRY; bq.sh, bq.DRY = gh, False; bq._pr_renames_cache.clear()
    try: return real_renamed_from(url, head)
    finally: bq.sh, bq.DRY = real, dry
g = DiffGH()
check("pr_renamed_from: the rename from header only (not a body line)", renamed(g) == ["scripts/check-foo.mjs"])
check("pr_renamed_from: reads the full diff, never --name-only", any(c[1:3] == ["pr", "diff"] and "--name-only" not in c for c in g.calls))
check("pr_renamed_from: gh error: None", renamed(DiffGH(diff_rc=1)) is None)
check("pr_renamed_from: GitHub not at the head after the read: None", renamed(DiffGH(head="f" * 40)) is None)
check("pr_renamed_from: no head: None", renamed(DiffGH(), head="") is None)
check("pr_renamed_from: dry run: []", real_renamed_from(URL, H) == [])

# ---- status: bqueue ci-load counts a two-tier full run as full ----
now = T0 + datetime.timedelta(hours=1)
runs = [dict(run(100, 0), headBranch="queue/x", headSha=H), dict(run(101, 10), headBranch="queue/x", headSha=H), dict(run(102, 20), headBranch="queue/x", headSha=H)]
prs = [{"number": 180, "headRefName": "queue/x", "headRefOid": H, "state": "MERGED", "mergedAt": at(30), "labels": [{"name": "full-ci"}]}]
rep = bq.ci_load_report(runs, prs, {"100": TT_FULL, "101": TT_LIGHT, "102": TT_HEAVY}, now, 6)
check("status: a two-tier full run counts as full; light and heavy runs do not", "#180 (full-ci): 1 full of 3 CI run(s); 1 on the merged head" in rep)
rep = bq.ci_load_report(runs[:1], prs, {"100": [j for j in TT_FULL if not j["name"].endswith("(24)")] }, now, 6)
check("status: a two-tier run without the (24) legs is not full", "#180 (full-ci): 0 full of 1 CI run(s)" in rep)

shutil.rmtree(home, ignore_errors=True)
if fails:
    print("FAIL:", *fails, sep="\n  "); sys.exit(1)
print("test_ci_two_tier: all probes pass")
