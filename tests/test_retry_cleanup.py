"""queue-09-retry-cleanup-docs (owner Q3 8 Dec 2026, research-12 F10/F12/F13/F16). Run: python3 -I tests/test_retry_cleanup.py

Dry runs in scratch homes only (BQ_HOME=<tmpdir> BQ_DRY=1), scratch git repos, no network, nothing posted:
 (1) `bqueue retry <id>` through the real CLI: a failed and a no-changes item are queued again, their status/note/end moved
     to state/<id>/history/<stamp>.*, who/when/why logged (history/retries.log and runner.log), branch/PR/worktree/fix-rounds
     kept; every other status, a held or unknown id and a secret-blocked item are refused with nothing changed.
 (2) worktree prune: a clean worktree of an ended item whose PR merged or closed more than worktree_keep_days ago is removed
     (a dry run only lists it), one with uncommitted or untracked files is never removed, settings worktree_keep opts out, an
     open PR or a recent end waits, and `bqueue worktrees` without --apply removes nothing.
 (3) logs/runner.log rotates at log_rotate_mb and keeps log_keep old files.
 (4) the dead settings max_parallel / opencode_usage_pause_pct are gone from the code."""
import os, sys, tempfile, importlib.util, json, subprocess, shutil, time, glob
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BQ = os.path.join(ROOT, "bqueue.py")
fails = []
def check(name, cond):
    if not cond: fails.append(name)
for k in [k for k in os.environ if k.startswith("GIT_")]: del os.environ[k]

def scratch_home(settings=None):
    home = tempfile.mkdtemp(prefix="bq09-")
    for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
    shutil.copy(os.path.join(ROOT, "models.json"), home)
    if os.path.isdir(os.path.join(ROOT, "templates")): shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
    json.dump(settings or {}, open(os.path.join(home, "settings.json"), "w"))
    json.dump({"r": {"trunk": "main", "slug": "x/y", "path": os.path.join(home, "no-repo")}}, open(os.path.join(home, "repos.json"), "w"))
    open(os.path.join(home, "prompts", "p.md"), "w").write("do the thing\n")
    return home
def row(id, kind="code"):
    return "\t".join([id, "r", "@trunk", "opus", "p.md", "x/", "-", f"queue({id}): x", "t " + id, "-", kind])
def env_for(home):
    return dict(os.environ, BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "Q.md"), BQ_STUB_SECONDS="0")
def cli(home, *args):
    return subprocess.run([sys.executable, "-I", BQ] + list(args), capture_output=True, text=True, env=env_for(home), cwd=home, timeout=120)
def st(home, id, key):
    try: return open(os.path.join(home, "state", id, key)).read().strip()
    except FileNotFoundError: return None
def put(home, id, key, val, age=None):
    d = os.path.join(home, "state", id); os.makedirs(d, exist_ok=True); f = os.path.join(d, key)
    open(f, "w").write(val + "\n")
    if age is not None: t = time.time() - age; os.utime(f, (t, t))

# ---------- (1) bqueue retry ----------
home = scratch_home()
ids = ["q-failed", "q-nochg", "q-done", "q-blocked", "q-impl", "q-queued", "q-secret", "q-fresh"]
open(os.path.join(home, "queue.tsv"), "w").write("#" + "\t".join(["id"]) + "\n" + "\n".join(row(i) for i in ids) + "\n")
open(os.path.join(home, "queue-held.tsv"), "w").write(row("q-held") + "\n")
pr = "https://github.com/x/y/pull/7"
for id, s, note in [("q-failed", "failed", "push failed"), ("q-nochg", "no-changes", "no commits made"), ("q-done", "done", "clean after review round 0"),
                    ("q-blocked", "done-blocked", "review still blocking"), ("q-impl", "implementing", ""), ("q-secret", "failed", "possible secret in transcript: 1 file")]:
    put(home, id, "status", s, age=600); put(home, id, "note", note, age=600); put(home, id, "end", "2026-12-12 01:00 CET", age=590)
put(home, "q-held", "status", "failed", age=600)
put(home, "q-secret", "secret-hit", "x\tlogs/q-secret/implement.json\tkind")
put(home, "q-failed", "branch", "queue/q-failed-2026-12-11"); put(home, "q-failed", "pr", pr)
put(home, "q-failed", "wt-started", "/srv/bark-work/wt/bq-q-failed"); put(home, "q-failed", "pushed-sha", "a" * 40)
put(home, "q-failed", "fix-rounds", "1"); put(home, "q-failed", "claimed", "queue-runner 2026-12-11 23:00 CET")
put(home, "q-fresh", "status", "failed")   # just ended, no end marker yet: the worker may still be cleaning up
before = {id: sorted(os.listdir(os.path.join(home, "state", id))) for id in os.listdir(os.path.join(home, "state"))}

r = cli(home, "retry", "q-failed", "--by", "tester", "--note", "transient push failure (GitHub 502)")
check("(1) retry of a failed item exits 0", r.returncode == 0)
check("(1) status, note and end moved away: the item reads as queued", all(st(home, "q-failed", k) is None for k in ("status", "note", "end")))
hd = os.path.join(home, "state", "q-failed", "history")
arch = sorted(os.listdir(hd)) if os.path.isdir(hd) else []
stamps = {f.rsplit(".", 1)[0] for f in arch if f != "retries.log"}
check("(1) one timestamped archive set in history/", len(stamps) == 1 and {f"{s}.{k}" for s in stamps for k in ("status", "note", "end")} <= set(arch))
s0 = next(iter(stamps)) if stamps else "?"
check("(1) archived status and note keep their text", st(home, "q-failed", f"history/{s0}.status") == "failed" and st(home, "q-failed", f"history/{s0}.note") == "push failed")
rl = st(home, "q-failed", "history/retries.log") or ""
check("(1) retries.log names who, the old status and why", "\ttester\tfailed\t" in rl and "GitHub 502" in rl and "push failed" in rl)
log = open(os.path.join(home, "logs", "runner.log")).read() if os.path.exists(os.path.join(home, "logs", "runner.log")) else ""
check("(1) runner.log records the retry with who", "q-failed: retry by tester" in log and "queued again" in log)
check("(1) branch, PR, worktree, pushed head and fix-rounds kept (the item resumes)",
      (st(home, "q-failed", "branch"), st(home, "q-failed", "pr"), st(home, "q-failed", "wt-started"), st(home, "q-failed", "pushed-sha"), st(home, "q-failed", "fix-rounds"))
      == ("queue/q-failed-2026-12-11", pr, "/srv/bark-work/wt/bq-q-failed", "a" * 40, "1"))
check("(1) QUEUE.md shows it queued again", "| q-failed | queued |" in open(os.path.join(home, "Q.md")).read())
check("(1) the message says it resumes", "resumes" in r.stdout)

r = cli(home, "retry", "q-nochg")
check("(1) retry of a no-changes item exits 0", r.returncode == 0 and st(home, "q-nochg", "status") is None)
rl = st(home, "q-nochg", "history/retries.log") or ""
check("(1) without --by the login is logged", rl.split("\t")[1:3] == [os.environ.get("SUDO_USER") or __import__("getpass").getuser(), "no-changes"])

# a second retry of the same item later gets its own archive set (no overwrite)
put(home, "q-failed", "status", "failed", age=600); put(home, "q-failed", "note", "pr create failed", age=600); put(home, "q-failed", "end", "x", age=590)
r = cli(home, "retry", "q-failed", "--by", "t3")
arch2 = {f.rsplit(".", 1)[0] for f in os.listdir(hd) if f != "retries.log"}
check("(1) a second retry keeps the first archive and adds one", r.returncode == 0 and len(arch2) == 2 and st(home, "q-failed", f"history/{s0}.note") == "push failed")
check("(1) retries.log has both retries", len((st(home, "q-failed", "history/retries.log") or "").splitlines()) == 2)

for id, why in [("q-done", "status is 'done'"), ("q-blocked", "status is 'done-blocked'"), ("q-impl", "status is 'implementing'"),
                ("q-queued", "status is 'queued'"), ("q-held", "not in queue.tsv"), ("q-nope", "not in queue.tsv"),
                ("q-secret", "secret-clear q-secret"), ("q-fresh", "try again")]:
    snap = sorted(os.listdir(os.path.join(home, "state", id))) if os.path.isdir(os.path.join(home, "state", id)) else None
    r = cli(home, "retry", id)
    check(f"(1) retry of {id} refused (exit 2)", r.returncode == 2)
    check(f"(1) retry of {id} says why", why in r.stdout)
    check(f"(1) retry of {id} changed nothing", snap == (sorted(os.listdir(os.path.join(home, "state", id))) if os.path.isdir(os.path.join(home, "state", id)) else None))
check("(1) refused items keep their status", (st(home, "q-done", "status"), st(home, "q-impl", "status"), st(home, "q-secret", "status")) == ("done", "implementing", "failed"))

# ---------- (2) worktree prune ----------
home2 = scratch_home({"worktree_keep_days": 7, "worktree_keep": ["q-keep*"]})
os.environ.update(env_for(home2))
spec = importlib.util.spec_from_file_location("bq", BQ)
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
root = tempfile.mkdtemp(prefix="bq09-agent-"); bq.AGENT_ROOT = root   # runner-made worktrees live in <AGENT_ROOT>/wt/bq-<id>
real_agent_git = bq.agent_git_cmd
bq.agent_git_cmd = lambda a: ["false"]   # first: a git status that fails (sudo refused, broken worktree) keeps the worktree
def g(d, *a): return subprocess.run(["git", "-C", d] + list(a), capture_output=True, text=True, check=True).stdout.strip()
repo = os.path.join(root, "repos", "r"); os.makedirs(repo)
g(repo, "init", "-q", "-b", "main"); g(repo, "config", "user.email", "q@x"); g(repo, "config", "user.name", "q")
open(os.path.join(repo, ".gitignore"), "w").write("node_modules/\n"); g(repo, "add", "."); g(repo, "commit", "-q", "-m", "c0")
bq.REPOS["r"] = {"trunk": "main", "slug": "x/y", "path": os.path.join(home2, "no-such-live-repo")}
old_closed = "2026-11-01T10:00:00Z"; new_closed = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 86400))
cases = {   # id: (status, pr state for gh, recorded pr-closed-at, kind, extra)
    "q-merged": ("done", None, old_closed, "code", None),           # merged 6 weeks ago, clean: removed
    "q-closed-gh": ("done", "CLOSED", None, "code", None),          # closed, known only from gh: removed after the gh read
    "q-dirty": ("done", None, old_closed, "code", "dirty"),         # uncommitted change: never removed
    "q-untracked": ("done", None, old_closed, "code", "untracked"), # untracked file: never removed
    "q-ignored": ("done", None, old_closed, "code", "ignored"),     # only ignored files (node_modules): clean, removed
    "q-keep-me": ("done", None, old_closed, "code", None),          # settings worktree_keep: kept
    "q-recent": ("done", None, new_closed, "code", None),           # merged yesterday: waits for worktree_keep_days
    "q-open": ("done", "OPEN", None, "code", None),                 # PR still open: waits
    "q-running": ("fix-1", None, old_closed, "code", None),         # unfinished: never touched
    "q-research": ("done", None, None, "research", "old-end"),      # research item ended 30 days ago: removed
}
items = []
for id, (status, ghstate, closed, kind, extra) in cases.items():
    wt = os.path.join(root, "wt", "bq-" + id)
    g(repo, "worktree", "add", "-q", "-b", "queue/" + id, wt, "main")
    if extra == "dirty": open(os.path.join(wt, ".gitignore"), "a").write("x\n")
    if extra == "untracked": open(os.path.join(wt, "new.txt"), "w").write("work\n")
    if extra == "ignored": os.makedirs(os.path.join(wt, "node_modules")); open(os.path.join(wt, "node_modules", "a.js"), "w").write("1\n")
    put(home2, id, "status", status); put(home2, id, "wt-started", wt)
    if kind == "code": put(home2, id, "pr", f"https://github.com/x/y/pull/{len(items) + 1}")
    if closed: put(home2, id, "pr-closed-at", closed)
    if extra == "old-end": put(home2, id, "end", "x", age=30 * 86400)
    items.append({"id": id, "repo": "r", "base": "@trunk", "model": "opus", "prompt_file": "p.md", "areas": "x/", "depends": "-",
                  "commit_subject": "x", "title": "x", "adopt": "-", "kind": kind, "review_model": "-"})
open(os.path.join(home2, "queue.tsv"), "w").write("\n".join(row(it["id"], it["kind"]) for it in items) + "\n")
gh_calls = []
real_sh = bq.sh
def fake_sh(cmd, *a, **k):
    if cmd[:3] == ["gh", "pr", "view"]:
        gh_calls.append(cmd[3]); n = int(cmd[3].rsplit("/", 1)[1]); id = items[n - 1]["id"]
        state = cases[id][1] or "MERGED"
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"state": state, "closedAt": None if state == "OPEN" else old_closed}), "")
    return real_sh(cmd, *a, **k)
bq.sh = fake_sh
wts = {id: os.path.join(root, "wt", "bq-" + id) for id in cases}
want_remove = {"q-merged", "q-closed-gh", "q-ignored", "q-research"}

# (2f) git status fails: kept, never removed (counted as dirty)
bq.DRY = False
plan = bq.prune_worktrees(items, apply=True, force=True)
check("(2f) a failing git status keeps every due worktree", all(os.path.isdir(w) for w in wts.values())
      and all(p["action"] == "keep" and p["why"] == "git status failed" for p in plan if p["id"] in want_remove))
for i in cases:
    try: os.remove(os.path.join(home2, "state", i, "wt-prune-skipped"))
    except FileNotFoundError: pass
    if cases[i][2] is None and i != "q-research":
        try: os.remove(os.path.join(home2, "state", i, "pr-closed-at"))   # the gh read above cached it; (2a) needs it unknown
        except FileNotFoundError: pass
gh_calls.clear(); bq.DRY = True
bq.agent_git_cmd = lambda a: ["git"] + a   # the real one runs git as bark-agent through sudo; the scratch repo is ours

# (2a) dry run (BQ_DRY=1): lists what would go, removes nothing, asks GitHub nothing
plan = bq.prune_worktrees(items, apply=True, force=True)
act = {p["id"]: p["action"] for p in plan}
check("(2a) dry run: removes nothing", all(os.path.isdir(w) for w in wts.values()))
check("(2a) dry run: no gh call", gh_calls == [])
check("(2a) dry run: the due clean worktrees are listed as remove", {i for i, a in act.items() if a == "remove"} == want_remove - {"q-closed-gh"})
check("(2a) dry run: a PR with no recorded close waits", act.get("q-closed-gh") == "wait" and act.get("q-open") == "wait")
check("(2a) dry run: dirty, untracked and worktree_keep are kept", all(act.get(i) == "keep" for i in ("q-dirty", "q-untracked", "q-keep-me")))
check("(2a) dry run: writes no prune state", not any(st(home2, i, "wt-removed") or st(home2, i, "wt-prune-skipped") for i in cases))
check("(2a) the loop's hourly call does nothing in a dry run", bq.prune_worktrees(items) == [])

# (2b) `bqueue worktrees` CLI (dry run) lists and removes nothing
r = cli(home2, "worktrees", "--apply")
check("(2b) bqueue worktrees in a dry run removes nothing", r.returncode == 0 and all(os.path.isdir(w) for w in wts.values()) and "would be removed" in r.stdout)

# (2c) plan only (apply=False) with the gh path on: nothing removed
bq.DRY = False
plan = bq.prune_worktrees(items, apply=False, force=True); act = {p["id"]: p["action"] for p in plan}
check("(2c) apply=False removes nothing", all(os.path.isdir(w) for w in wts.values()))
check("(2c) apply=False: gh read gives the closed PR as remove", act.get("q-closed-gh") == "remove" and act.get("q-open") == "wait")

# (2d) the real removal
plan = bq.prune_worktrees(items, apply=True, force=True); act = {p["id"]: p["action"] for p in plan}
check("(2d) due clean worktrees removed", all(not os.path.exists(wts[i]) for i in want_remove) and {i for i, a in act.items() if a == "removed"} == want_remove)
check("(2d) uncommitted change kept, file intact", os.path.isdir(wts["q-dirty"]) and open(os.path.join(wts["q-dirty"], ".gitignore")).read().endswith("x\n"))
check("(2d) untracked file kept", os.path.isfile(os.path.join(wts["q-untracked"], "new.txt")))
check("(2d) worktree_keep opt-out kept", os.path.isdir(wts["q-keep-me"]) and act.get("q-keep-me") == "keep")
check("(2d) recent merge, open PR and running item kept", all(os.path.isdir(wts[i]) for i in ("q-recent", "q-open", "q-running")))
check("(2d) local branches survive the removal", all(g(repo, "rev-parse", "--verify", "-q", "refs/heads/queue/" + i) for i in want_remove))
check("(2d) removal and skip are recorded", st(home2, "q-merged", "wt-removed") and st(home2, "q-dirty", "wt-prune-skipped"))
check("(2d) open PR not cached as closed", st(home2, "q-open", "pr-closed-at") is None and st(home2, "q-closed-gh", "pr-closed-at") == old_closed)
bq.SETTINGS["worktree_keep"] = ["*"]
check("(2e) worktree_keep ['*'] keeps everything", all(p["action"] == "keep" for p in bq.prune_worktrees(items, apply=False, force=True) if p["id"] in ("q-dirty", "q-recent", "q-keep-me")))
bq.SETTINGS["worktree_keep"] = ["q-keep*"]

# ---------- (3) runner.log rotation ----------
lp = os.path.join(home2, "logs", "rot.log")
for n in range(1, 9):
    open(lp, "w").write(f"gen{n}\n" + "x" * 2000)
    bq.rotate_log(lp, max_mb=0.001, keep=3)
check("(3) rotation keeps exactly log_keep old files", sorted(os.path.basename(p) for p in glob.glob(lp + ".*") if not p.endswith(".lock")) == ["rot.log.1", "rot.log.2", "rot.log.3"])
check("(3) newest rotated file is .1, oldest .3", open(lp + ".1").read().startswith("gen8") and open(lp + ".3").read().startswith("gen6"))
open(lp, "w").write("small\n")
check("(3) under the limit nothing rotates", bq.rotate_log(lp, max_mb=0.001, keep=3) is False and open(lp).read() == "small\n")
bq.SETTINGS["log_rotate_mb"] = 0.001; bq.SETTINGS["log_keep"] = 2
import contextlib, io
with contextlib.redirect_stdout(io.StringIO()):   # log() also prints each line
    for n in range(40): bq.log("line %d %s" % (n, "y" * 100))
rl = os.path.join(home2, "logs", "runner.log")
check("(3) log() rotates runner.log at log_rotate_mb", os.path.exists(rl + ".1") and os.path.exists(rl + ".2") and not os.path.exists(rl + ".3"))
check("(3) the live runner.log stays under the limit plus one line", os.path.getsize(rl) < 1048 + 300)
check("(3) default is 20 MB and 5 files", (bq.DEFAULT_SETTINGS["log_rotate_mb"], bq.DEFAULT_SETTINGS["log_keep"]) == (20, 5))

# ---------- (4) dead settings ----------
# queue-33b: the runner source is bqueue.py (the entry point) and bqlib/*.py, where the code is
_bqfiles = [BQ] + sorted(glob.glob(os.path.join(ROOT, "bqlib", "*.py")))
src = "\n".join(open(p, encoding="utf-8").read() for p in _bqfiles)
check("(4) the runner source read is bqueue.py and bqlib/*.py", len(_bqfiles) > 2 and "DEFAULT_SETTINGS" in src)
check("(4) max_parallel gone from the runner source (bqueue.py, bqlib/*.py)", "max_parallel" not in src.replace("max_parallel / BQ_MAX_PARALLEL", "") and "BQ_MAX_PARALLEL\"" not in src)
check("(4) opencode_usage_pause_pct gone from defaults", "opencode_usage_pause_pct" not in bq.DEFAULT_SETTINGS and "max_parallel" not in bq.DEFAULT_SETTINGS)
check("(4) max_parallel gone from settings.json", "max_parallel" not in json.load(open(os.path.join(ROOT, "settings.json"))))
howto = open(os.path.join(ROOT, "HOWTO.md")).read()
check("(4) HOWTO documents retry, worktrees and rotation", all(s in howto for s in ("bqueue retry", "bqueue worktrees", "worktree_keep", "log_rotate_mb")))
check("(4) HOWTO names the dead settings only in the removal note", howto.count("opencode_usage_pause_pct") == 1 and howto.count("`max_parallel`") == 1
      and "Removed settings" in howto)

if fails:
    print("FAIL:\n  " + "\n  ".join(fails)); sys.exit(1)
print("ok: retry, worktree prune, log rotation, dead settings")
