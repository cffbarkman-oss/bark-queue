"""queue-30-ci-load-policy (T3 t239, t240, t247, t248; 12 Dec 2026). Run: python3 -I tests/test_ci_policy.py

A scratch BQ_HOME with a BLOOM repo row; every gh call goes to a fake gh (FakeGH) that records it and keeps the PR's labels and
draft state; git runs for real in throwaway repos. Probes:
 (1) full CI is requested only when every review is clean on the exact PR head and no fix round is pending, once per head
     (state/<id>/ci-full-sha); manual mode writes state/<id>/ci-full-needed and one log line, and never dispatches;
 (2) trunk mode: the ready-to-merge step is the request (out of draft only, never the label on a draft: one full run, t252 H1),
     never back to draft at a requested head, and the request is withdrawn before the runner pushes a new head; plan A (t247): a
     money or protected PR gets full-ci once per head and needs 8/8, an ordinary PR needs build (22) + gates (22); the full-ci
     label is in the table; t252 M1, with the real ci_unexpected_failures: 8/8 is read only from the run the request started
     (created after it, jobs that really ran), never from the light-run answer cached before it nor from the light run's idle
     legs that report success under the real names;
 (3) failed jobs are re-run only for a run on the current PR head, at most once per run, never for a superseded head;
 (4) a fix round batches every finding of every reviewer in one prompt; a push that only merges main waits while a full run is in
     progress on the head, unless the PR is DIRTY;
 (5) the runner never cancels or dispatches a workflow run: sh() refuses it without running gh; queue-30e: the one exception
     is sh(..., ci_dispatch=True) with exactly `gh workflow run ci.yml -R <slug> --ref <PR branch>`, never a trunk;
 (30e) a plan-A full-ci PR whose head ci.yml has no "labeled" trigger: the runner dispatches ci.yml once per head after the label
     time unless a run exists; never twice, never on main or a fork, never without workflow_dispatch (the note asks T3: merge
     main into the branch); a failed dispatch is not retried; the dispatched run is read at 8/8 by the unchanged
     ci_full_run_state; the #20 review lows L1, L2, L3, L5 and L6;
 (6) bqueue ci-load: runs per hour, queued / in progress, duplicates, superseded heads, average queue wait, full-ci per merged PR,
     --write, and no gh api;
 (t248) MAIN-RED: no ready-to-merge and no full-ci request while it exists, one log line per hour, the report with the failing
     runs and the changed files, a P0 line at the top of STATUS.md, and the label comes back by itself."""
import os, sys, tempfile, importlib.util, json, shutil, subprocess, time, datetime, types, glob
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqcipol-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
json.dump({}, open(os.path.join(home, "settings.json"), "w"))
bloom = os.path.join(home, "bloom-checkout")
json.dump({"BLOOM": {"path": bloom, "slug": "o/BLOOM", "trunk": "main", "check": "true"},
           "r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}}, open(os.path.join(home, "repos.json"), "w"))
open(os.path.join(home, "prompts", "p.md"), "w").write("Do the thing.\n")
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0")
for k in ("BQ_FIXTURE_PRS", "BQ_DRY_LEAK", "BQ_POLL"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
fails = []
def check(name, cond):
    if not cond: fails.append(name)
def g(d, *a):
    return subprocess.run(["git", "-C", d] + list(a), capture_output=True, text=True, check=True).stdout.strip()
def runlog():
    try: return open(bq.P("logs", "runner.log")).read()
    except OSError: return ""

H1, H2 = "a" * 40, "b" * 40
URL = "https://github.com/o/BLOOM/pull/7"
class R:
    def __init__(s, rc, out="", err=""): s.returncode, s.stdout, s.stderr = rc, out, err
class FakeGH:
    """gh for one PR: labels and draft state change with `gh pr edit` / `gh pr ready`; checks, run heads and runs are set per probe."""
    def __init__(s, head=H1, labels=(), draft=True, checks=(), merge_state="CLEAN"):
        s.head, s.labels, s.draft, s.checks, s.merge_state = head, set(labels), draft, list(checks), merge_state
        s.calls, s.run_heads, s.runs, s.files, s.run_jobs = [], {}, [], [], {}
        s.branch, s.cross, s.dispatch_rc, s.dispatched, s.view_timeout = "queue/the-branch", False, 0, [], False
    def __call__(s, cmd, cwd=None, env=None, timeout=300, input=None, ci_dispatch=False):
        cmd = [str(c) for c in cmd]
        if cmd[0] != "gh": return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout, input=input)
        s.calls.append(cmd); a = cmd[1:3]
        if a == ["workflow", "run"]:   # queue-30e: the real sh() decides with gh_dispatch_ok; the fake records what was sent and how
            s.dispatched.append((cmd, ci_dispatch, bq.gh_dispatch_ok(cmd)))
            return R(s.dispatch_rc, "", "" if s.dispatch_rc == 0 else "HTTP 422: Workflow does not have 'workflow_dispatch' trigger")
        if a == ["pr", "view"] and s.view_timeout and ("headRefName" in " ".join(cmd)): raise subprocess.TimeoutExpired(cmd, timeout)
        if a == ["pr", "view"] and ".headRefName" in cmd: return R(0, s.branch + "\n")
        if a == ["pr", "view"]:
            return R(0, json.dumps({"state": "OPEN", "isDraft": s.draft, "labels": [{"name": l} for l in sorted(s.labels)],
                                    "headRefOid": s.head, "mergeStateStatus": s.merge_state, "headRefName": s.branch, "isCrossRepository": s.cross}))
        if a == ["pr", "edit"]:
            for i, w in enumerate(cmd):
                if w == "--add-label": s.labels.add(cmd[i + 1])
                if w == "--remove-label": s.labels.discard(cmd[i + 1])
            return R(0)
        if a == ["pr", "ready"]: s.draft = "--undo" in cmd; return R(0)
        if a == ["pr", "checks"]:
            rc = 8 if any(c.get("bucket") in ("pending", "fail", "cancel") for c in s.checks) else 0
            return R(rc, json.dumps(s.checks))
        if a == ["run", "view"]: return R(0, json.dumps({"headSha": s.run_heads.get(cmd[3], ""), "status": "completed", "jobs": s.run_jobs.get(cmd[3], [])}))
        if a == ["run", "list"]: return R(0, json.dumps(s.runs))
        if a == ["pr", "diff"]: return R(0, "\n".join(s.files))
        return R(0)
    def kinds(s):
        return [" ".join(c[1:3]) + (" --undo" if "--undo" in c else "") + "".join(f" {c[i]} {c[i+1]}" for i, w in enumerate(c) if w in ("--add-label", "--remove-label")) for c in s.calls]
def it(id, areas="docs/x/", repo="BLOOM"):
    return {"id": id, "repo": repo, "base": "@trunk", "model": "opus", "prompt_file": "p.md", "areas": areas, "depends": "-",
            "commit_subject": "docs(<id>): <summary>", "title": "t", "adopt": "-", "kind": "code", "_line": 1}
ITEMS = []
YML = {"ci": ""}
MONEY = [False]
CI = [[]]
_real = {k: getattr(bq, k) for k in ("sh", "parse_tsv", "money_item", "pr_changed_files", "ci_unexpected_failures", "m10_seat_on", "ci_main_yml")}
bq.parse_tsv = lambda f: list(ITEMS)
bq.money_item = lambda id, areas=None, head=None: MONEY[0]
bq.pr_changed_files = lambda id, head=None: []
bq.ci_unexpected_failures = lambda id, url, head, labels=None: CI[0]
bq.m10_seat_on = lambda: False
bq.ci_main_yml = lambda repo: YML["ci"]
bq.DRY = False
TRUNK_YML = "on:\n  pull_request:\n    types: [opened, synchronize, reopened, ready_for_review, labeled]\n# ready-to-merge trunk mode\n"
PLANA_YML = TRUNK_YML.replace("ready-to-merge", "full-ci")
def fresh(id, *, reviewed=H1, status="done", areas="docs/x/", fix_pending=False):
    shutil.rmtree(bq.P("state", id), ignore_errors=True)
    bq.sset(id, "pr", URL); bq.sset(id, "status", status)
    if reviewed: bq.sset(id, "reviewed-sha", reviewed)
    if fix_pending: open(bq.P("state", id, "fix-pending.json"), "w").write("{}")
    ITEMS[:] = [it(id, areas)]
def sync(id, gh):
    bq.sh = gh
    try: return bq.sync_merge_label(id)
    finally: bq.sh = _real["sh"]
def ck(name, bucket, wf="CI"): return {"name": name, "bucket": bucket, "workflow": wf, "link": "", "state": ""}
LIGHT_PASS = [ck(n, "pass") for n in bq.CI_FULL_JOBS]   # BLOOM: a light run's six idle legs skip every step and report success
FULL_PASS = [ck(n, "pass") for n in bq.CI_FULL_JOBS]
def at(sec): return (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=sec)).strftime("%Y-%m-%dT%H:%M:%SZ")
RAN = [{"name": "Set up job", "conclusion": "success"}, {"name": "Run", "conclusion": "success"}, {"name": "Complete job", "conclusion": "success"}]
IDLE = [{"name": "Set up job", "conclusion": "success"}, {"name": "Run", "conclusion": "skipped"}, {"name": "Complete job", "conclusion": "success"}]
def job(n, concl="success", status="completed", ran=True):
    return {"name": n, "status": status, "conclusion": concl if status == "completed" else "", "steps": RAN if ran else IDLE}
LIGHT_JOBS = [job(n, ran=n in bq.CI_LIGHT_JOBS) for n in bq.CI_FULL_JOBS]
FULL_JOBS = [job(n) for n in bq.CI_FULL_JOBS]
def run(rid, created, status="completed", concl="success", head=H1):
    return {"databaseId": rid, "createdAt": at(created), "status": status, "conclusion": concl, "workflowName": "CI", "headSha": head, "event": "pull_request"}
def runs_on(gh, *pairs): gh.runs = [r for r, _ in pairs]; gh.run_jobs = {str(r["databaseId"]): j for r, j in pairs}; return gh
LIGHT_RUN = (run(101, -3600), LIGHT_JOBS)   # the push of the head, long before any request
LABEL_ONLY = (run(109, 30, concl="skipped"), [{"name": n, "status": "completed", "conclusion": "skipped", "steps": []} for n in ("build", "unit", "system", "gates")])

# ---- (1) request only when clean on the exact head, no fix pending; once per head; manual mode: ci-full-needed, no dispatch ----
YML["ci"] = ""   # main's ci.yml has neither rule: manual
fresh("p1", reviewed=H2)   # the reviews saw another commit
gh = FakeGH(); sync("p1", gh)
check("1 unreviewed head: no request", bq.sget("p1", "ci-full-sha") is None and bq.sget("p1", "ci-full-needed") is None)
fresh("p1", fix_pending=True)
gh = FakeGH(); sync("p1", gh)
check("1 fix round pending: no request", bq.sget("p1", "ci-full-needed") is None)
fresh("p1", status="fix-1")
gh = FakeGH(); sync("p1", gh)
check("1 item not done: no request", bq.sget("p1", "ci-full-needed") is None)
fresh("p1")
n0 = runlog().count("full CI needed on")
gh = FakeGH(); w = sync("p1", gh)
check("1 manual: ci-full-needed holds the head", bq.sget("p1", "ci-full-needed") == H1 and bq.sget("p1", "ci-full-sha") == H1)
check("1 manual: one log line for T3", runlog().count("full CI needed on") == n0 + 1)
check("1 manual: label still decided by the usual CI read", w == "ready-to-merge")
os.remove(bq.P("state", "p1", "ci-full-needed"))
gh2 = FakeGH(labels=gh.labels, draft=gh.draft); sync("p1", gh2)
check("1 manual: never twice for the same head", not os.path.exists(bq.P("state", "p1", "ci-full-needed")) and runlog().count("full CI needed on") == n0 + 1)
check("1 manual: no workflow dispatch", not any(c[1:3] == ["workflow", "run"] for c in gh.calls + gh2.calls))
gh3 = FakeGH(head=H2); bq.sset("p1", "reviewed-sha", H2); bq.sdel("p1", "ready-sha"); sync("p1", gh3)
check("1 manual: a new reviewed head gets its own request", bq.sget("p1", "ci-full-needed") == H2)

# ---- (2a) trunk mode: the ready-to-merge step is the request; t252 H1 order and M1 full-run read (real ci_unexpected_failures) ----
YML["ci"] = TRUNK_YML
bq.ci_unexpected_failures = _real["ci_unexpected_failures"]
fresh("p2")
gh = runs_on(FakeGH(draft=True, checks=LIGHT_PASS), LIGHT_RUN); w = sync("p2", gh)
k = gh.kinds()
check("2 trunk: out of draft is the request", "pr ready" in k and not gh.draft and bq.sget("p2", "ci-full-sha") == H1 and bq.sget("p2", "ci-full-at"))
check("2 trunk H1: gh pr ready before any label edit, ready-to-merge never added to a draft",
      k.index("pr ready") < next(i for i, x in enumerate(k) if x.startswith("pr edit")) and not any("--add-label ready-to-merge" in x for x in k))
check("2 trunk M1: the light run's green is not the label (in-progress until the full run is 8/8)",
      w == "in-progress" and "in-progress" in gh.labels and "ready-to-merge" not in gh.labels)
check("2 trunk M1: the light-run answer was cached before the request (the trap)", bq.sget("p2", f"ci-{H1[:12]}") == "")
gh2 = runs_on(FakeGH(labels=gh.labels, draft=False, checks=LIGHT_PASS), LIGHT_RUN); w = sync("p2", gh2)
check("2 trunk M1: before the full run exists, the light run's 8 'pass' checks do not count", w == "in-progress")
check("2 trunk: never back to draft at a requested head", not any("--undo" in c for c in gh2.calls) and not gh2.draft)
gh3 = runs_on(FakeGH(labels=gh2.labels, draft=False, checks=LIGHT_PASS),
              LIGHT_RUN, (run(102, 0, status="in_progress", concl=""), [job(n, status="in_progress") for n in bq.CI_FULL_JOBS])); w = sync("p2", gh3)
check("2 trunk M1: pending full run holds the label", w == "in-progress" and "ready-to-merge" not in gh3.labels)
gh4 = runs_on(FakeGH(labels=gh3.labels, draft=False, checks=LIGHT_PASS),
              LIGHT_RUN, (run(102, 0, concl="failure"), FULL_JOBS[:-1] + [job("gates (24)", "failure")])); w = sync("p2", gh4)
check("2 trunk M1: red full run needs attention, still out of draft", w == "needs-attention" and "gates (24)" in (bq.sget("p2", "note") or "")
      and not any("--undo" in c for c in gh4.calls) and "ready-to-merge" not in gh4.labels)
gh5 = runs_on(FakeGH(labels=gh4.labels, draft=False, checks=LIGHT_PASS + FULL_PASS), LIGHT_RUN, (run(102, 0), FULL_JOBS), LABEL_ONLY); w = sync("p2", gh5)
check("2 trunk: 8/8 from the requested run: ready-to-merge, without a new request", w == "ready-to-merge" and not any(c[1:3] == ["pr", "ready"] for c in gh5.calls))
check("2 trunk M1: CI re-read after the request, not the cached light answer", any(c[1:3] == ["pr", "checks"] for c in gh5.calls))
check("2 trunk: the hold note goes once it is ready", "8/8" not in (bq.sget("p2", "note") or ""))
fresh("p2c")
gh = runs_on(FakeGH(draft=True, checks=LIGHT_PASS), LIGHT_RUN); sync("p2c", gh)
gh2 = runs_on(FakeGH(labels=gh.labels, draft=False, checks=LIGHT_PASS), LIGHT_RUN, (run(103, 0), LIGHT_JOBS)); w = sync("p2c", gh2)
check("2 trunk M1: a run after the request whose six legs skip every step is not 8/8", w == "in-progress")
fresh("p2d")
gh = runs_on(FakeGH(draft=False, checks=LIGHT_PASS), (run(104, -3600), FULL_JOBS)); w = sync("p2d", gh)
check("2 trunk: a head out of draft already: no gh pr ready, its full run counts", w == "in-progress"
      and not any(c[1:3] == ["pr", "ready"] for c in gh.calls) and bq.sget("p2d", "ci-full-at") == "any")
gh2 = runs_on(FakeGH(labels=gh.labels, draft=False, checks=FULL_PASS), (run(104, -3600), FULL_JOBS)); w = sync("p2d", gh2)
check("2 trunk: ... and goes ready-to-merge at 8/8", w == "ready-to-merge")
bq.ci_unexpected_failures = lambda id, url, head, labels=None: CI[0]
fresh("p2b", reviewed=H2); bq.sset("p2b", "owner-approved", "owner 2026-12-12 t999: merge")
gh = FakeGH(); w = sync("p2b", gh)
check("2 trunk: owner approval without a clean review on the head: no request", w == "in-progress" and bq.sget("p2b", "ci-full-sha") is None and gh.draft)
nb = bq.sget("p2b", "note") or ""
check("2 trunk fix1: the note names the approval and the real reason, plus the T3 step of trunk mode",
      nb.startswith("owner-approved (kept)") and "saw bbbbbbbb, not the PR head aaaaaaaa" in nb and "state/p2b/ci-full-at" in nb and "out of draft" in nb)
bq.sdel("p2b", "owner-approved")
# withdraw before a runner push: trunk -> back to draft and ready-to-merge removed
gh = FakeGH(labels={"ready-to-merge"}, draft=False); bq.sh = gh
bq.ci_withdraw_before_push("p2", it("p2")); bq.sh = _real["sh"]
check("2 trunk: request withdrawn before a push", "ready-to-merge" not in gh.labels and gh.draft)
# fix1: requested at this head, back in draft (the push after the withdraw failed, or drafted by hand), 8/8 done: the runner
# neither takes it out of draft again nor adds ready-to-merge to the draft (either starts a second full run); T3 decides
ITEMS[:] = [it("p2")]
gh = runs_on(FakeGH(labels=gh.labels, draft=True, checks=FULL_PASS), LIGHT_RUN, (run(102, 0), FULL_JOBS)); w = sync("p2", gh)
check("2 trunk fix1: back in draft at a requested head: no second gh pr ready, no ready-to-merge on the draft",
      w == "in-progress" and not any(c[1:3] == ["pr", "ready"] for c in gh.calls) and "ready-to-merge" not in gh.labels and gh.draft)
check("2 trunk fix1: ... with a note for T3", "T3: take it out of draft by hand" in (bq.sget("p2", "note") or ""))
gh2 = runs_on(FakeGH(labels=gh.labels, draft=False, checks=FULL_PASS), LIGHT_RUN, (run(102, 0), FULL_JOBS), (run(108, 20), FULL_JOBS)); w = sync("p2", gh2)
check("2 trunk fix1: once T3 took it out of draft, ready-to-merge at 8/8 of the newest run, and the hold note goes",
      w == "ready-to-merge" and not any(c[1:3] == ["pr", "ready"] for c in gh2.calls) and "out of draft by hand" not in (bq.sget("p2", "note") or ""))
# fix1 (round-2 blocking 1): an unreadable ci.yml never downgrades the mode; a requested PR never goes green on the light run
fresh("p2u")
gh = runs_on(FakeGH(draft=True, checks=LIGHT_PASS), LIGHT_RUN); sync("p2u", gh)
check("2 fix1: trunk request made first", bq.ci_runner_requested("p2u", H1) and not gh.draft)
check("2 fix1: the mode read is kept in state/ci-mode-BLOOM", open(bq.P("state", "ci-mode-BLOOM")).read().strip() == "trunk")
YML["ci"] = None   # main's ci.yml unreadable from now on (fetch and git show both failed)
gh2 = runs_on(FakeGH(labels=gh.labels, draft=False, checks=LIGHT_PASS), LIGHT_RUN); w = sync("p2u", gh2)
check("2 fix1: ci.yml unreadable after a trunk request: the last mode holds, light run is not ready-to-merge",
      bq.ci_mode("BLOOM") == "trunk" and w == "in-progress" and "ready-to-merge" not in gh2.labels)
bq._CI_MODE_LAST.clear()   # a runner restart: the mode comes back from state/ci-mode-BLOOM
check("2 fix1: after a restart the last mode comes from the state file", bq.ci_mode("BLOOM") == "trunk")
bq._CI_MODE_LAST.clear(); os.remove(bq.P("state", "ci-mode-BLOOM"))
check("2 fix1: never readable: the mode is unknown, not manual", bq.ci_mode("BLOOM") == "unknown")
gh3 = runs_on(FakeGH(labels=gh2.labels, draft=False, checks=LIGHT_PASS), LIGHT_RUN); w = sync("p2u", gh3)
check("2 fix1: unknown mode with a runner request: held in-progress, never ready-to-merge from the light run",
      w == "in-progress" and "ready-to-merge" not in gh3.labels and "unknown" in (bq.sget("p2u", "note") or "")
      and not any(c[1:3] == ["pr", "ready"] for c in gh3.calls))
gh4 = FakeGH(labels={"ready-to-merge", "full-ci"}, draft=False); bq.sh = gh4
bq.ci_withdraw_before_push("p2u", it("p2u")); bq.sh = _real["sh"]
check("2 fix1: unknown mode with a request on record: withdrawn both ways before a push", not ({"ready-to-merge", "full-ci"} & gh4.labels) and gh4.draft)
fresh("p2v")
gh5 = FakeGH(draft=False, checks=LIGHT_PASS); w = sync("p2v", gh5)
check("2 fix1: unknown mode without a runner request: no request made, the usual CI read decides",
      w == "ready-to-merge" and bq.sget("p2v", "ci-full-sha") is None and "full-ci" not in gh5.labels)
YML["ci"] = TRUNK_YML
check("2 fix1: readable again: the mode follows ci.yml", bq.ci_mode("BLOOM") == "trunk")
# the real ci_main_yml: a fetch that fails still reads the local origin/<trunk>; a failed read is not cached
zrepo = tempfile.mkdtemp(prefix="bqcipol-yml-")
for a in (["init", "-q", "-b", "main"], ["config", "user.email", "q@x"], ["config", "user.name", "q"]): g(zrepo, *a)
os.makedirs(os.path.join(zrepo, ".github", "workflows")); open(os.path.join(zrepo, ".github", "workflows", "ci.yml"), "w").write("# full-ci plan a\n")
g(zrepo, "add", "."); g(zrepo, "commit", "-q", "-m", "ci"); g(zrepo, "update-ref", "refs/remotes/origin/main", "HEAD")
def slow_fetch(cmd, cwd=None, env=None, timeout=300, input=None):
    if "fetch" in cmd: raise subprocess.TimeoutExpired(cmd, timeout)
    return _real["sh"](cmd, cwd=cwd, env=env, timeout=timeout, input=input)
bq.REPOS["Z"] = {"path": zrepo, "slug": "o/Z", "trunk": "main", "check": "true"}; bq.sh = slow_fetch
try:
    check("2 fix1: fetch timeout: git show of the local ref still reads ci.yml", "full-ci" in (_real["ci_main_yml"]("Z") or ""))
    bq._CI_YML.pop("Z", None); bq.REPOS["Z"]["trunk"] = "nosuch"
    check("2 fix1: unreadable ci.yml returns None and is not cached", _real["ci_main_yml"]("Z") is None and "Z" not in bq._CI_YML)
    bq.REPOS["Z"]["trunk"] = "main"
    check("2 fix1: a failed read is not cached: the next call reads again", "full-ci" in (_real["ci_main_yml"]("Z") or ""))
finally: bq.sh = _real["sh"]; bq.REPOS.pop("Z", None); bq._CI_YML.pop("Z", None); shutil.rmtree(zrepo, ignore_errors=True)
# fix round 2: a manual-mode record (ci-full-needed, no runner request) is not a trunk-mode request once the patch lands
YML["ci"] = ""
fresh("p2e")
gh = FakeGH(draft=False, checks=LIGHT_PASS); w = sync("p2e", gh)
check("2 manual -> trunk: the manual record first", bq.sget("p2e", "ci-full-needed") == H1 and bq.sget("p2e", "ci-full-at") is None and w == "ready-to-merge")
YML["ci"] = TRUNK_YML
gh2 = runs_on(FakeGH(labels=gh.labels, draft=False, checks=LIGHT_PASS), (run(104, -3600), FULL_JOBS)); w = sync("p2e", gh2)
check("2 manual -> trunk at the same head: the runner's request is made (ci-full-at), not taken as done",
      w == "in-progress" and bq.sget("p2e", "ci-full-at") == "any" and bq.sget("p2e", "ci-full-needed") is None
      and "p2e: full CI requested" in runlog())
gh3 = runs_on(FakeGH(labels=gh2.labels, draft=False, checks=FULL_PASS), (run(104, -3600), FULL_JOBS)); w = sync("p2e", gh3)
check("2 manual -> trunk: ... and ready-to-merge at 8/8", w == "ready-to-merge")

# ---- (2b) plan A: full-ci for money / protected PRs, light jobs for the rest ----
YML["ci"] = PLANA_YML
fresh("p3")   # ordinary docs PR. queue-45: the read first looks at the newest CI run on the head (a legacy light run here, no CI
# result job), then reads build (22) + gates (22) from gh pr checks exactly as before
gh = runs_on(FakeGH(checks=[ck("build (22)", "pass"), ck("gates (22)", "pending")]), LIGHT_RUN); w = sync("p3", gh)
check("2 plan A ordinary: waits for gates (22)", w == "in-progress" and "full-ci" not in gh.labels)
gh = runs_on(FakeGH(checks=LIGHT_PASS), LIGHT_RUN); w = sync("p3", gh)
check("2 plan A ordinary: build (22) + gates (22) green is enough, no full-ci", w == "ready-to-merge" and "full-ci" not in gh.labels and bq.sget("p3", "ci-full-sha") is None)
gh = runs_on(FakeGH(checks=[ck("build (22)", "pass"), ck("gates (22)", "fail")]), LIGHT_RUN); w = sync("p3", gh)
check("2 plan A ordinary: red gates (22) needs attention", w == "needs-attention")
gh = FakeGH(checks=LIGHT_PASS); w = sync("p3", gh)
check("2 plan A ordinary queue-45: no CI run on the head at all: in-progress (fail closed), even with passing checks", w == "in-progress")
fresh("p4"); MONEY[0] = True
gh = runs_on(FakeGH(checks=LIGHT_PASS), LIGHT_RUN); w = sync("p4", gh)
check("2 plan A money: full-ci added once the reviews are clean", "full-ci" in gh.labels and bq.sget("p4", "ci-full-sha") == H1
      and bq.sget("p4", "ci-full-at") and w == "in-progress")
adds = sum(1 for c in gh.calls if "--add-label" in c and c[c.index("--add-label") + 1] == "full-ci")
gh2 = runs_on(FakeGH(labels=gh.labels, checks=LIGHT_PASS), LIGHT_RUN); w = sync("p4", gh2)
check("2 plan A money: not added twice", adds == 1 and not any("full-ci" in c and "--add-label" in c for c in gh2.calls))
check("2 plan A money M1: label added, full run not there yet: the light run's 8 'pass' do not count", w == "in-progress")
gh2b = runs_on(FakeGH(labels=gh.labels, checks=LIGHT_PASS), LIGHT_RUN, (run(201, 0), LIGHT_JOBS)); w = sync("p4", gh2b)
check("2 plan A money M1: idle legs (every step skipped) are not passes", w == "in-progress")
gh2c = runs_on(FakeGH(labels=gh.labels, checks=LIGHT_PASS + FULL_PASS), LIGHT_RUN, (run(199, -1800), FULL_JOBS)); w = sync("p4", gh2c)
check("2 plan A money M1: a run created before the request does not count, even 8/8", w == "in-progress")
gh3 = runs_on(FakeGH(labels=gh.labels, checks=LIGHT_PASS), LIGHT_RUN,
              (run(201, 0, status="in_progress", concl=""), FULL_JOBS[:-1] + [job("gates (24)", status="in_progress")])); w = sync("p4", gh3)
check("2 plan A money: 7/8 is not ready", w == "in-progress")
gh4 = runs_on(FakeGH(labels=gh.labels, checks=LIGHT_PASS), LIGHT_RUN, (run(201, 0, concl="failure"), FULL_JOBS[:-1] + [job("gates (24)", "failure")])); w = sync("p4", gh4)
check("2 plan A money: a red job of the 8 needs attention", w == "needs-attention")
gh5 = runs_on(FakeGH(labels=gh.labels, checks=LIGHT_PASS + FULL_PASS), LIGHT_RUN, (run(201, 0), FULL_JOBS), LABEL_ONLY); w = sync("p4", gh5)
check("2 plan A money: 8/8 from the requested run goes ready-to-merge (a later label-only run is ignored)", w == "ready-to-merge")
check("2 plan A money: the hold note goes once it is ready", "8/8" not in (bq.sget("p4", "note") or ""))
fresh("p4g")   # full-ci kept from an earlier head (a push by someone else): no new request; the newest run whose jobs ran counts
gh = runs_on(FakeGH(labels={"full-ci"}, checks=LIGHT_PASS), LIGHT_RUN); w = sync("p4g", gh)
check("2 plan A money: label from an earlier head, only a light run: not 8/8", w == "in-progress" and bq.sget("p4g", "ci-full-at") == "any"
      and not any("--add-label" in c and "full-ci" in c for c in gh.calls))
gh = runs_on(FakeGH(labels={"full-ci"}, checks=LIGHT_PASS + FULL_PASS), LIGHT_RUN, (run(205, -60), FULL_JOBS)); w = sync("p4g", gh)
check("2 plan A money: label from an earlier head, its full run 8/8: ready-to-merge", w == "ready-to-merge")
# fix round 2: manual -> plan A at the same head: the manual record is no full-ci request; the label is added, no false note
YML["ci"] = ""
fresh("p4h")
gh = runs_on(FakeGH(checks=LIGHT_PASS), LIGHT_RUN); w = sync("p4h", gh)
check("2 manual -> plan A: the manual record first", bq.sget("p4h", "ci-full-needed") == H1 and bq.sget("p4h", "ci-full-sha") == H1 and w == "ready-to-merge")
YML["ci"] = PLANA_YML
gh2 = runs_on(FakeGH(labels=gh.labels, draft=gh.draft, checks=LIGHT_PASS), LIGHT_RUN); w = sync("p4h", gh2)
check("2 manual -> plan A at the same head: full-ci is added once",
      "full-ci" in gh2.labels and bq.sget("p4h", "ci-full-at") and bq.sget("p4h", "ci-full-needed") is None and w == "in-progress")
check("2 manual -> plan A: no false 'requested once, label gone' note", "label is gone" not in (bq.sget("p4h", "note") or ""))
gh3 = runs_on(FakeGH(labels=gh2.labels, checks=LIGHT_PASS + FULL_PASS), LIGHT_RUN, (run(206, 0), FULL_JOBS)); w = sync("p4h", gh3)
check("2 manual -> plan A: ... and ready-to-merge at 8/8 without a second label", w == "ready-to-merge"
      and not any("--add-label" in c and "full-ci" in c for c in gh3.calls))
fresh("p4b", fix_pending=True)
gh = FakeGH(checks=LIGHT_PASS); w = sync("p4b", gh)
check("2 plan A money: no full-ci while a fix round is pending", "full-ci" not in gh.labels and w == "in-progress")
check("2 plan A fix1: the note says a fix round is pending", "a fix round is pending" in (bq.sget("p4b", "note") or ""))
fresh("p4k", status="done-blocked"); bq.sset("p4k", "cleared", "T3 12 Dec: fine")
gh = FakeGH(checks=LIGHT_PASS); w = sync("p4k", gh)
nk = bq.sget("p4k", "note") or ""
check("2 plan A fix1: cleared item: held, the note says cleared and gives the plan-A T3 step",
      w == "in-progress" and "full-ci" not in gh.labels and nk.startswith("cleared by T3 (kept)") and "add the full-ci label by hand" in nk)
fresh("p4c"); CI[0] = None
gh = FakeGH(checks=[ck("build (22)", "pending")]); w = sync("p4c", gh)
check("2 plan A money: no full-ci while the light run is still going (t239)", "full-ci" not in gh.labels and w == "in-progress")
CI[0] = []; MONEY[0] = False
fresh("p4d", areas="docs/audit/protected-changes.md")
gh = FakeGH(checks=LIGHT_PASS); sync("p4d", gh)
check("2 plan A protected-changes area gets full-ci", "full-ci" in gh.labels)
bq.SETTINGS["fable_paths"] = ["packages/matching/"]
fresh("p4e", areas="packages/matching/src/")
gh = FakeGH(checks=LIGHT_PASS); sync("p4e", gh)
check("2 plan A settings.fable_paths gets full-ci", "full-ci" in gh.labels)
bq.SETTINGS.pop("fable_paths")
gh = FakeGH(labels={"full-ci"}); bq.sh = gh; bq.ci_withdraw_before_push("p4", it("p4")); bq.sh = _real["sh"]
check("2 plan A: full-ci removed before a runner push", "full-ci" not in gh.labels)
gh = FakeGH(); bq.sh = gh; bq.ensure_merge_labels(); bq.sh = _real["sh"]
fc = [c for c in gh.calls if c[1:4] == ["label", "create", "full-ci"]]
check("2 full-ci in the label table (5319E7, its description)", fc and "5319E7" in fc[0] and bq.CI_LABELS["full-ci"][1] in fc[0])
check("2 full-ci is not a status label (never removed as one)", "full-ci" not in bq.MERGE_LABELS)
fresh("p4f"); ITEMS[:] = [it("p4f", repo="r")]
gh = FakeGH(checks=[ck("build (22)", "pending")]); w = sync("p4f", gh)
check("2 other repos keep the old rule", w == "ready-to-merge" and "full-ci" not in gh.labels)

# ---- (3) reruns: current head only, once per run, never a superseded head ----
bq.ci_unexpected_failures = _real["ci_unexpected_failures"]
def twin(rfail): return [{"name": "g", "bucket": "fail", "link": f"https://github.com/o/BLOOM/actions/runs/{rfail}/job/1", "state": "FAILURE"},
                         {"name": "g", "bucket": "pass", "link": "https://github.com/o/BLOOM/actions/runs/99/job/2", "state": "SUCCESS"}]
shutil.rmtree(bq.P("state", "p5"), ignore_errors=True)
gh = FakeGH(checks=twin(5)); gh.run_heads = {"5": H1}; bq.sh = gh
r1 = bq.ci_unexpected_failures("p5", URL, H1)
reruns = [c for c in gh.calls if c[1:3] == ["run", "rerun"]]
check("3 failed run on the current head is re-run with --failed", r1 is None and len(reruns) == 1 and reruns[0][3] == "5" and "--failed" in reruns[0])
gh.calls.clear(); bq.ci_unexpected_failures("p5", URL, H1)
check("3 at most once per run", not any(c[1:3] == ["run", "rerun"] for c in gh.calls))
shutil.rmtree(bq.P("state", "p6"), ignore_errors=True)
gh = FakeGH(checks=twin(6)); gh.run_heads = {"6": H2}; bq.sh = gh
bq.ci_unexpected_failures("p6", URL, H1)
check("3 never for a superseded head", not any(c[1:3] == ["run", "rerun"] for c in gh.calls) and "superseded" in (bq.sget("p6", "ci-rerun-6") or ""))
check("3 the run head is read with gh run view, not gh api", any(c[1:3] == ["run", "view"] for c in gh.calls) and not any(c[1] == "api" and "/runs/6" in " ".join(c) for c in gh.calls))
bq.sh = _real["sh"]; bq.ci_unexpected_failures = lambda id, url, head, labels=None: CI[0]

# ---- (4a) a fix round batches every finding of every reviewer ----
bq.DRY = True
prompts = {}
_ra = bq.run_agent
def spy(id, role, runner, wt, prompt, tag, resume_note, report=None):
    prompts[tag] = prompt; return _ra(id, role, runner, wt, prompt, tag, resume_note, report)
bq.run_agent = spy; ITEMS[:] = [it("p7-fix-a", repo="r")]; shutil.rmtree(bq.P("state", "p7-fix-a"), ignore_errors=True)   # the dry review blocks once for a -fix- id
try: bq.run_item(ITEMS[0])
finally: bq.run_agent = _ra
check("4 one fix prompt carries the batch rule", "fix1" in prompts and bq.FIX_BATCH_NOTE in prompts["fix1"] and "of every reviewer" in bq.FIX_BATCH_NOTE and "in one push" in bq.FIX_BATCH_NOTE)
check("4 one fix round per review round (no fix2 for the same review)", sorted(t for t in prompts if t.startswith("fix")) == ["fix1"])
check("4 the review findings follow the batch rule in that prompt", prompts.get("fix1", "").index(bq.FIX_BATCH_NOTE) < prompts.get("fix1", "").index("# REVIEW FINDINGS TO FIX"))
bq.DRY = False

# ---- (4b) a merge-main push waits while a full run is in progress on the head, unless DIRTY ----
tmp = tempfile.mkdtemp(prefix="bqcipol-git-")
origin = os.path.join(tmp, "origin.git"); wt = os.path.join(tmp, "wt")
subprocess.run(["git", "init", "-q", "--bare", "-b", "main", origin], check=True)
subprocess.run(["git", "clone", "-q", origin, wt], check=True, capture_output=True)
for a in (["config", "user.email", "q@x"], ["config", "user.name", "q"], ["checkout", "-q", "-b", "main"]): g(wt, *a)
open(os.path.join(wt, "f"), "w").write("1\n"); g(wt, "add", "f"); g(wt, "commit", "-q", "-m", "base"); g(wt, "push", "-q", "origin", "main")
g(wt, "checkout", "-q", "-b", "feat"); open(os.path.join(wt, "x"), "w").write("x\n"); g(wt, "add", "x"); g(wt, "commit", "-q", "-m", "work")
g(wt, "push", "-q", "origin", "feat"); head = g(wt, "rev-parse", "HEAD")
g(wt, "checkout", "-q", "main"); open(os.path.join(wt, "m"), "w").write("m\n"); g(wt, "add", "m"); g(wt, "commit", "-q", "-m", "main moves"); g(wt, "push", "-q", "origin", "main")
g(wt, "checkout", "-q", "feat"); g(wt, "merge", "-q", "--no-edit", "main"); g(wt, "fetch", "-q", "origin")
fresh("p8"); bq.sset("p8", "ci-full-sha", head); bq.sset("p8", "ci-full-needed", head)   # a manual-mode record first
running = [{"databaseId": 41, "status": "in_progress", "workflowName": "CI", "event": "pull_request", "headSha": head}]
gh = FakeGH(head=head); gh.runs = running; bq.sh = gh
check("4 fix1: a manual-mode record (no ci-full-at) does not hold a merge-main push behind a light PR run",
      bq.merge_main_hold(it("p8"), wt, "feat", "main") is None)
bq.sdel("p8", "ci-full-needed"); bq.sset("p8", "ci-full-at", "any")   # the runner's own request
held = bq.merge_main_hold(it("p8"), wt, "feat", "main")
check("4 merge-main push held while the full run is in progress", held and "41" in held)
check("4 fix1: the held reason says T3 pushes or runs bqueue retry after the run", "bqueue retry p8" in held and "after run 41 ends" in held
      and "until the run ends" not in held)
gh = FakeGH(head=head, merge_state="DIRTY"); gh.runs = running; bq.sh = gh
check("4 merge-main push goes out when the PR is DIRTY", bq.merge_main_hold(it("p8"), wt, "feat", "main") is None)
gh = FakeGH(head=head); gh.runs = [dict(running[0], status="completed")]; bq.sh = gh
check("4 merge-main push goes out when no full run is in progress", bq.merge_main_hold(it("p8"), wt, "feat", "main") is None)
open(os.path.join(wt, "y"), "w").write("y\n"); g(wt, "add", "y"); g(wt, "commit", "-q", "-m", "a real fix")
gh = FakeGH(head=head); gh.runs = running; bq.sh = gh
check("4 a push with a real fix commit goes out", bq.merge_main_hold(it("p8"), wt, "feat", "main") is None)
g(wt, "reset", "-q", "--hard", "HEAD~1")
gh = FakeGH(head=head); gh.runs = running; bq.sh = gh
pushed = bq.push(it("p8"), wt, "feat")
check("4 push() holds it and records why", pushed is False and "full CI run 41" in (bq.sget("p8", "merge-main-held") or "") and g(wt, "rev-parse", "origin/feat") == head)
bq.sh = _real["sh"]

# ---- (5) never cancel, never dispatch ----
fakebin = tempfile.mkdtemp(prefix="bqcipol-bin-"); marker = os.path.join(fakebin, "ran")
open(os.path.join(fakebin, "gh"), "w").write(f"#!/bin/sh\necho \"$@\" >> {marker}\n"); os.chmod(os.path.join(fakebin, "gh"), 0o755)
_path = os.environ["PATH"]; os.environ["PATH"] = fakebin + os.pathsep + _path
try:
    for cmd in (["gh", "run", "cancel", "5"], ["gh", "-R", "o/BLOOM", "run", "cancel", "5"], ["gh", "run", "--repo", "o/BLOOM", "cancel", "5"],
                ["gh", "workflow", "run", "ci.yml", "--ref", "x"], ["gh", "api", "-X", "POST", "repos/o/BLOOM/actions/runs/5/cancel"],
                ["gh", "api", "--method", "POST", "repos/o/BLOOM/actions/runs/5/force-cancel"], ["gh", "api", "-X", "POST", "repos/o/BLOOM/actions/workflows/ci.yml/dispatches"]):
        r = bq.sh(cmd)
        check(f"5 refused: {' '.join(cmd)}", r.returncode != 0 and "never cancels" in r.stderr)
    check("5 refused commands never reached gh", not os.path.exists(marker))
    # queue-30e: the one exception needs the runner's own flag AND the exact shape; every other dispatch and cancel form stays refused
    OK_CMD = ["gh", "workflow", "run", "ci.yml", "-R", "o/BLOOM", "--ref", "queue/x-2026-12-12"]
    r = bq.sh(OK_CMD)
    check("5 queue-30e: the exact dispatch shape without ci_dispatch=True is refused", r.returncode != 0 and "never cancels" in r.stderr)
    for cmd in (["gh", "run", "cancel", "5"], ["gh", "-R", "o/BLOOM", "run", "cancel", "5"], ["gh", "run", "--repo", "o/BLOOM", "cancel", "5"],
                ["gh", "workflow", "run", "ci.yml", "--ref", "x"], ["gh", "workflow", "run", "ci.yml", "-R", "o/BLOOM", "--ref", "main"],
                ["gh", "workflow", "run", "ci.yml", "-R", "o/BLOOM", "--ref", "master"], ["gh", "workflow", "run", "ci.yml", "-R", "o/BLOOM", "--ref", "trunk"],
                ["gh", "workflow", "run", "ci.yml", "-R", "o/BLOOM", "--ref", "integration/bloom"], ["gh", "workflow", "run", "ci.yml", "-R", "o/BLOOM", "--ref", "refs/heads/main"],
                ["gh", "workflow", "run", "ci.yml", "-R", "o/BLOOM", "--ref", "-x"], ["gh", "workflow", "run", "ci.yml", "-R", "o/BLOOM", "--ref", "a/../main"],
                ["gh", "workflow", "run", "perf.yml", "-R", "o/BLOOM", "--ref", "queue/x"], ["gh", "workflow", "run", "CI", "-R", "o/BLOOM", "--ref", "queue/x"],
                ["gh", "workflow", "run", "ci.yml", "-R", "o/BLOOM", "--ref", "queue/x", "-f", "a=b"], ["gh", "workflow", "run", "ci.yml", "-R", "o/BLOOM"],
                ["gh", "-R", "o/BLOOM", "workflow", "run", "ci.yml", "--ref", "queue/x"], ["gh", "workflow", "run", "ci.yml", "--repo", "o/BLOOM", "--ref", "queue/x"],
                ["gh", "api", "-X", "POST", "repos/o/BLOOM/actions/workflows/ci.yml/dispatches", "-f", "ref=queue/x"],
                ["gh", "api", "-X", "POST", "repos/o/BLOOM/actions/runs/5/cancel"], ["gh", "api", "--method", "POST", "repos/o/BLOOM/actions/runs/5/force-cancel"]):
        r = bq.sh(cmd, ci_dispatch=True)
        check(f"5 queue-30e: refused even with ci_dispatch=True: {' '.join(cmd)}", r.returncode != 0 and "never cancels" in r.stderr)
    check("5 refused commands never reached gh (queue-30e forms too)", not os.path.exists(marker))
    r = bq.sh(OK_CMD, ci_dispatch=True)
    check("5 queue-30e: the exact shape with ci_dispatch=True reaches gh, logged", r.returncode == 0 and os.path.exists(marker)
          and "workflow run ci.yml -R o/BLOOM --ref queue/x-2026-12-12" in open(marker).read() and "allowed: gh workflow run ci.yml" in runlog())
    os.remove(marker)
    r = bq.sh(["gh", "run", "rerun", "5", "--failed"])
    check("5 rerun still allowed", r.returncode == 0 and os.path.exists(marker))
finally: os.environ["PATH"] = _path
# queue-33b: the runner source is bqueue.py (the entry point) and bqlib/*.py, where the code is
_bqfiles = [os.path.join(ROOT, "bqueue.py")] + sorted(glob.glob(os.path.join(ROOT, "bqlib", "*.py")))
src = "\n".join(open(p, encoding="utf-8").read() for p in _bqfiles)
check("5 the runner source read is bqueue.py and bqlib/*.py (the sh refusal is in it)", len(_bqfiles) > 2 and '["run", "cancel"]' in src)
check("5 no cancel or dispatch call in the runner source", '"run", "cancel"' not in src.replace('["run", "cancel"]', "") and '"workflow", "run"' not in src.replace('["workflow", "run"]', ""))
# queue-30e: the one dispatch shape: its words are written once (CI_DISPATCH_WORDS). queue-46b (T3 t313, 14 Dec 2026): exactly two
# senders, each one sh(..., ci_dispatch=True) call: ci_dispatch_full_once (the runner, queue-30e) and cmd_dispatch_full (T3's
# guarded hand dispatch, queue-46). A third sender anywhere fails this check.
def _fn_body(name):
    parts = src.split(f"def {name}(", 1)
    return parts[1].split("\ndef ", 1)[0] if len(parts) == 2 else ""
check("5 queue-30e/queue-46b: one dispatch shape, two ci_dispatch=True calls, one in ci_dispatch_full_once, one in cmd_dispatch_full",
      src.count('"workflow run ci.yml"') == 1 and src.count("ci_dispatch=True") == 2
      and _fn_body("ci_dispatch_full_once").count("ci_dispatch=True") == 1
      and _fn_body("cmd_dispatch_full").count("ci_dispatch=True") == 1
      and src.count("CI_DISPATCH_WORDS") == 5)

# ---- (t248) MAIN-RED ----
os.makedirs(bloom)
for a in (["init", "-q", "-b", "main"], ["config", "user.email", "q@x"], ["config", "user.name", "q"]): g(bloom, *a)
open(os.path.join(bloom, "a"), "w").write("a\n"); g(bloom, "add", "a"); g(bloom, "commit", "-q", "-m", "base")
g(bloom, "checkout", "-q", "-b", "pr"); os.makedirs(os.path.join(bloom, "packages", "k")); open(os.path.join(bloom, "packages", "k", "i.ts"), "w").write("x\n")
g(bloom, "add", "."); g(bloom, "commit", "-q", "-m", "pr work"); g(bloom, "checkout", "-q", "main"); g(bloom, "merge", "-q", "--no-ff", "-m", "Merge pull request #9", "pr")
bad = g(bloom, "rev-parse", "HEAD")[:8]
open(bq.MAIN_RED_FILE, "w").write(f"BLOOM main is RED since now. P0 fix-forward: no merges until green (T3 t248).\n"
                                  f"CI {bad} failure https://github.com/o/BLOOM/actions/runs/123\npending: \n")
YML["ci"] = PLANA_YML; MONEY[0] = True
fresh("p9"); bq.sset("p9", "note", "clean after review round 0")
gh = FakeGH(checks=LIGHT_PASS + FULL_PASS); w = sync("p9", gh)
check("t248 no ready-to-merge while main is red", w == "in-progress" and "ready-to-merge" not in gh.labels and "in-progress" in gh.labels)
check("t248 no full-ci request while main is red", "full-ci" not in gh.labels and bq.sget("p9", "ci-full-sha") is None)
check("t248 reason is main is red", (bq.sget("p9", "note") or "").startswith("main is red"))
YML["ci"] = TRUNK_YML
gh2 = FakeGH(); w = sync("p9", gh2)
check("t248 trunk mode: no request while main is red", w == "in-progress" and gh2.draft and bq.sget("p9", "ci-full-sha") is None)
bq._MAIN_RED["logged"] = 0.0; n0 = runlog().count("MAIN-RED: main is red")
t0 = time.time(); rep = bq.main_red_tick(t0); bq.main_red_tick(t0 + 60); bq.main_red_tick(t0 + 1800)
check("t248 one log line per hour", runlog().count("MAIN-RED: main is red") == n0 + 1)
bq.main_red_tick(t0 + 3601)
check("t248 next line after an hour", runlog().count("MAIN-RED: main is red") == n0 + 2)
rtext = open(rep).read() if rep else ""
check("t248 report reports/<date>/main-red-<sha>.md", rep and os.path.basename(rep) == f"main-red-{bad}.md" and os.path.dirname(rep) == bq.report_dir())
check("t248 report has the failing run URL and the merge's changed files", "https://github.com/o/BLOOM/actions/runs/123" in rtext and "- packages/k/i.ts" in rtext and "\n- a\n" not in rtext)
check("t248 report written once", bq.main_red_report() is None)
bq.render_status([], "", {}, (0, 10, 0, 10))
top = open(bq.P("STATUS.md")).read().splitlines()[:4]
check("t248 P0 line at the top of STATUS.md", any("P0: main red" in l for l in top))
os.remove(bq.MAIN_RED_FILE)
YML["ci"] = PLANA_YML
gh3 = FakeGH(labels=gh.labels, checks=LIGHT_PASS); w = sync("p9", gh3)
check("t248 label path resumes by itself when the file is gone", "full-ci" in gh3.labels and (bq.sget("p9", "note") or "") != bq.MAIN_RED_NOTE)
gh4 = runs_on(FakeGH(labels=gh3.labels, checks=LIGHT_PASS + FULL_PASS), LIGHT_RUN, (run(301, 0), FULL_JOBS)); w = sync("p9", gh4)
check("t248 ready-to-merge comes back by itself", w == "ready-to-merge")
bq.render_status([], "", {}, (0, 10, 0, 10))
check("t248 no P0 line when main is green", "P0: main red" not in open(bq.P("STATUS.md")).read())
MONEY[0] = False

# ---- (6) bqueue ci-load ----
now = datetime.datetime(2026, 12, 12, 3, 10, tzinfo=datetime.timezone.utc)
def iso(m): return (now - datetime.timedelta(minutes=m)).strftime("%Y-%m-%dT%H:%M:%SZ")
runs = [
    {"databaseId": 1, "workflowName": "CI", "headSha": "c" * 40, "headBranch": "queue/a", "event": "pull_request", "status": "completed", "conclusion": "success", "createdAt": iso(300)},
    {"databaseId": 2, "workflowName": "CI", "headSha": "c" * 40, "headBranch": "queue/a", "event": "workflow_dispatch", "status": "completed", "conclusion": "success", "createdAt": iso(290)},
    {"databaseId": 3, "workflowName": "CI", "headSha": "d" * 40, "headBranch": "queue/b", "event": "pull_request", "status": "queued", "conclusion": "", "createdAt": iso(200)},
    {"databaseId": 4, "workflowName": "CI", "headSha": "e" * 40, "headBranch": "queue/b", "event": "pull_request", "status": "in_progress", "conclusion": "", "createdAt": iso(30)},
    {"databaseId": 5, "workflowName": "Bloom static quality", "headSha": "e" * 40, "headBranch": "queue/b", "event": "pull_request", "status": "completed", "conclusion": "success", "createdAt": iso(30)},
    {"databaseId": 6, "workflowName": "CI", "headSha": "c" * 40, "headBranch": "queue/a", "event": "pull_request", "status": "completed", "conclusion": "skipped", "createdAt": iso(100)},
    {"databaseId": 7, "workflowName": "CI", "headSha": "f" * 40, "headBranch": "queue/old", "event": "pull_request", "status": "completed", "conclusion": "success", "createdAt": iso(60 * 9)},
    {"databaseId": 8, "workflowName": "CI", "headSha": "c" * 40, "headBranch": "queue/a", "event": "pull_request", "status": "completed", "conclusion": "success", "createdAt": iso(120)},
]
def jb(name, start_min, concl="success", ran=True):
    return {"name": name, "conclusion": concl, "startedAt": iso(start_min) if start_min is not None else None,
            "steps": [] if concl == "skipped" else RAN if ran else IDLE}
jobs = {"1": [jb(n, 280) for n in bq.CI_FULL_JOBS], "2": [jb(n, 250) for n in bq.CI_FULL_JOBS], "4": [jb("build (22)", 20)],
        "5": [jb("lint", 29)], "6": [jb(n, None, "skipped") for n in bq.CI_FULL_JOBS],
        "8": [jb(n, 115, ran=n in bq.CI_LIGHT_JOBS) for n in bq.CI_FULL_JOBS]}   # fix1: a light run: six idle legs report success
prs = [{"number": 11, "headRefName": "queue/a", "headRefOid": "c" * 40, "state": "MERGED", "mergedAt": iso(10), "labels": [{"name": "full-ci"}]},
       {"number": 12, "headRefName": "queue/b", "headRefOid": "e" * 40, "state": "OPEN", "mergedAt": None, "labels": []}]
rep = bq.ci_load_report(runs, prs, jobs, now, 6)
check("6 runs in the window (old run left out)", "- Runs: 7 (6 CI)" in rep)
check("6 label-only runs counted apart", "label-only runs (every job skipped): 1" in rep)
check("6 queued and in-progress now", "1 queued (1 CI), 1 in progress" in rep and "oldest queued 200 min" in rep)
check("6 runs per hour table", "## Runs per hour" in rep and rep.count("\n| 2026-12-1") >= 3)
check("6 duplicate runs: same head and workflow", "2 extra" in rep and "CI on cccccccc: 1 (pull_request" in rep and ", 8 (pull_request" in rep and ", 6 (" not in rep)
check("6 superseded-head runs", "Superseded-head runs (not on their PR's current or final head): 1, 1 still queued or running" in rep and "3 CI #12 dddddddd" in rep)
check("6 average queue wait", "Average queue wait: 15 min over 5 run(s)" in rep)   # waits 20, 40, 10, 1 and 5 min
check("6 full-ci runs per merged PR (fix1: the light run with idle legs is not full)", "#11 (full-ci): 2 full of 4 CI run(s); 2 on the merged head" in rep)
gh = FakeGH(); gh.runs = runs
def fake_ci(cmd, cwd=None, env=None, timeout=300, input=None):
    if cmd[:3] == ["gh", "pr", "list"]: gh.calls.append(cmd); return R(0, json.dumps(prs))
    if cmd[:3] == ["gh", "run", "view"]: gh.calls.append(cmd); return R(0, json.dumps({"jobs": jobs.get(cmd[3], [])}))
    return gh(cmd, cwd, env, timeout, input)
bq.sh = fake_ci
out = os.path.join(bq.report_dir(), "ci-load.md")
if os.path.exists(out): os.remove(out)
import io, contextlib
buf = io.StringIO()
with contextlib.redirect_stdout(buf): rc = bq.cmd_ci_load(types.SimpleNamespace(repo="BLOOM", hours=6.0, write=True, limit=400, max_views=150))
bq.sh = _real["sh"]
check("6 --write writes reports/<date>/ci-load.md", rc == 0 and os.path.exists(out) and "# CI load: last 6.0 h" in open(out).read())
check("6 no gh api, only run list / run view / pr list", gh.calls and all(c[1] != "api" and c[1:3] in (["run", "list"], ["run", "view"], ["pr", "list"]) for c in gh.calls))
check("6 queued runs are not viewed", not any(c[1:4] == ["run", "view", "3"] for c in gh.calls))
p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "bqueue.py"), "ci-load", "--help"], capture_output=True, text=True, env=dict(os.environ, BQ_HOME=home))
check("6 bqueue ci-load --hours --write in the CLI", p.returncode == 0 and "--hours" in p.stdout and "--write" in p.stdout)

# ---- (t265) queue-30c: full-ci at PR creation (plan A, money / protected / gate areas) and superseded cancels ----
def create_cmd(areas, repo="BLOOM"):
    calls = []
    def fsh(cmd, cwd=None, env=None, timeout=300, input=None):
        calls.append([str(c) for c in cmd]); return R(0, "https://github.com/o/BLOOM/pull/9\n")
    row = it("fc1", areas, repo); row["title"] = "t"; os.makedirs(bq.P("state", "fc1"), exist_ok=True)
    bq.sh = fsh
    try: bq.open_pr(row, "/nonexistent", "queue/fc1", "main", "opus")
    finally: bq.sh = _real["sh"]
    return calls[0]
def labelled(c): return "--label" in c and c[c.index("--label") + 1] == "full-ci"
YML["ci"] = PLANA_YML
check("t265 plan A: a money area is created with full-ci", labelled(create_cmd("packages/execution/src/a.ts")) and "--draft" in create_cmd("packages/execution/src/a.ts"))
check("t265 plan A: a workflow area is created with full-ci", labelled(create_cmd("docs/ci.md,.github/workflows/ci.yml")))
check("t265 plan A: a gate script area is created with full-ci", labelled(create_cmd("scripts/check-commit-scope.mjs")))
check("t265 plan A: the protected register is created with full-ci", labelled(create_cmd("docs/audit/protected-changes.md")))
check("t265 plan A: a docs-only item is created without it (queue-30 asks after the light run)", not labelled(create_cmd("docs/recon/x.md")))
check("t265 plan A: another repo gets no label", not labelled(create_cmd(".github/workflows/ci.yml", repo="r")))
bq.SETTINGS["full_ci_at_creation"] = False
check("t265 settings.full_ci_at_creation=false: no label", not labelled(create_cmd("packages/execution/src/a.ts")))
bq.SETTINGS.pop("full_ci_at_creation")
YML["ci"] = TRUNK_YML
check("t265 trunk mode: no label at creation", not labelled(create_cmd("packages/execution/src/a.ts")))
YML["ci"] = ""
check("t265 manual mode: no label at creation", not labelled(create_cmd("packages/execution/src/a.ts")))
YML["ci"] = PLANA_YML
def ck2(n, b, run, wf="CI"): return {"name": n, "bucket": b, "workflow": wf, "link": f"https://github.com/o/BLOOM/actions/runs/{run}/job/1", "state": ""}
def jobs_state(checks): bq.sh = FakeGH(checks=checks); r = bq.ci_jobs_state(URL, bq.CI_LIGHT_JOBS); bq.sh = _real["sh"]; return r
both = lambda a, b: [ck2("build (22)", a, 1), ck2("gates (22)", a, 1), ck2("build (22)", b, 2), ck2("gates (22)", b, 2)]
check("t265 ci_jobs_state: a cancel replaced by a passing run is pass", jobs_state(both("cancel", "pass")) == "pass")
check("t265 ci_jobs_state: a cancel with a pending replacement is pending", jobs_state(both("cancel", "pending")) == "pending")
check("t265 ci_jobs_state: a cancel whose replacement failed is the failure", jobs_state(both("cancel", "fail")) == ["build (22)", "gates (22)"])
check("t265 ci_jobs_state: a lone cancel is a failure", jobs_state([ck2("build (22)", "pass", 2), ck2("gates (22)", "cancel", 1)]) == ["gates (22)"])
check("t265 ci_jobs_state: a cancel of another workflow does not stand in", jobs_state([ck2("build (22)", "pass", 2), ck2("gates (22)", "cancel", 1), ck2("gates (22)", "pass", 2, wf="Other")]) == ["gates (22)"])

check("t265 ci_jobs_state: an OLDER pass does not hide a newer cancel", jobs_state([ck2("build (22)", "cancel", 9), ck2("build (22)", "pass", 1), ck2("gates (22)", "pass", 9)]) == ["build (22)"])
check("t265 ci_jobs_state: a skipped twin does not hide a cancel", jobs_state([ck2("build (22)", "cancel", 1), ck2("build (22)", "skipping", 9), ck2("gates (22)", "pass", 9)]) == ["build (22)"])
# create fails with the label: retried once without it; a failing mode read never stops the PR
def create_retry(areas, fail_label=True):
    calls = []
    def fsh(cmd, cwd=None, env=None, timeout=300, input=None):
        calls.append([str(c) for c in cmd])
        if fail_label and "--label" in cmd: return R(1, "", "could not add label: 'full-ci' not found")
        return R(0, "https://github.com/o/BLOOM/pull/9\n")
    row = it("fc1", areas); row["title"] = "t"; bq.sh = fsh
    try: url = bq.open_pr(row, "/nonexistent", "queue/fc1", "main", "opus")
    finally: bq.sh = _real["sh"]
    return url, calls
url, calls = create_retry("packages/execution/src/a.ts")
check("t265 a create that fails with the label is retried once without it", url == "https://github.com/o/BLOOM/pull/9" and len(calls) == 2 and labelled(calls[0]) and not labelled(calls[1]))
_wf = bq.wants_full_ci
def _boom(it): raise RuntimeError("ci.yml unreadable")
bq.wants_full_ci = _boom
try: url, calls = create_retry("packages/execution/src/a.ts", fail_label=False)
finally: bq.wants_full_ci = _wf
check("t265 a failing full-ci decision opens the PR without the label", url == "https://github.com/o/BLOOM/pull/9" and len(calls) == 1 and not labelled(calls[0]))
# L1: the cancelled light run behind a newer full run is not the run to read
bq.sset("fc1", "ci-full-at", "any"); bq.sset("fc1", "pr", URL)
gh = runs_on(FakeGH(), (run(2, 20, status="queued", concl=""), []), (run(1, 10, concl="cancelled"), [job(n, concl="cancelled") for n in bq.CI_FULL_JOBS]))
bq.sh = gh; st = bq.ci_full_run_state("fc1", URL, H1); bq.sh = _real["sh"]
check("t265 the newer full run still queued: pending, not the cancelled light run's failures", st == "pending")
gh = runs_on(FakeGH(), (run(1, 10, concl="cancelled"), [job(n, concl="cancelled") for n in bq.CI_FULL_JOBS]))
bq.sh = gh; st = bq.ci_full_run_state("fc1", URL, H1); bq.sh = _real["sh"]
check("t265 a lone cancelled run is still read (the newest run counts)", isinstance(st, list) and len(st) == 8)
gh = runs_on(FakeGH(), (run(3, 20, concl="cancelled"), [job(n, concl="cancelled") for n in bq.CI_FULL_JOBS]), (run(1, 10), FULL_JOBS))
bq.sh = gh; st = bq.ci_full_run_state("fc1", URL, H1); bq.sh = _real["sh"]
check("queue-44b a newer run cancelled with no failed job over an earlier 8/8 pass: pass", st == "pass")

# ---- t266: a PR head whose own ci.yml predates plan A: the full-ci label starts no run, so T3 dispatches ci.yml once ----
OLD_YML = "name: CI\non:\n  push:\n    branches: [main]\n  pull_request:\n  workflow_dispatch:\n"
check("t266 ci.yml parse: plan-A trigger lists labeled", bq.ci_yml_runs_on_label(PLANA_YML))
check("t266 ci.yml parse: old ci.yml (pull_request with no types) has no label trigger", not bq.ci_yml_runs_on_label(OLD_YML))
check("t266 ci.yml parse: types without labeled, and a labeled elsewhere, do not count",
      not bq.ci_yml_runs_on_label("on:\n  pull_request:\n    types: [opened, synchronize]\n  workflow_dispatch:\n# labeled\n")
      and not bq.ci_yml_runs_on_label("") and not bq.ci_yml_runs_on_label(None))
_rp = bq.REPOS["BLOOM"].get("path"); bq.REPOS["BLOOM"]["path"] = home
def fake_git(old, head=H1, fetch_rc=0, show_rc=0):
    bq._HEAD_YML.clear()   # queue-30e: a read is kept per (repo, head); each fake is a new checkout
    def f(cmd, cwd=None, env=None, timeout=300, input=None):
        cmd = [str(c) for c in cmd]; k = cmd[3] if cmd[:2] == ["git", "-C"] else ""
        if k == "fetch": return R(fetch_rc)
        if k == "cat-file": return R(0 if head == H1 else 1)
        if k == "show": return R(show_rc, old)
        return R(1)
    return f
try:
    bq.sh = fake_git(OLD_YML); a = bq.ci_head_label_trigger("BLOOM", URL, H1)
    bq.sh = fake_git(PLANA_YML); b = bq.ci_head_label_trigger("BLOOM", URL, H1)
    bq.sh = fake_git(OLD_YML, head=H2); c = bq.ci_head_label_trigger("BLOOM", URL, H1)
    bq.sh = fake_git(OLD_YML, fetch_rc=1); d = bq.ci_head_label_trigger("BLOOM", URL, H1)
    bq.sh = fake_git("", show_rc=1); e = bq.ci_head_label_trigger("BLOOM", URL, H1)
finally: bq.sh = _real["sh"]; bq.REPOS["BLOOM"]["path"] = _rp
check("t266 head ci.yml: old file -> no label trigger; plan-A file -> trigger", a is False and b is True)
check("t266 head ci.yml: another head, a failed fetch or a missing file fail open (the old behaviour)", c is True and d is True and e is True)
check("t266 head ci.yml: a failed fetch logs the unknown", "label-trigger check unknown (fetch failed)" in runlog() and "head not fetched" in runlog())
SIB = "on:\n    issues:\n        types: [labeled]\n    pull_request:\n        branches: [main]\n"
check("t266 ci.yml parse (review L2): a comment, a sibling event with labeled, paths-ignore and a trailing comment do not count",
      not bq.ci_yml_runs_on_label("on:\n  pull_request: # labeled\n    branches: [main]\n")
      and not bq.ci_yml_runs_on_label("on:\n  pull_request:\n    # types: [labeled]\n    branches: [main]\n")
      and not bq.ci_yml_runs_on_label(SIB)
      and not bq.ci_yml_runs_on_label("on:\n  pull_request:\n    paths-ignore: ['labeled/**']\n")
      and not bq.ci_yml_runs_on_label("# labeled\non:\n  pull_request:\n"))
check("t266 ci.yml parse: flow list, block list, inline map, CRLF, plan-A shape",
      bq.ci_yml_runs_on_label("on:\n  pull_request:\n    types: [opened, labeled]\n") and bq.ci_yml_runs_on_label("on:\n  pull_request:\n    types:\n      - opened\n      - labeled\n")
      and bq.ci_yml_runs_on_label("on:\n  pull_request: {types: [labeled]}\n") and bq.ci_yml_runs_on_label("on:\r\n  pull_request:\r\n    types: [labeled]\r\n")
      and bq.ci_yml_runs_on_label(PLANA_YML))
YML["ci"] = PLANA_YML; _hl = bq.ci_head_label_trigger; MONEY[0] = True
fresh("p6"); bq.ci_head_label_trigger = lambda repo, url, head: False
try:
    gh = runs_on(FakeGH(checks=LIGHT_PASS), LIGHT_RUN); w = sync("p6", gh)
    check("t266 old-ci.yml head: the label is still added once, held in-progress with the dispatch note", w == "in-progress" and "full-ci" in gh.labels
          and bq.sget("p6", "ci-full-dispatch-needed") == H1 and "dispatch" in (bq.sget("p6", "note") or "") and "queue/the-branch" in (bq.sget("p6", "note") or "") and "t266" in runlog())
    gh2 = runs_on(FakeGH(labels=gh.labels, checks=LIGHT_PASS), LIGHT_RUN); w = sync("p6", gh2)
    check("t266 old-ci.yml head: the next loop keeps the dispatch note while no run exists", w == "in-progress" and "dispatch" in (bq.sget("p6", "note") or "")
          and not any("--add-label" in c and "full-ci" in c for c in gh2.calls))
    gh2q = runs_on(FakeGH(labels=gh.labels, checks=LIGHT_PASS), LIGHT_RUN, (run(300, 5, status="queued", concl=""), [])); w = sync("p6", gh2q)
    check("t266 old-ci.yml head (review M2): a dispatched run exists after the request: the note says it is queued, not 'dispatch'",
          w == "in-progress" and "dispatched run is queued or running" in (bq.sget("p6", "note") or ""))
    gh3 = runs_on(FakeGH(labels=gh.labels, checks=LIGHT_PASS + FULL_PASS), LIGHT_RUN, (run(301, 5), FULL_JOBS)); w = sync("p6", gh3)
    check("t266 old-ci.yml head: the dispatched run (any event) at 8/8 goes ready-to-merge", w == "ready-to-merge")
    gh4 = runs_on(FakeGH(labels=gh.labels, checks=LIGHT_PASS), LIGHT_RUN, (run(302, 5, concl="failure"), FULL_JOBS[:-1] + [job("gates (24)", "failure")])); w = sync("p6", gh4)
    check("t266 old-ci.yml head: a red dispatched run needs attention", w == "needs-attention")
finally: bq.ci_head_label_trigger = _hl
fresh("p7"); bq.ci_head_label_trigger = lambda repo, url, head: True
try:
    gh = runs_on(FakeGH(checks=LIGHT_PASS), LIGHT_RUN); w = sync("p7", gh)
    check("t266 plan-A ci.yml head: the old request path, no dispatch note", w == "in-progress" and "full-ci" in gh.labels
          and bq.sget("p7", "ci-full-dispatch-needed") is None and "dispatch" not in (bq.sget("p7", "note") or ""))
finally: bq.ci_head_label_trigger = _hl

# ---- queue-30e: the runner dispatches ci.yml once per head (way (a)) instead of asking T3 ----
NODISP_YML = "name: CI\non:\n  push:\n    branches: [main]\n  pull_request:\n"
check("30e parse (review L3): a quoted value holding 'types: [labeled]' never counts",
      not bq.ci_yml_runs_on_label("on:\n  pull_request:\n    branches: ['types: [labeled]']\n")
      and not bq.ci_yml_runs_on_label("on:\n  pull_request:\n    branches: [main, 'types: [labeled]']\n")
      and not bq.ci_yml_runs_on_label('on:\n  pull_request:\n    branches: ["x, types: [labeled]"]\n'))
check("30e parse (review L3): quoted items, a blank line between items, a scalar, a quoted key, a quoted on, an inline on map",
      bq.ci_yml_runs_on_label("on:\n  pull_request:\n    types:\n      - 'opened'\n      - 'labeled'\n")
      and bq.ci_yml_runs_on_label("on:\n  pull_request:\n    types:\n      - opened\n\n      - labeled\n")
      and bq.ci_yml_runs_on_label("on:\n  pull_request:\n    types: labeled\n")
      and bq.ci_yml_runs_on_label("on:\n  'pull_request':\n    types: [labeled]\n")
      and bq.ci_yml_runs_on_label("'on':\n  pull_request:\n    types: [\"labeled\"]\n")
      and bq.ci_yml_runs_on_label("on: {pull_request: {types: [opened, labeled]}}\n"))
check("30e parse (review L3): an earlier indented pull_request key outside on: is not the trigger",
      bq.ci_yml_runs_on_label("env:\n  pull_request: x\non:\n  pull_request:\n    types: [labeled]\n")
      and not bq.ci_yml_runs_on_label("env:\n  pull_request:\n    types: [labeled]\non:\n  pull_request:\n")
      and not bq.ci_yml_runs_on_label("jobs:\n  a:\n    pull_request:\n      types: [labeled]\n"))
check("30e parse (review L3): unlabeled, a types key of another event, pull_request_target do not count",
      not bq.ci_yml_runs_on_label("on:\n  pull_request:\n    types: [unlabeled]\n")
      and not bq.ci_yml_runs_on_label("on:\n  pull_request_target:\n    types: [labeled]\n  pull_request:\n"))
check("30e parse (review L5): workflow_dispatch as a key, a flow item, a scalar; not in a comment or outside on:",
      bq.ci_yml_has_dispatch(OLD_YML) and bq.ci_yml_has_dispatch("on: [push, workflow_dispatch]\n") and bq.ci_yml_has_dispatch("on: workflow_dispatch\n")
      and bq.ci_yml_has_dispatch("'on':\n  'workflow_dispatch':\n") and bq.ci_yml_has_dispatch(PLANA_YML.replace("# full-ci", "  workflow_dispatch:\n# full-ci"))
      and not bq.ci_yml_has_dispatch(NODISP_YML) and not bq.ci_yml_has_dispatch(NODISP_YML + "  # workflow_dispatch:\n")
      and not bq.ci_yml_has_dispatch(NODISP_YML + "jobs:\n  workflow_dispatch:\n") and not bq.ci_yml_has_dispatch("") and not bq.ci_yml_has_dispatch(None))
bq.ci_head_label_trigger("BLOOM", "https://example.invalid/x", H1)
check("30e review L1: the early return of the head check logs one unknown line", "label-trigger check unknown (no repo path or URL)" in runlog())

HY = {"t": OLD_YML}; _hy = bq.ci_head_yml; _runner0 = bq._IS_RUNNER[0]
bq.ci_head_label_trigger = lambda repo, url, head: False
bq.ci_head_yml = lambda repo, url, head: (HY["t"], "") if HY["t"] is not None else (None, "fetch failed")
bq._IS_RUNNER[0] = True
DISP = ["gh", "workflow", "run", "ci.yml", "-R", "o/BLOOM", "--ref", "queue/the-branch"]
def labelled(id, **kw):
    fresh(id); gh = runs_on(FakeGH(checks=LIGHT_PASS), LIGHT_RUN)
    for k, v in kw.items(): setattr(gh, k, v)
    return gh, sync(id, gh)
def past(id, sec=-600): bq.sset(id, "ci-full-at", at(sec))
def again(id, gh, *pairs, checks=LIGHT_PASS, **kw):
    g2 = runs_on(FakeGH(labels=gh.labels, checks=checks), LIGHT_RUN, *pairs)
    for k, v in kw.items(): setattr(g2, k, v)
    return g2, sync(id, g2)
def note(id): return bq.sget(id, "note") or ""
def drun(rid, created, **kw): r = run(rid, created, **kw); r["event"] = "workflow_dispatch"; return r
try:
    gh, w = labelled("q1")
    fa = bq.sget("q1", "ci-full-at")
    check("30e not before the label time: the label step itself sends no dispatch; the note names the branch, the time and ci-full-at (review L2)",
          w == "in-progress" and "full-ci" in gh.labels and not gh.dispatched and bq.sget("q1", "ci-full-dispatched") is None
          and "the runner dispatches ci.yml once on queue/the-branch after" in note("q1") and fa in note("q1"))
    bq.sset("q1", "ci-full-at", at(3600)); g2, w = again("q1", gh)
    check("30e not before the label time: a label time in the future sends nothing", w == "in-progress" and not g2.dispatched)
    past("q1"); g2, w = again("q1", gh)
    check("30e after the label time with no run on the head: exactly one dispatch, the exact shape, the runner's flag, logged",
          w == "in-progress" and len(g2.dispatched) == 1 and g2.dispatched[0] == (DISP, True, True)
          and bq.sget("q1", "ci-full-dispatched") == H1 and (bq.sget("q1", "ci-full-dispatch-result") or "").startswith("ok ")
          and "dispatched ci.yml once on queue/the-branch" in note("q1") and "dispatched ci.yml once on queue/the-branch (head aaaaaaaa" in runlog())
    g3, w = again("q1", gh)
    check("30e not twice: the next loop with no run listed yet sends no second dispatch", w == "in-progress" and not g3.dispatched
          and "the runner dispatched ci.yml once" in note("q1"))
    g4, w = again("q1", gh, (drun(320, -60, status="queued", concl=""), []))
    check("30e the dispatched run queued: the note says so, no dispatch", w == "in-progress" and not g4.dispatched and "dispatched run is queued or running" in note("q1"))
    g5, w = again("q1", gh, (drun(321, -60), FULL_JOBS), checks=LIGHT_PASS + FULL_PASS)
    check("30e the dispatched run (workflow_dispatch) at 8/8: the unchanged ci_full_run_state reads it, ready-to-merge", w == "ready-to-merge" and not g5.dispatched)
    bq.sh = runs_on(FakeGH(), LIGHT_RUN, (drun(321, -60), FULL_JOBS)); st = bq.ci_full_run_state("q1", URL, H1); bq.sh = _real["sh"]
    check("30e ci_full_run_state reads the dispatched run as pass (8/8 of jobs that really ran)", st == "pass")
    # a new head gets its own one dispatch (the record is tied to the head)
    bq.sset("q1", "reviewed-sha", H2); bq.sdel("q1", "ready-sha"); gh6 = runs_on(FakeGH(head=H2, checks=LIGHT_PASS), LIGHT_RUN)
    w = sync("q1", gh6); past("q1"); g7 = runs_on(FakeGH(head=H2, labels=gh6.labels, checks=LIGHT_PASS), LIGHT_RUN); w2 = sync("q1", g7)
    check("30e once per head: a new reviewed head gets its own one dispatch", w == "in-progress" and not gh6.dispatched and len(g7.dispatched) == 1
          and bq.sget("q1", "ci-full-dispatched") == H2)

    gh, w = labelled("q2"); past("q2")
    g2, w = again("q2", gh, (run(330, -300, status="queued", concl=""), []))
    check("30e skipped when a run on the head newer than the label time exists (T3's own dispatch, a label run)", w == "in-progress" and not g2.dispatched
          and bq.sget("q2", "ci-full-dispatched") is None and "queued or running" in note("q2"))
    bq.sh = runs_on(FakeGH(), LIGHT_RUN, (run(331, -300, status="queued", concl=""), [])); k = bq.ci_dispatch_full_once("q2", URL, H1); d = bq.sh.dispatched; bq.sh = _real["sh"]
    check("30e the dispatch step itself checks for a run last and skips", k == ("started", "") and not d)
    g3, w = again("q2", gh, (run(332, -3000, status="queued", concl=""), []))
    check("30e a run older than the label time does not count: the one dispatch is sent", len(g3.dispatched) == 1)

    for br in ("main", "master", "integration/bloom", "refs/heads/main"):
        gh, w = labelled("q3", branch=br); past("q3"); g2, w = again("q3", gh, branch=br)
        check(f"30e refused for {br}: nothing sent, the note keeps asking T3 and says 'merge main into the branch'",
              w == "in-progress" and not g2.dispatched and bq.sget("q3", "ci-full-dispatched") is None
              and "the runner cannot dispatch" in note("q3") and "T3: dispatch ci.yml ONCE" in note("q3") and "merge main into the branch" in note("q3"))
    gh, w = labelled("q3"); past("q3"); g2, w = again("q3", gh, cross=True)
    check("30e refused for a branch in another repository (fork)", not g2.dispatched and "not in the same repository" in note("q3"))
    bq.sh = FakeGH(head=H2); k = bq.ci_dispatch_full_once("q3", URL, H1); d = bq.sh.dispatched; bq.sh = _real["sh"]
    check("30e refused when the PR head moved since the check", k[0] == "impossible" and "head moved" in k[1] and not d)
    bq._IS_RUNNER[0] = False; g2, w = again("q3", gh); bq._IS_RUNNER[0] = True
    check("30e only the runner process dispatches (bqueue labels does not)", not g2.dispatched and bq.sget("q3", "ci-full-dispatched") is None)

    HY["t"] = NODISP_YML; gh, w = labelled("q4"); past("q4"); g2, w = again("q4", gh)
    check("30e review L5: no workflow_dispatch on the branch: nothing sent, the note asks T3 to merge main into the branch",
          w == "in-progress" and not g2.dispatched and "no workflow_dispatch" in note("q4") and "merge main into the branch" in note("q4") and "queue/the-branch" in note("q4"))
    HY["t"] = None; gh, w = labelled("q4b"); past("q4b"); g2, w = again("q4b", gh)
    check("30e the head's ci.yml unreadable at dispatch time: nothing sent, the note asks T3", not g2.dispatched and "unreadable (fetch failed)" in note("q4b")
          and "T3: dispatch ci.yml ONCE" in note("q4b"))
    HY["t"] = OLD_YML

    gh, w = labelled("q5"); past("q5"); g2, w = again("q5", gh, dispatch_rc=1)
    check("30e a failed dispatch: recorded for the head, the note keeps asking T3 with gh's reason",
          len(g2.dispatched) == 1 and bq.sget("q5", "ci-full-dispatched") == H1 and "the runner's one dispatch failed (HTTP 422" in note("q5") and "T3: dispatch ci.yml ONCE" in note("q5"))
    g3, w = again("q5", gh)
    check("30e a failed dispatch is never retried", not g3.dispatched and "the runner's one dispatch failed" in note("q5"))
    class SlowDispatch(FakeGH):
        def __call__(s, cmd, cwd=None, env=None, timeout=300, input=None, ci_dispatch=False):
            if [str(c) for c in cmd][1:3] == ["workflow", "run"]: s.dispatched.append(cmd); raise subprocess.TimeoutExpired(cmd, timeout)
            return FakeGH.__call__(s, cmd, cwd, env, timeout, input, ci_dispatch)
    gh, w = labelled("q6"); past("q6"); g2 = runs_on(SlowDispatch(labels=gh.labels, checks=LIGHT_PASS), LIGHT_RUN); w = sync("q6", g2)
    g3, w3 = again("q6", gh)
    check("30e a dispatch that times out: recorded, not retried, the note asks T3 (the run may still have started)",
          len(g2.dispatched) == 1 and not g3.dispatched and "may still have started" in note("q6"))

    gh, w = labelled("q7", view_timeout=True)
    check("30e review L6: gh pr view timing out at the label step raises nothing; the note says 'see the PR'",
          w == "in-progress" and bq.sget("q7", "ci-full-dispatch-needed") == H1 and bq.sget("q7", "ci-full-dispatch-branch") == "" and "see the PR" in note("q7"))
    past("q7"); g2, w = again("q7", gh, view_timeout=True)
    check("30e review L6: gh pr view timing out at the dispatch: nothing sent, retried on the next sync", not g2.dispatched and "gh pr view timed out" in note("q7")
          and bq.sget("q7", "ci-full-dispatched") is None)
    g3, w = again("q7", gh)
    check("30e review L6: the next sync reads the branch and sends the one dispatch", len(g3.dispatched) == 1 and g3.dispatched[0][0] == DISP
          and bq.sget("q7", "ci-full-dispatch-branch") == "queue/the-branch")

    gh, w = labelled("q8"); past("q8"); bq.sset("q8", "ci-full-dispatch-needed", H2); g2, w = again("q8", gh)
    check("30e no dispatch when the dispatch-needed record is for another head", not g2.dispatched)
    fresh("q9"); bq.ci_head_label_trigger = lambda repo, url, head: True; gh = runs_on(FakeGH(checks=LIGHT_PASS), LIGHT_RUN); w = sync("q9", gh)
    past("q9"); g2, w = again("q9", gh)
    check("30e a head whose ci.yml runs on the label: never a dispatch", not gh.dispatched and not g2.dispatched and bq.sget("q9", "ci-full-dispatch-needed") is None)
    bq.ci_head_label_trigger = lambda repo, url, head: False
    fresh("q10"); bq.sset("q10", "ci-full-sha", H1); bq.sset("q10", "ci-full-at", at(-900)); bq.sset("q10", "ci-full-dispatch-needed", H1)
    g2 = runs_on(FakeGH(labels={"full-ci"}, checks=LIGHT_PASS), LIGHT_RUN); w = sync("q10", g2)
    check("30e a PR held by queue-30d before this change (dispatch-needed on record, no run) gets the one dispatch", len(g2.dispatched) == 1 and w == "in-progress")
    open(bq.P("MAIN-RED"), "w").write("CI " + "c" * 40 + " failure https://github.com/o/BLOOM/actions/runs/1\n")
    fresh("q11"); bq.sset("q11", "ci-full-sha", H1); bq.sset("q11", "ci-full-at", at(-900)); bq.sset("q11", "ci-full-dispatch-needed", H1)
    g2 = runs_on(FakeGH(labels={"full-ci"}, checks=LIGHT_PASS), LIGHT_RUN); w = sync("q11", g2); os.remove(bq.P("MAIN-RED"))
    check("30e no dispatch while main is red (MAIN-RED)", not g2.dispatched and w == "in-progress")
    check("30e never a cancel", not any(c[1:3] == ["run", "cancel"] or (c[1:2] == ["api"] and "cancel" in " ".join(c)) for c in g2.calls + g3.calls))
finally:
    bq.ci_head_label_trigger = _hl; bq.ci_head_yml = _hy; bq._IS_RUNNER[0] = _runner0
MONEY[0] = False

shutil.rmtree(home, ignore_errors=True); shutil.rmtree(tmp, ignore_errors=True); shutil.rmtree(fakebin, ignore_errors=True)
if fails:
    print("FAIL:", *fails, sep="\n  "); sys.exit(1)
print("test_ci_policy: all probes pass")
