"""Review binding probes: Opus reviews at xhigh, dual reviews on one head in order, no stale clearance, label head recheck.
Run: python3 -I tests/test_review_binding_t91.py"""
import os, sys, tempfile, importlib.util, json, shutil, subprocess, atexit, io, contextlib
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqbind-"); atexit.register(shutil.rmtree, home, True)
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
json.dump({"secret_scan": False, "host_guard": {"enabled": False}}, open(os.path.join(home, "settings.json"), "w"))
json.dump({"r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}}, open(os.path.join(home, "repos.json"), "w"))
open(os.path.join(home, "prompts", "p.md"), "w").write("Do the thing.\n")
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0")
for k in ("BQ_FIXTURE_PRS", "BQ_DRY_LEAK", "BQ_POLL"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings()
fails = []
def check(name, cond):
    if not cond: fails.append(name)
S = bq.sget
class Restart(BaseException): pass
real = bq.run_agent
def item(id, model="opus"):
    return {"id": id, "repo": "r", "base": "@trunk", "model": model, "prompt_file": "p.md", "areas": "docs/x/", "depends": "-",
            "commit_subject": "docs(<id>): <summary>", "title": "tidy the docs", "adopt": "-", "kind": "code", "_line": 1}
def g(wt, *a): return subprocess.run(["git", "-C", wt] + list(a), check=True, capture_output=True, text=True).stdout.strip()
def wt_of(id):
    wt = bq.P("dry-wt", id); os.makedirs(wt, exist_ok=True)
    g(wt, "init", "-q"); g(wt, "config", "user.email", "q@x"); g(wt, "config", "user.name", "q"); g(wt, "commit", "-q", "--allow-empty", "-m", "c")
    return wt
def run(it, hook=None):
    calls = []
    def agent(id, role, runner, wt, prompt, tag, resume_note, report=None):
        if role != "review": return real(id, role, runner, wt, prompt, tag, resume_note, report)
        calls.append(runner["key"])
        r = real(id, role, runner, wt, prompt, tag, resume_note, report)
        return (hook(runner, wt) if hook else None) or r
    bq.parse_tsv = lambda f: [it] if os.path.basename(str(f)) == "queue.tsv" else []
    bq.run_agent = agent
    try:
        with contextlib.redirect_stdout(io.StringIO()): bq.run_item(it)
    except Restart: pass
    finally: bq.run_agent = real
    return calls

# ordinary Opus review at high is discarded
a = item("rb-high"); wt_of("rb-high")
def low(r, wt): bq.LAST_EFF["rb-high"] = dict(r, effort="xhigh", effort_grant=None)
run(a, low)
check("an Opus review that ran at high does not pass", S("rb-high", "status") == "done-blocked")
check("an opus reviewer is marked for xhigh", bq.review_xhigh(bq.resolve_model("opus")).get("need_xhigh") is True)
check("a marked reviewer is granted xhigh", bq.run_effort("rb-high", bq.review_xhigh(bq.resolve_model("opus")))[0] == "xhigh")

bq.SETTINGS["second_review"] = {"rb-d*": "astra-xhigh"}
# clean dual review binds
d = item("rb-dok"); w = wt_of("rb-dok"); bq.sset("rb-dok", "cleared", "old")
c = run(d)
check("dual order is Opus then Astra", c == ["opus-xhigh", "astra-xhigh"])
check("clean dual review binds its head", S("rb-dok", "status") == "done" and S("rb-dok", "dual-reviewed-sha") == g(w, "rev-parse", "HEAD"))
check("an old clearance is dropped by a new review", not S("rb-dok", "cleared"))
check("the dual requirement is persisted", S("rb-dok", "dual-required") == "1")

# failed Opus stops before Astra
f = item("rb-dfail"); wt_of("rb-dfail")
def lowd(r, wt): bq.LAST_EFF["rb-dfail"] = dict(r, effort="xhigh", effort_grant=None)
c = run(f, lowd)
check("a failed Opus seat never reaches Astra", "astra-xhigh" not in c and S("rb-dfail", "status") == "done-blocked")

# head moves during a review
m = item("rb-dmove"); wt_of("rb-dmove")
def mv(r, wt): g(wt, "commit", "-q", "--allow-empty", "-m", "moved")
c = run(m, mv)
check("a moved head discards the verdict", c == ["opus-xhigh"] and S("rb-dmove", "status") == "done-blocked" and not S("rb-dmove", "dual-reviewed-sha"))

# blocking Astra gives no binding
b = item("rb-dblk"); wt_of("rb-dblk"); bq.SETTINGS["max_fix_rounds"] = 0
def blk(r, wt):
    if r["key"] == "astra-xhigh": return True, "REVIEW rb-dblk blocking=1 residual-high=0 owner-decision=0"
run(b, blk); bq.SETTINGS["max_fix_rounds"] = 2
check("a blocking dual review is not bound", S("rb-dblk", "status") == "done-blocked" and not S("rb-dblk", "dual-reviewed-sha"))

# a cached Astra verdict from another Opus verdict is not reused
r_ = item("rb-dre"); wt_of("rb-dre")
def crash(r, wt):
    if r["key"] == "astra-xhigh":
        rec = bq.load_verdicts("rb-dre")["0"]
        bq.save_verdict("rb-dre", 0, rec["sha"], 1, {"key": "astra-xhigh", "model": r["model"], "verdict": [0, 0, 0], "text": "x", "file": "reviews/none.md",
                                                    "tags": [], "seat": False, "posted": True, "at": "t", "effort": "xhigh", "after": "reviews/older.md"})
        raise Restart()
run(r_, crash); bq.requeue_interrupted([r_])
c = run(r_)
check("a stale cached Astra verdict is reviewed again", c == ["astra-xhigh"] and S("rb-dre", "status") == "done")

# obsolete P4 hold
p = item("rb-p4"); wt_of("rb-p4"); bq.sset("rb-p4", "needs-fable-review", "old")
run(p)
check("a clean review retires the obsolete P4 hold", S("rb-p4", "status") == "done" and not S("rb-p4", "needs-fable-review"))

# interrupted review session on another head
s = item("rb-sess"); w = wt_of("rb-sess")
old = "11111111-1111-4111-8111-111111111111"
bq.sset("rb-sess", "session-review0", old); bq.sset("rb-sess", "review-head-review0", "0" * 40)
run(s)
cmd = json.load(open(bq.P("state", "rb-sess", "dry-cmd-review0.json")))["cmd"]
check("a review session from another head is not resumed", old not in cmd and "--resume" not in cmd)

# labels
HEAD = ["c" * 40]; PRS = {}
class RR:
    def __init__(self): self.returncode, self.stdout, self.stderr = 0, "", ""
ON_EDIT = [None]
def fake_sh(cmd, cwd=None, env=None, timeout=300, input=None):
    if cmd[:3] == ["gh", "pr", "edit"]:
        q = PRS[cmd[3]]
        for x, y in zip(cmd, cmd[1:]):
            if x == "--add-label" and y not in q["labels"]: q["labels"].append(y)
            if x == "--remove-label" and y in q["labels"]: q["labels"].remove(y)
        if ON_EDIT[0]: ON_EDIT[0](); ON_EDIT[0] = None
    if cmd[:3] == ["gh", "pr", "ready"]: PRS[cmd[3]]["draft"] = "--undo" in cmd
    return RR()
bq.sh = fake_sh
bq.pr_info = lambda url: {"state": "OPEN", "isDraft": PRS[url]["draft"], "labels": [{"name": l} for l in PRS[url]["labels"]], "headRefOid": HEAD[0]}
bq.money_item = lambda id, areas=None, head=None: False
bq.pr_comment = lambda *a, **k: None
bq.DRY = False
def label(id, rows, ci=None):
    url = f"https://github.com/o/r/pull/{len(PRS)+1}"; PRS[url] = {"labels": [], "draft": True}
    bq.sset(id, "pr", url); bq.sset(id, "status", "done"); bq.sset(id, "reviewed-sha", HEAD[0])
    bq.parse_tsv = lambda f: rows if os.path.basename(str(f)) == "queue.tsv" else []
    bq.ci_unexpected_failures = ci or (lambda *a, **k: [])
    with contextlib.redirect_stdout(io.StringIO()): bq.sync_merge_label(id)
    return PRS[url]
bq.sset("rb-gone", "dual-required", "1")
check("a missing queue row keeps the dual requirement", "ready-to-merge" not in label("rb-gone", [])["labels"])
check("a stable head goes green", "ready-to-merge" in label("rb-l1", [item("rb-l1")])["labels"])
def push_during_ci(*a, **k): HEAD[0] = "d" * 40; return []
q = label("rb-l2", [item("rb-l2")], push_during_ci)
check("a push during CI checks gets no green label", "ready-to-merge" not in q["labels"] and q["draft"])
ON_EDIT[0] = lambda: HEAD.__setitem__(0, "e" * 40)
q = label("rb-l3", [item("rb-l3")])
check("a push during the label edit withdraws the green label", "ready-to-merge" not in q["labels"] and q["draft"])
print("FAIL: " + ", ".join(fails) if fails else "all probes passed"); sys.exit(1 if fails else 0)
