"""queue-09-worktree-sync (T3 t232, 11 Dec 2026): a reused worktree starts from origin/<branch>. Run: python3 -I tests/test_worktree_sync.py

The incident: a continuation item started in another item's worktree, still at 31c443d, while origin/<branch> had T3's hand
merge 1632c71; prepare_wt took that worktree with no fetch and no check, and push() re-committed the stale tree on top of
origin, undoing the merge in the tree. Every probe uses scratch git repos with a bare "origin" (no network):
 (a) a continuation in another item's worktree that is behind origin ends at origin's head, no commit is made;
 (b) the same with a local unpushed commit: the start is aborted and the commit is still there;
 (c) the same with an uncommitted tracked change (and, separately, an untracked file): aborted, the change is still there;
 (d) the exact incident: stale worktree + hand-pushed merge on origin + push(): origin's tree is unchanged, no new commit;
     also with the new prepare_wt in front: the worktree is synced and push() has nothing to re-commit;
 (e) the branch fetch fails (unreachable origin, or a ref that cannot be updated): no agent is started.
Plus: an item's own worktree from an interrupted run keeps its unpushed work (the resume) and is fast-forwarded, a diverged
one is aborted, an adopted worktree is synced, and the push repair of an agent's own amend in this run still works."""
import os, sys, tempfile, importlib.util, json, subprocess, shutil
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqwtsync-")
for d in ("state", "prompts"): os.makedirs(os.path.join(home, d))
json.dump({}, open(os.path.join(home, "settings.json"), "w"))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0")
for k in [k for k in os.environ if k.startswith("GIT_")]: del os.environ[k]   # no hook or caller git state leaks into the probes
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.DRY = False   # the real git paths; nothing here talks to GitHub (no item has a PR, so no label call)
bq.resolve_model = lambda m: {"runner": "claude", "model": "opus", "key": "opus"}
fails = []
def check(name, cond):
    if not cond: fails.append(name)
def g(d, *a): return subprocess.run(["git", "-C", d] + list(a), capture_output=True, text=True, check=True).stdout.strip()
def ident(d, who="q"): g(d, "config", "user.email", f"{who}@x"); g(d, "config", "user.name", who)
def commit(d, f, text, msg):
    open(os.path.join(d, f), "w").write(text); g(d, "add", f); g(d, "commit", "-q", "-m", msg); return g(d, "rev-parse", "HEAD")
def tip(remote, ref="b"): return g(remote, "rev-parse", f"refs/heads/{ref}")
def count(remote, ref="b"): return int(g(remote, "rev-list", "--count", f"refs/heads/{ref}"))

def world(tag):
    """origin (bare) with main and b; the runner's clone `repo`; item A's worktree of b (pushed, at c1); a T3 clone."""
    base = tempfile.mkdtemp(prefix=f"bqwt-{tag}-"); P = lambda *x: os.path.join(base, *x)
    origin, seed, repo, wtA, t3 = P("origin.git"), P("seed"), P("repo"), P("wtA"), P("t3")
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", origin], check=True)
    subprocess.run(["git", "clone", "-q", origin, seed], check=True, capture_output=True); ident(seed)
    g(seed, "checkout", "-q", "-b", "main"); commit(seed, "f", "0\n", "c0"); g(seed, "push", "-q", "origin", "main")
    g(seed, "checkout", "-q", "-b", "b"); c1 = commit(seed, "a", "A\n", "A: c1"); g(seed, "push", "-q", "origin", "b")
    g(seed, "checkout", "-q", "main"); commit(seed, "m", "main work\n", "main: m1"); g(seed, "push", "-q", "origin", "main")
    subprocess.run(["git", "clone", "-q", origin, repo], check=True, capture_output=True); ident(repo)
    g(repo, "worktree", "add", "-q", "-b", "b", wtA, "origin/b")
    subprocess.run(["git", "clone", "-q", "-b", "b", origin, t3], check=True, capture_output=True); ident(t3, "t3")
    name = "r-" + tag; bq.REPOS[name] = {"trunk": "main", "slug": "x/y", "path": repo}
    return dict(base=base, origin=origin, repo=repo, wtA=wtA, t3=t3, c1=c1, name=name)
def t3_merge_main(w):
    """T3 merges main into b by hand and pushes the merge (what happened on 11 Dec)."""
    g(w["t3"], "fetch", "-q", "origin"); g(w["t3"], "merge", "-q", "--no-ff", "-m", "T3: merge main into b", "origin/main")
    g(w["t3"], "push", "-q", "origin", "b"); return g(w["t3"], "rev-parse", "HEAD")
def item(w, id, adopt="-"):
    """A continuation item on branch b whose own worktree path was never made, so prepare_wt finds A's worktree of b."""
    for f in ("wt-started", "pushed-sha", "run-base", "status", "note"):
        try: os.remove(os.path.join(bq.sdir(id), f))
        except FileNotFoundError: pass
    bq.sset(id, "branch", "b")
    if adopt == "-": bq.sset(id, "wt-started", os.path.join(w["base"], "never-made-" + id))
    return {"id": id, "repo": w["name"], "base": "@trunk", "model": "opus", "prompt_file": "p.md", "areas": "x", "depends": "-",
            "commit_subject": "x", "title": "x", "adopt": adopt, "kind": "code"}
def aborted(it, resume=False):
    try: bq.prepare_wt(it, "main", resume); return False
    except bq.StartAborted: return True

# (a) behind origin: synced to origin's head, nothing committed
w = world("a"); m = t3_merge_main(w); n0 = count(w["origin"])
wt, br = bq.prepare_wt(item(w, "q09-a"), "main", False)
check("(a) the continuation got A's worktree of b", (os.path.realpath(wt), br) == (os.path.realpath(w["wtA"]), "b"))
check("(a) worktree ends at origin head", g(wt, "rev-parse", "HEAD") == m == tip(w["origin"]))
check("(a) no commit created (origin and worktree)", count(w["origin"]) == n0 and int(g(wt, "rev-list", "--count", "HEAD")) == n0)
check("(a) the worktree is clean", g(wt, "status", "--porcelain") == "")
check("(a) run-base records the synced head", bq.sget("q09-a", "run-base") == m)
# (a') already at origin's head: nothing to do, no error
check("(a') up to date starts", bq.prepare_wt(item(w, "q09-a2"), "main", False)[0] == wt and g(wt, "rev-parse", "HEAD") == m)
# (a'') an adopted worktree (the isdir branch) is synced the same way
w = world("a3"); m = t3_merge_main(w)
wt, br = bq.prepare_wt(item(w, "q09-a3", adopt=w["wtA"] + "|b"), "main", False)
check("(a'') adopted worktree synced to origin head", g(wt, "rev-parse", "HEAD") == m and br == "b")

# (b) a local unpushed commit: aborted, the commit is still there
w = world("b"); m = t3_merge_main(w); loc = commit(w["wtA"], "a", "A local\n", "A: unpushed")
check("(b) start aborted", aborted(item(w, "q09-b")))
check("(b) local commit still checked out", g(w["wtA"], "rev-parse", "HEAD") == loc)
check("(b) origin untouched", tip(w["origin"]) == m)
check("(b) no run-base recorded for the aborted start", bq.sget("q09-b", "run-base") is None)
# (b') same, even when origin did not move (the commit would be another item's unpushed work)
w = world("b2"); loc = commit(w["wtA"], "a", "A local\n", "A: unpushed")
check("(b') local commit, origin not moved: aborted", aborted(item(w, "q09-b2")) and g(w["wtA"], "rev-parse", "HEAD") == loc)

# (c) an uncommitted tracked change: aborted, the change is still there
w = world("c"); t3_merge_main(w); open(os.path.join(w["wtA"], "a"), "w").write("edited, not committed\n")
check("(c) start aborted", aborted(item(w, "q09-c")))
check("(c) change still there", open(os.path.join(w["wtA"], "a")).read() == "edited, not committed\n" and g(w["wtA"], "rev-parse", "HEAD") == w["c1"])
# (c') a staged change counts too
w = world("c2"); t3_merge_main(w); open(os.path.join(w["wtA"], "a"), "w").write("staged\n"); g(w["wtA"], "add", "a")
check("(c') staged change: aborted, still staged", aborted(item(w, "q09-c2")) and g(w["wtA"], "diff", "--cached", "--name-only") == "a")
# (c'') an untracked file that is not ignored: aborted; an ignored one is fine
w = world("c3"); m = t3_merge_main(w); open(os.path.join(w["wtA"], "scratch.txt"), "w").write("keep me\n")
check("(c'') untracked file: aborted, file kept", aborted(item(w, "q09-c3")) and open(os.path.join(w["wtA"], "scratch.txt")).read() == "keep me\n")
os.remove(os.path.join(w["wtA"], "scratch.txt"))
open(os.path.join(w["repo"], ".git", "info", "exclude"), "a").write("node_modules/\n")
os.makedirs(os.path.join(w["wtA"], "node_modules")); open(os.path.join(w["wtA"], "node_modules", "x"), "w").write("dep\n")
check("(c'') ignored files do not block, and survive the sync", bq.prepare_wt(item(w, "q09-c3"), "main", False)[0] and
      g(w["wtA"], "rev-parse", "HEAD") == m and os.path.exists(os.path.join(w["wtA"], "node_modules", "x")))

# (d) the exact incident: A's worktree at c1, T3's merge on origin, a continuation item that used the stale tree, push()
w = world("d"); m = t3_merge_main(w); tree = g(w["origin"], "rev-parse", "b^{tree}"); n0 = count(w["origin"])
it = item(w, "q09-d"); bq.sset(it["id"], "run-base", w["c1"])   # what the old prepare_wt left: the run started at stale c1
for mine in (m, None):   # m: the remote tip looks like the runner's own push, the condition the old repair accepted
    if mine: bq.sset(it["id"], "pushed-sha", mine)
    else: os.remove(os.path.join(bq.sdir(it["id"]), "pushed-sha"))
    check(f"(d) push refused (pushed-sha {'= origin' if mine else 'unset'})", not bq.push(it, w["wtA"], "b"))
    check(f"(d) origin tree and tip unchanged (pushed-sha {'= origin' if mine else 'unset'})",
          (tip(w["origin"]), g(w["origin"], "rev-parse", "b^{tree}"), count(w["origin"])) == (m, tree, n0))
    check(f"(d) no new commit in the worktree (pushed-sha {'= origin' if mine else 'unset'})", g(w["wtA"], "rev-parse", "HEAD") == w["c1"])
# (d) with an agent commit made on the stale tree: still refused, the agent's commit stays local for a hand merge
bq.sset(it["id"], "pushed-sha", m); x = commit(w["wtA"], "a", "agent on stale tree\n", "B: work on the stale tree")
check("(d) agent commit on a stale tree: push refused", not bq.push(it, w["wtA"], "b"))
check("(d) agent commit on a stale tree: origin unchanged, commit kept", tip(w["origin"]) == m and g(w["wtA"], "rev-parse", "HEAD") == x)
# (d') the same incident with the new prepare_wt in front: synced, push has nothing to re-commit
w = world("d2"); m = t3_merge_main(w); tree = g(w["origin"], "rev-parse", "b^{tree}"); n0 = count(w["origin"])
it = item(w, "q09-d2"); wt, br = bq.prepare_wt(it, "main", False)
check("(d') prepare_wt synced the stale worktree to the merge", g(wt, "rev-parse", "HEAD") == m)
check("(d') push with nothing new succeeds and changes nothing", bq.push(it, wt, br) and
      (tip(w["origin"]), g(w["origin"], "rev-parse", "b^{tree}"), count(w["origin"])) == (m, tree, n0))
y = commit(wt, "n", "continuation work\n", "B: continuation work")
check("(d') the continuation's own commit lands on top of the merge", bq.push(it, wt, br) and tip(w["origin"]) == y and
      g(w["origin"], "rev-parse", "b^1") == m)

# (e) the branch fetch fails: no start, no agent, nothing changed
started = []
bq.run_agent = lambda *a, **k: started.append(a) or (True, "")
w = world("e"); m = t3_merge_main(w); it = item(w, "q09-e")
_real_git = bq.git
def offline_git(wt, *a, check=False):   # origin unreachable for the branch (the trunk fetch before it worked)
    if a[:1] == ("fetch",) and any("refs/heads/b" in x for x in a) or a[:1] == ("ls-remote",):
        r = subprocess.CompletedProcess(["git"] + list(a), 128, "", "fatal: unable to access origin: Could not resolve host")
        if check: raise RuntimeError(r.stderr)
        return r
    return _real_git(wt, *a, check=check)
bq.git = offline_git
try: bq.run_item(it)
finally: bq.git = _real_git
check("(e) unreachable origin: item failed with a start-aborted note", bq.status("q09-e") == "failed" and
      (bq.sget("q09-e", "note") or "").startswith("start aborted") and "fetch" in bq.sget("q09-e", "note"))
check("(e) unreachable origin: no agent started", started == [])
check("(e) unreachable origin: worktree untouched", g(w["wtA"], "rev-parse", "HEAD") == w["c1"])
# (e') a real failed fetch: origin/b cannot be updated (a stale lock), the branch exists on origin
w = world("e2"); m = t3_merge_main(w); it = item(w, "q09-e2")
open(os.path.join(w["repo"], ".git", "refs", "remotes", "origin", "b.lock"), "w").close()
bq.run_item(it)
check("(e') failed fetch: item failed, no agent, worktree untouched", bq.status("q09-e2") == "failed" and started == [] and
      "fetch" in (bq.sget("q09-e2", "note") or "") and g(w["wtA"], "rev-parse", "HEAD") == w["c1"])
# (e'') the branch is not on origin: another item's worktree cannot be shown to be current
w = world("e3"); g(w["repo"], "worktree", "add", "-q", "-b", "gone", os.path.join(w["base"], "wtG"), "origin/main")
it = item(w, "q09-e3"); bq.sset(it["id"], "branch", "gone")
check("(e'') branch missing on origin: aborted for another item's worktree", aborted(it))

# own worktree of an interrupted earlier run (resume): unpushed work is what the resume continues, so it is kept
w = world("o"); it = item(w, "q09-o"); bq.sset(it["id"], "wt-started", w["wtA"])
loc = commit(w["wtA"], "a", "own unpushed\n", "A: own unpushed"); open(os.path.join(w["wtA"], "f"), "w").write("own edit\n")
check("(own) unpushed commit and edit kept on resume", bq.prepare_wt(it, "main", True)[0] == w["wtA"] and
      g(w["wtA"], "rev-parse", "HEAD") == loc and open(os.path.join(w["wtA"], "f")).read() == "own edit\n")
check("(own) the same worktree is not 'own' for a first run", aborted(it, resume=False))
w = world("o2"); it = item(w, "q09-o2"); bq.sset(it["id"], "wt-started", w["wtA"]); m = t3_merge_main(w)
open(os.path.join(w["wtA"], "a"), "w").write("own edit\n")
check("(own) behind with an edit a fast-forward keeps: fast-forwarded, edit kept", bq.prepare_wt(it, "main", True) and
      g(w["wtA"], "rev-parse", "HEAD") == m and open(os.path.join(w["wtA"], "a")).read() == "own edit\n")
w = world("o3"); it = item(w, "q09-o3"); bq.sset(it["id"], "wt-started", w["wtA"]); m = t3_merge_main(w)
loc = commit(w["wtA"], "a", "own unpushed\n", "A: own unpushed")
check("(own) diverged from origin: aborted, commit kept", aborted(it, resume=True) and g(w["wtA"], "rev-parse", "HEAD") == loc)

# the push repair still works for an agent that rewrote its own commit in this run (rev-bq-03 bq3-004), and says so
w = world("r"); it = item(w, "q09-r"); bq.sset(it["id"], "wt-started", w["wtA"])
wt, br = bq.prepare_wt(it, "main", True); y = commit(wt, "n", "1\n", "B: work")
check("(repair) first push", bq.push(it, wt, br) and tip(w["origin"]) == y and bq.sget(it["id"], "run-base") == y)
open(os.path.join(wt, "n"), "w").write("2\n"); g(wt, "commit", "-q", "-a", "--amend", "--no-edit"); final = g(wt, "rev-parse", "HEAD^{tree}")
check("(repair) own amend in this run is re-committed on top", bq.push(it, wt, br) and g(w["origin"], "rev-parse", "b^{tree}") == final and
      g(w["origin"], "rev-parse", "b^1") == y)
check("(repair) the log says it was this run's own rewrite", "rewrote its own commits in this run" in open(os.path.join(home, "logs", "runner.log")).read())

for d in (home,): shutil.rmtree(d, ignore_errors=True)
print("FAIL: " + ", ".join(fails) if fails else "all worktree-sync probes passed"); sys.exit(1 if fails else 0)
