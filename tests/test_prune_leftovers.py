"""cw-prune-temp-worktrees: check temp folders, T3 review checkouts, and worktrees made from another clone than the row's repo.
Run: python3 -I tests/test_prune_leftovers.py. Offline: scratch BQ_HOME and agent root, sudo and systemctl are faked."""
import os, sys, json, time, shutil, tempfile, subprocess, importlib.util, atexit
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.path.realpath(tempfile.mkdtemp(prefix="bqleft-")); atexit.register(shutil.rmtree, BASE, True)
home, root = os.path.join(BASE, "home"), os.path.join(BASE, "agent")
for d in ("state", "prompts", "logs", "reports/2026-12-01", "reports/2026-12-20"): os.makedirs(os.path.join(home, d))
json.dump({}, open(os.path.join(home, "settings.json"), "w"))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"))
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
S = sys.modules["bqlib.scheduler"]
bq.DRY = False; bq.AGENT_ROOT = root; bq.agent_git_cmd = lambda a, env=None: ["git"] + list(a)
fails = []
def check(n, ok):
    print(("ok: " if ok else "FAIL: ") + n)
    if not ok: fails.append(n)
def g(d, *a): return subprocess.run(["git", "-C", d, "-c", "user.email=q@x", "-c", "user.name=q"] + list(a), capture_output=True, text=True, check=True).stdout.strip()
now = time.time(); DAY = 86400
def old(p, days): os.utime(p, (now - days * DAY,) * 2)
clones = {}
for r in ("r", "other"):
    c = clones[r] = os.path.join(root, "repos", r); os.makedirs(c); g(c, "init", "-q", "-b", "main")
    open(os.path.join(c, ".gitignore"), "w").write("node_modules/\n"); g(c, "add", "."); g(c, "commit", "-q", "-m", "c0"); g(c, "update-ref", "refs/remotes/t3/pr-1", "HEAD")
    bq.REPOS[r] = {"trunk": "main", "slug": "x/" + r, "path": os.path.join(home, "none")}
os.makedirs(os.path.join(root, "tmp")); os.makedirs(os.path.join(root, "wt"))

units, cwds, logged = set(), {"/"}, []
real_run = subprocess.run
def fake_run(cmd, *a, **k):
    if cmd[0] == "systemctl": return subprocess.CompletedProcess(cmd, 0, "".join(f"{u}.service loaded active running x\n" for u in units), "") if units is not None else subprocess.CompletedProcess(cmd, 1, "", "no bus")
    if cmd[:3] == ["sudo", "-n", "find"]: return subprocess.CompletedProcess(cmd, 1, "".join(c + "\n" for c in (cwds or ())), "")
    if cmd[:3] == ["sudo", "-n", "-u"]: return real_run(cmd[4:], *a, **k)
    return real_run(cmd, *a, **k)
S.subprocess.run = fake_run; S.log = logged.append

def status(id, st, minutes):
    d = os.path.join(home, "state", id); os.makedirs(d, exist_ok=True); p = os.path.join(d, "status"); open(p, "w").write(st); os.utime(p, (now - minutes * 60,) * 2)
def tmpdir(name, days=0):
    p = os.path.join(root, "tmp", name); os.makedirs(os.path.join(p, "junk")); open(os.path.join(p, "junk", "f"), "w").write("x"); old(p, days); return p
seq = [0]
def review(days, report=True, extra=None, clone="r"):
    seq[0] += 1; c = clones[clone]; g(c, "commit", "-q", "--allow-empty", "-m", f"h{seq[0]}"); sha = g(c, "rev-parse", "HEAD")
    if extra != "unpushed": g(c, "update-ref", f"refs/remotes/t3/pr-{100 + seq[0]}", sha)
    name = f"t3rev-{100 + seq[0]}-{sha[:8]}"; wt = os.path.join(root, "wt", name); g(c, "worktree", "add", "-q", "--detach", wt, sha)
    g(c, "reset", "-q", "--hard", "HEAD~1")
    if report: p = os.path.join(home, "reports", "2026-12-01", name + ".md"); open(p, "w").write("REVIEW x blocking=0\n"); old(p, days)
    if extra == "dirty": open(os.path.join(wt, ".gitignore"), "a").write("x\n")
    if extra == "untracked": open(os.path.join(wt, "notes.md"), "w").write("x\n")
    if extra == "ignored": os.makedirs(os.path.join(wt, "node_modules")); open(os.path.join(wt, "node_modules", "a"), "w").write("x")
    if extra == "running": open(os.path.join(home, "reports", "2026-12-20", name + ".md.tmp"), "w").write("")
    tmpdir(name); return name

item = {"repo": "r", "base": "@trunk", "model": "opus", "prompt_file": "p.md", "areas": "x/", "depends": "-", "commit_subject": "x", "title": "x", "adopt": "-", "kind": "code", "review_model": "-"}
status("ended", "done", 60); status("just", "done", 2); status("runs", "implementing", 600); status("unit", "failed", 60); status("shell", "failed", 60)
for n in ("ended", "just", "runs", "unit", "shell", "queued"): tmpdir("verify-" + n, 30)
tmpdir("verify-gone-old", 30); tmpdir("verify-gone-new", 2); tmpdir("something-else", 90)
os.symlink(home, os.path.join(root, "tmp", "verify-link"))
units.add("bqv-verify-unit"); cwds.add(os.path.join(root, "tmp", "verify-shell", "junk"))
R = {k: review(*a) for k, a in dict(due=(9,), ignored=(9, True, "ignored"), other=(9, True, None, "other"), recent=(3,), noreport=(9, False), dirty=(9, True, "dirty"),
     untracked=(9, True, "untracked"), unpushed=(9, True, "unpushed"), running=(9, True, "running"), unit=(9,), shell=(9,), keep=(9,)).items()}
units.add("bqa-" + R["unit"]); cwds.add(os.path.join(root, "wt", R["shell"], "docs")); bq.SETTINGS["worktree_keep"] = [R["keep"]]
hand = os.path.join(root, "wt", "w12-by-hand"); g(clones["r"], "worktree", "add", "-q", "--detach", hand, "main")

items = [dict(item, id=i) for i in ("ended", "just", "runs", "unit", "shell", "queued")]
# a worktree made in the clone `other` whose row now names the repo `r` (the hourly "is not a working tree" of 25 Dec)
moved = os.path.join(root, "wt", "bq-moved"); g(clones["other"], "worktree", "add", "-q", "-b", "queue/moved", moved, "main")
stuck = os.path.join(root, "wt", "bq-stuck"); g(clones["other"], "worktree", "add", "-q", "-b", "queue/stuck", stuck, "main"); g(clones["other"], "worktree", "lock", stuck)
for i in ("moved", "stuck"):
    status(i, "done", 60); items.append(dict(item, id=i)); d = os.path.join(home, "state", i)
    for f, v in (("wt-started", os.path.join(root, "wt", "bq-" + i)), ("pr", "https://github.com/x/r/pull/1"), ("pr-closed-at", "2026-12-01T10:00:00Z")): open(os.path.join(d, f), "w").write(v)
g(clones["other"], "worktree", "unlock", stuck); real_git = S.git
S.git = lambda wt, *a, **k: subprocess.CompletedProcess(a, 128, "", "fatal: planted") if a[:2] == ("worktree", "remove") and a[-1] == stuck else real_git(wt, *a, **k)

def snap(): return sorted(os.listdir(os.path.join(root, "wt"))), sorted(os.listdir(os.path.join(root, "tmp")))
def run(apply): return {p["id"]: (p["action"], p["why"]) for p in S.prune_worktrees(items, apply=apply, force=True)}
due_t = {R[k] for k in ("due", "ignored", "other")}; due_c = {"verify-ended"}
before = snap(); plan = run(False)
check("dry run removes nothing", snap() == before)
check("dry run lists exactly the due review checkouts and the moved worktree", {i for i, a in plan.items() if a[0] == "remove"} == due_t | {"moved", "stuck"})
check("dry run lists exactly the due check temp folders", {i for i, a in plan.items() if a[0] == "remove-temp"} == due_c)
for k, why in dict(recent="reviewed 3.0 of 7 days ago", noreport="no review report", dirty="uncommitted or untracked files", untracked="uncommitted or untracked files",
                   unpushed="its commit is on no remote ref", running="its review is running", unit="in use", shell="in use", keep="settings worktree_keep").items():
    check(f"review checkout kept: {k}", plan[R[k]][0] in ("keep", "wait") and plan[R[k]][1] == why)
for n, why in {"just": "item ended minutes ago", "runs": "item is implementing", "unit": "in use", "shell": "in use", "queued": "item is queued", "gone-new": "no state of such an item", "gone-old": "no state of such an item"}.items():
    check(f"check temp folder kept: {n}", plan["verify-" + n][0] in ("keep", "wait") and plan["verify-" + n][1] == why)
check("nothing else is looked at", not {"something-else", "verify-link", "w12-by-hand"} & set(plan))
for nm, bad in (("systemd does not answer", "units"), ("processes cannot be read", "cwds")):
    keep = globals()[bad]; globals()[bad] = None; p2 = S.prune_leftovers(items, True, now, 7 * DAY); globals()[bad] = keep
    check(f"{nm}: everything is kept", p2 and all(p["action"] == "keep" for p in p2) and snap() == before)
p3 = S.prune_leftovers(items, True, now, 7 * DAY, budget_s=-1)
check("a pass over its time limit removes nothing more", snap() == before and {p["id"] for p in p3 if p["why"] == "time limit of this pass"} >= due_t | due_c)
logged.clear(); plan = run(True)
gone_t = {n for n in before[0] if n not in snap()[0]}; gone_c = {n for n in before[1] if n not in snap()[1]}
check("removed: the due checkouts and the moved worktree, nothing else", gone_t == due_t | {"bq-moved"})
check("removed: the due temp folders and those of the removed checkouts", gone_c == due_c | due_t)
check("the clones know no removed checkout any more", all(n not in g(c, "worktree", "list") for n in due_t | {"bq-moved"} for c in clones.values()))
check("the moved row's branch is kept", g(clones["other"], "rev-parse", "--verify", "-q", "refs/heads/queue/moved"))
check("one summary line", sum(l == "worktree prune: removed 3 review checkout(s) and 1 check temp folder(s)" for l in logged) == 1)
again = run(True); again = run(True)
check("a failing removal is logged once and stays in the plan", again["stuck"] == ("failed", "fatal: planted") and sum("stuck: worktree remove failed" in l for l in logged) == 1)
bq.SETTINGS["worktree_keep"] = ["*"]
check("worktree_keep ['*'] keeps everything", not any(a[0].startswith("remove") for a in run(True).values()))
print("FAIL: " + ", ".join(fails) if fails else "all leftover prune probes passed"); sys.exit(1 if fails else 0)
