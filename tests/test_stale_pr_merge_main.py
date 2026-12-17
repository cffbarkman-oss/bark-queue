"""queue-56-stale-pr-merge-main (T3 16 Dec 2026 14:25; Charlie t261u). Run: python3 -I tests/test_stale_pr_merge_main.py

A BLOOM PR whose full CI failed only on stale aggregate registers gets one plain merge of origin/main into its branch, once
main is no longer red, and then goes back through review and a fresh full run. A scratch BQ_HOME; every gh call goes to a
fake gh (FakeGH) that keeps the PR's labels and reads the PR head from a throwaway bare repo "origin"; git runs for real in
throwaway repos (origin, a seed clone, the item's worktree). Probes:
 (1) stale-only run, main green: one merge commit (parents: the reviewed head, then origin/main) pushed, state recorded, one log
     line, full-ci withdrawn before the push, the label stays needs-attention; on the new head the reviewed-sha rule holds it
     for a fresh review and nothing at all is promoted on the old run;
 (2) a second call on the same head (GitHub still shows it) does nothing: no merge, no push, no classifier read, no log line;
 (3) a non-stale failure keeps today's needs-attention exactly (the same note as ci_full_gate); its verdict is cached per run and
     re-read when the run's jobs change (a re-run of the failed jobs);
 (4) a conflicting main: merge aborted, worktree back at the head, nothing pushed, full-ci kept, recorded once;
 (5) REGISTERS-STALE (and MAIN-RED) present: waits without touching git, logs once, then merges when the file is gone;
 (6) a merge that changes .github/: aborted, nothing pushed; so is a rename out of .github/ or a non-ASCII name under it
     (git's default listing hides both from a prefix test), and a file name that is not UTF-8 (the list cannot be read);
 (7) fail closed: dirty worktree, unknown verdict (gh error), no clean review on the head, another repo, main already in the
     branch, a full run still going, a failed push (worktree back at the head; the next loop keeps needs-attention and its
     note, though full-ci is gone);
 (8) only the runner process merges: a label sync from another process (`bqueue labels`, `bqueue secret-clear`) waits."""
import os, sys, tempfile, importlib.util, json, shutil, subprocess
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqq56-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
json.dump({}, open(os.path.join(home, "settings.json"), "w"))
json.dump({"BLOOM": {"path": os.path.join(home, "bloom"), "slug": "o/BLOOM", "trunk": "main", "check": "true"},
           "r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}}, open(os.path.join(home, "repos.json"), "w"))
open(os.path.join(home, "prompts", "p.md"), "w").write("Do the thing.\n")
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0",
                  GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@localhost",
                  GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@localhost")
for k in ("BQ_FIXTURE_PRS", "BQ_DRY_LEAK", "BQ_POLL"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
rspec = importlib.util.spec_from_file_location("regstale_t", os.path.join(ROOT, "hooks", "regstale.py"))
rs = importlib.util.module_from_spec(rspec); rspec.loader.exec_module(rs)
fails = []
def check(name, cond):
    if not cond: fails.append(name)
def g(d, *a, ok=True):
    r = subprocess.run(["git", "-C", d] + list(a), capture_output=True, text=True)
    if ok and r.returncode: raise RuntimeError(f"git {a}: {r.stderr}")
    return r.stdout.strip()
def runlog():
    try: return open(bq.P("logs", "runner.log")).read()
    except OSError: return ""

URL, BR = "https://github.com/o/BLOOM/pull/9", "queue/q56-2026-12-16"
PLANA_YML = "on:\n  pull_request:\n    types: [opened, synchronize, reopened, ready_for_review, labeled]\n# full-ci plan A\n"

# ---- the full run of BLOOM #308's shape: gates (22)/(24) failed in check-all only, two-tier layout ----
S = lambda n, c="success": {"name": n, "status": "completed", "conclusion": c}
GATES_STEPS = [S("Set up job"), S("Run actions/checkout@v4"), S("Run npm ci"), S("Run npm run build"), S("Run npm run check", "failure"),
               S("Run actions/upload-artifact@v4"), S("Post Run actions/checkout@v4"), S("Complete job")]
RAN = [S("Set up job"), S("Run"), S("Complete job")]
def job(n, c="success", steps=None): return {"name": n, "status": "completed", "conclusion": c, "steps": RAN if steps is None else steps}
RED_JOBS = ([job("changes"), job("light", "skipped", [])] + [job(n) for n in ("build (22)", "build (24)", "unit (22)", "unit (24)", "system (22)", "system (24)")]
            + [job("gates (22)", "failure", GATES_STEPS), job("gates (24)", "failure", GATES_STEPS), job("CI result", "failure")])
def gate_log(gates_line, extra=()):
    out = []
    for leg in ("gates (22)", "gates (24)"):
        lines = ["> bark-recon@0.1.0 check", "> node scripts/check-all.mjs", "ok   claims (62ms)", "FAIL index (1359ms)",
                 "package index failed (main mode):",
                 next(p for p in sorted(rs.AGG_PROBLEMS) if "package-index.md is stale" in p),   # the classifier's own form
                 *extra, "failed: " + gates_line, "##[error]Process completed with exit code 1."]
        out += [f"{leg}\tRun npm run check\t2026-12-16T13:58:0{i % 10}.1234567Z {l}" for i, l in enumerate(lines)]
    return "\n".join(out) + "\n"
STALE_LOG = gate_log("index")
REAL_LOG = gate_log("index, claims", ("FAIL claims (40ms)", "  - claim venue-fees has no source"))
check("0 fixture: the real hooks/regstale.py calls the stale log stale-only", rs.verdict(RED_JOBS, STALE_LOG)[0] == "stale-only")
check("0 fixture: ... and the claims failure not", rs.verdict(RED_JOBS, REAL_LOG)[0] == "not")

class R:
    def __init__(s, rc, out="", err=""): s.returncode, s.stdout, s.stderr = rc, out, err
class FakeGH:
    """gh for one PR whose head is origin's branch tip (or `head` when set: GitHub not caught up yet); runs and the failed log
    are set per probe. Every other command runs for real (git), except a `git push` when the probe sets push_rc."""
    def __init__(s, origin, runs=None, jobs=None, log=STALE_LOG, labels=("full-ci",), head=None, log_rc=0):
        s.origin, s.labels, s.head, s.log, s.log_rc = origin, set(labels), head, log, log_rc
        s.runs = runs if runs is not None else [run(555)]
        s.jobs = jobs if jobs is not None else {"555": RED_JOBS}
        s.calls, s.push_rc, s.events = [], None, []
    def pr_head(s): return s.head or g(s.origin, "rev-parse", f"refs/heads/{BR}")
    def __call__(s, cmd, cwd=None, env=None, timeout=300, input=None, ci_dispatch=False):
        cmd = [str(c) for c in cmd]
        if cmd[0] == "git" and "push" in cmd and s.push_rc is not None:
            s.events.append("push"); return R(s.push_rc, "", "remote: rejected (fake)")
        if cmd[0] != "gh":
            if cmd[0] == "git": s.events.append("push" if "push" in cmd else "git " + (cmd[3] if len(cmd) > 3 and cmd[1] == "-C" else cmd[1]))
            return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout, input=input)
        s.calls.append(cmd); a = cmd[1:3]
        if a == ["pr", "view"]:
            return R(0, json.dumps({"state": "OPEN", "isDraft": False, "labels": [{"name": l} for l in sorted(s.labels)],
                                    "headRefOid": s.pr_head(), "mergeStateStatus": "CLEAN", "headRefName": BR}))
        if a == ["pr", "edit"]:
            for i, w in enumerate(cmd):
                if w == "--add-label": s.labels.add(cmd[i + 1])
                if w == "--remove-label": s.labels.discard(cmd[i + 1]); s.events.append("remove " + cmd[i + 1])
            return R(0)
        if a == ["run", "list"]:
            want = cmd[cmd.index("--commit") + 1]
            return R(0, json.dumps([dict(x, headSha=want) for x in s.runs if x.get("_head") in (None, want)]))
        if a == ["run", "view"]:
            if "--log-failed" in cmd: return R(s.log_rc, s.log if s.log_rc == 0 else "", "" if s.log_rc == 0 else "HTTP 502")
            return R(0, json.dumps({"status": "completed", "conclusion": "failure", "jobs": s.jobs.get(cmd[3], [])}))
        return R(0)
    def n_log_reads(s): return sum(1 for c in s.calls if "--log-failed" in c)
def run(rid, status="completed", concl="failure", created="2026-12-16T13:40:00Z", head=None):
    return {"databaseId": rid, "createdAt": created, "status": status, "conclusion": concl, "workflowName": "CI", "event": "pull_request", "_head": head}

def repos(name, main_files=None, branch_files=None, init_files=None):
    """origin (bare), main with one register fragment (and `init_files`), the PR branch with one commit; then main moves
    (`main_files`, the refresh PR by default; a None text deletes the file). The item's worktree is a clone on the branch at the
    reviewed head. Returns (origin, wt, head, main)."""
    base = os.path.join(home, "git", name); os.makedirs(base)
    origin, seed, wt = os.path.join(base, "origin.git"), os.path.join(base, "seed"), os.path.join(base, "wt")
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", origin], check=True)
    subprocess.run(["git", "clone", "-q", origin, seed], check=True, capture_output=True)
    def commit(files, msg):
        for p, t in files.items():
            if t is None: os.remove(os.path.join(seed, p)); continue
            os.makedirs(os.path.dirname(os.path.join(seed, p)) or seed, exist_ok=True); open(os.path.join(seed, p), "w").write(t)
        g(seed, "add", "-A"); g(seed, "commit", "-q", "-m", msg)
    g(seed, "checkout", "-q", "-b", "main")
    first = {"README.md": "registers v1\n", "src/a.txt": "a\n"}; first.update(init_files or {})
    commit(first, "init"); g(seed, "push", "-q", "origin", "main")
    g(seed, "checkout", "-q", "-b", BR)
    commit(branch_files or {"src/b.txt": "pr work\n"}, "queue(q56): pr work"); g(seed, "push", "-q", "origin", BR)
    head = g(seed, "rev-parse", "HEAD")
    g(seed, "checkout", "-q", "main")
    commit(main_files or {"README.md": "registers v2 (refreshed)\n"}, "ci(docs-registers-refresh): render"); g(seed, "push", "-q", "origin", "main")
    main = g(seed, "rev-parse", "HEAD")
    subprocess.run(["git", "clone", "-q", "-b", BR, origin, wt], check=True, capture_output=True)
    return origin, wt, head, main

ITEMS = []
_real_sh = bq.sh
bq.parse_tsv = lambda f: list(ITEMS)
bq.money_item = lambda id, areas=None, head=None: True      # a full-ci PR (money/protected): ci_policy_gate -> ci_full_gate
bq.pr_changed_files = lambda id, head=None: []
bq.m10_seat_on = lambda: False
bq.ci_main_yml = lambda repo: PLANA_YML
bq.DRY = False
bq._IS_RUNNER[0] = True   # these syncs are the runner's own; probe (8) is a sync from another process
def row(id, repo="BLOOM"):
    return {"id": id, "repo": repo, "base": "@trunk", "model": "opus", "prompt_file": "p.md", "areas": "src/", "depends": "-",
            "commit_subject": "queue(<id>): <summary>", "title": "t", "adopt": "-", "kind": "code", "_line": 1}
def fresh(id, wt, head, repo="BLOOM", reviewed=None):
    shutil.rmtree(bq.P("state", id), ignore_errors=True)
    for k, v in (("pr", URL), ("status", "done"), ("reviewed-sha", reviewed or head), ("ci-full-sha", head), ("ci-full-at", "any"),
                 ("wt-started", wt), ("branch", BR), ("pushed-sha", head)):
        bq.sset(id, k, v)
    ITEMS[:] = [row(id, repo)]
def sync(id, gh):
    bq.sh = gh
    try: return bq.sync_merge_label(id)
    finally: bq.sh = _real_sh
def gate(id, gh, head):
    """stale_merge_gate on ci_full_gate's answer, as ci_policy_gate calls it (for the probes that need the gate alone)."""
    bq.sh = gh
    try: return bq.stale_merge_gate(id, bq.item_row(id), URL, head, *bq.ci_full_gate(id, URL, head, "t247", "plan-a"))
    finally: bq.sh = _real_sh
def origin_tip(origin): return g(origin, "rev-parse", f"refs/heads/{BR}")
def clean(wt): return g(wt, "status", "--porcelain") == ""
for f in ("MAIN-RED", "REGISTERS-STALE"):
    if os.path.exists(bq.P(f)): os.remove(bq.P(f))

# ---- (1) stale-only run, main green: one plain merge pushed; the new head goes back to review ----
origin, wt, H, M = repos("p1")
fresh("p1", wt, H)
gh = FakeGH(origin)
n0 = runlog().count("queue-56: full CI run 555")
w = sync("p1", gh)
new = origin_tip(origin)
parents = g(origin, "rev-list", "--parents", "-n", "1", new).split()
check("1 exactly one merge commit pushed: parents are the reviewed head, then origin/main", new != H and parents == [new, H, M])
check("1 the merge is plain: it only brings main's change (README.md), the PR's own file stays",
      g(origin, "diff", "--name-only", H, new) == "README.md" and g(origin, "show", f"{new}:src/b.txt") == "pr work")
check("1 the fake sees the runner's git steps (so probe 5's no-git check can really fail)", {"git fetch", "git merge", "git commit", "push"} <= set(gh.events))
check("1 the worktree is at the pushed merge and clean", g(wt, "rev-parse", "HEAD") == new and clean(wt))
check("1 the label stays needs-attention", w == "needs-attention" and "needs-attention" in gh.labels and "ready-to-merge" not in gh.labels)
check("1 state records the head, so never twice", (bq.sget("p1", "stale-merge-main") or "").startswith(H + " "))
check("1 one log line for the merge", runlog().count("queue-56: full CI run 555") == n0 + 1 and f"pushed {new[:8]}" in runlog())
check("1 full-ci is withdrawn before the push (the new head runs light CI, no full run before its review)",
      "remove full-ci" in gh.events and gh.events.index("remove full-ci") < gh.events.index("push") and "full-ci" not in gh.labels)
note1 = bq.sget("p1", "note") or ""
check("1 the note keeps the full-CI failure and says what the runner did",
      f"full CI on {H[:8]} is not" in note1 and "stale aggregate registers" in note1 and f"pushed {new[:8]}" in note1)
check("1 the old run promotes nothing: reviewed-sha, ci-full-sha and pushed-sha all stay at the old head",
      bq.sget("p1", "reviewed-sha") == H and bq.sget("p1", "ci-full-sha") == H and bq.sget("p1", "pushed-sha") == H)
# the next loop: GitHub shows the merge as the PR head
gh2 = FakeGH(origin, labels=gh.labels, runs=[run(556, status="completed", concl="success", head=new)], jobs={"556": [job(n) for n in bq.CI_FULL_JOBS]})
w2 = sync("p1", gh2)
check("1 new head: needs-attention for a fresh review (by the reviewed-sha rule), never ready-to-merge, even on a green run",
      w2 == "needs-attention" and "new commits since the last review" in (bq.sget("p1", "note") or "") and "ready-to-merge" not in gh2.labels)
check("1 new head: no second merge, no full-CI request before its own review",
      origin_tip(origin) == new and "full-ci" not in gh2.labels and bq.sget("p1", "ci-full-sha") == H)
check("1 new head: a clean review of it is what the full-CI request needs", not bq.ci_request_ok("p1", new))

# ---- (2) a second call on the same head (GitHub still shows the old head) does nothing ----
gh3 = FakeGH(origin, head=H)
n1 = runlog().count("queue-56")
w3 = gate("p1", gh3, H)
check("2 same head: no merge, no push, no classifier read, no log line",
      origin_tip(origin) == new and "push" not in gh3.events and gh3.n_log_reads() == 0 and runlog().count("queue-56") == n1)
check("2 same head: still needs-attention, the same note as on the first call", w3[0] == "needs-attention" and w3[1] == note1)

# ---- (3) a non-stale failure keeps today's needs-attention exactly ----
origin, wt, H, M = repos("p3")
fresh("p3", wt, H)
gh = FakeGH(origin, log=REAL_LOG)
bq.sh = gh
try: expect = bq.ci_full_gate("p3", URL, H, "t247", "plan-a")
finally: bq.sh = _real_sh
w = sync("p3", gh)
check("3 non-stale: needs-attention with exactly ci_full_gate's note", w == "needs-attention" and bq.sget("p3", "note") == expect[1] and expect[0] == "needs-attention")
check("3 non-stale: nothing merged, nothing recorded, full-ci kept",
      origin_tip(origin) == H and clean(wt) and bq.sget("p3", "stale-merge-main") is None and "full-ci" in gh.labels)
check("3 non-stale: the verdict is cached for this run", (bq.sget("p3", "stale-merge-main-verdict") or "").split(" ")[::2][:2] == ["555", "not"])
gh_b = FakeGH(origin, log=REAL_LOG); sync("p3", gh_b)
check("3 non-stale: the cached verdict is not read again", gh_b.n_log_reads() == 0 and origin_tip(origin) == H)
# a re-run of the failed jobs keeps the run id; its jobs differ, so the verdict is read again (here: now stale-only)
RERUN = [dict(j, steps=[s for s in j["steps"] if s["name"] != "Re-run"] + [S("Post Re-run")]) if j["name"].startswith("gates") else j for j in RED_JOBS]
check("3 fixture: the re-run's jobs are still stale-only for regstale", rs.verdict(RERUN, STALE_LOG)[0] == "stale-only")
gh_c = FakeGH(origin, jobs={"555": RERUN}); sync("p3", gh_c)
check("3 re-run: new jobs, the verdict is read again and the merge follows", gh_c.n_log_reads() == 1 and origin_tip(origin) != H)

# ---- (4) a conflicting main: merge aborted, needs-attention kept, nothing pushed ----
origin, wt, H, M = repos("p4", main_files={"src/b.txt": "main's own b\n", "README.md": "registers v2\n"})
fresh("p4", wt, H)
gh = FakeGH(origin)
w = sync("p4", gh)
check("4 conflict: nothing pushed, worktree back at the head and clean",
      origin_tip(origin) == H and "push" not in gh.events and g(wt, "rev-parse", "HEAD") == H and clean(wt)
      and not os.path.exists(os.path.join(wt, ".git", "MERGE_HEAD")))
check("4 conflict: needs-attention kept, full-ci kept (no withdraw without a push)", w == "needs-attention" and "full-ci" in gh.labels)
n4 = bq.sget("p4", "note") or ""
check("4 conflict: the note says refused and why", "main merge was refused" in n4 and "conflicts" in n4 and "merge aborted" in n4)
check("4 conflict: recorded, so never tried again at this head", (bq.sget("p4", "stale-merge-main") or "").startswith(H + " ")
      and "refused" in runlog().split("p4: queue-56")[-1])
gh_b = FakeGH(origin); n = runlog().count("p4: queue-56"); sync("p4", gh_b)
check("4 conflict: a second loop neither merges again nor logs again",
      origin_tip(origin) == H and runlog().count("p4: queue-56") == n and g(wt, "rev-parse", "HEAD") == H)

# ---- (5) REGISTERS-STALE / MAIN-RED: waits without touching git; merges once the refresh landed ----
origin, wt, H, M = repos("p5")
fresh("p5", wt, H)
open(bq.P("REGISTERS-STALE"), "w").write("since=1797000000\n")
gh = FakeGH(origin)
n = runlog().count("p5: queue-56")
w = sync("p5", gh)
check("5 REGISTERS-STALE: waits: no merge, no fetch result, no record", origin_tip(origin) == H and g(wt, "rev-parse", "HEAD") == H
      and bq.sget("p5", "stale-merge-main") is None and w == "needs-attention")
check("5 REGISTERS-STALE: no git command ran in the worktree while waiting (no fetch, merge or push)", not [e for e in gh.events if e.startswith("git ") or e == "push"])
check("5 REGISTERS-STALE: the note says it waits for the refresh", "REGISTERS-STALE" in (bq.sget("p5", "note") or "") and "stale aggregate registers" in (bq.sget("p5", "note") or ""))
sync("p5", FakeGH(origin))
check("5 REGISTERS-STALE: one log line, not one per loop", runlog().count("p5: queue-56") == n + 1)
os.remove(bq.P("REGISTERS-STALE"))
open(bq.P("MAIN-RED"), "w").write("CI abc1234 failure https://example.invalid/run\n")
bq.sh = FakeGH(origin)
try: wr = bq.stale_merge_gate("p5", bq.item_row("p5"), URL, H, "needs-attention", "full CI on x is not full")
finally: bq.sh = _real_sh
check("5 MAIN-RED: waits too (stale_merge_gate alone; ci_policy_gate already holds in-progress)", origin_tip(origin) == H
      and wr[0] == "needs-attention" and "MAIN-RED" in wr[1] and bq.sget("p5", "stale-merge-main") is None)
os.remove(bq.P("MAIN-RED"))
gh = FakeGH(origin); w = sync("p5", gh)
check("5 refresh landed (both files gone): the merge is pushed", origin_tip(origin) != H and g(origin, "rev-list", "--parents", "-n", "1", origin_tip(origin)).split()[1:] == [H, M])

# ---- (6) a merge that changes .github/: aborted, nothing pushed ----
origin, wt, H, M = repos("p6", main_files={"README.md": "registers v2\n", ".github/workflows/ci.yml": "on: push\n"})
fresh("p6", wt, H)
gh = FakeGH(origin); w = sync("p6", gh)
check("6 .github: nothing pushed, worktree back at the head and clean", origin_tip(origin) == H and "push" not in gh.events
      and g(wt, "rev-parse", "HEAD") == H and clean(wt) and not os.path.exists(os.path.join(wt, ".github")))
check("6 .github: needs-attention, refused with the path named", w == "needs-attention" and ".github/workflows/ci.yml" in (bq.sget("p6", "note") or "")
      and "refused" in (bq.sget("p6", "note") or "") and "full-ci" in gh.labels)
# review round 0: by default git lists a renamed file by its new path only and C-quotes a non-ASCII path
WF = "on: push\njobs: {}\n"
origin, wt, H, M = repos("p6b", init_files={".github/workflows/x.yml": WF}, main_files={".github/workflows/x.yml": None, "ci/x.yml": WF, "README.md": "registers v2\n"})
check("6b fixture: git's default listing shows only the new path ci/x.yml, never .github/",
      sorted(g(origin, "diff", "--name-only", f"{H}...{M}").split("\n")) == ["README.md", "ci/x.yml"])
fresh("p6b", wt, H)
gh = FakeGH(origin); w = sync("p6b", gh); n6 = bq.sget("p6b", "note") or ""
check("6b rename out of .github/: nothing pushed, worktree back at the head and clean", origin_tip(origin) == H and "push" not in gh.events
      and g(wt, "rev-parse", "HEAD") == H and clean(wt) and os.path.exists(os.path.join(wt, ".github", "workflows", "x.yml")))
check("6b rename out of .github/: needs-attention, refused, the old path named", w == "needs-attention" and "refused" in n6
      and ".github/workflows/x.yml under .github/" in n6 and "full-ci" in gh.labels)
origin, wt, H, M = repos("p6c", main_files={"README.md": "registers v2\n", ".github/workflows/prüf.yml": "on: push\n"})
check("6c fixture: git's default listing quotes the non-ASCII path (a prefix test missed it)",
      sorted(g(origin, "diff", "--name-only", f"{H}...{M}").split("\n")) == ['".github/workflows/pr\\303\\274f.yml"', "README.md"])
fresh("p6c", wt, H)
gh = FakeGH(origin); w = sync("p6c", gh); n6 = bq.sget("p6c", "note") or ""
check("6c non-ASCII name under .github/workflows/: nothing pushed, worktree back at the head and clean", origin_tip(origin) == H
      and "push" not in gh.events and g(wt, "rev-parse", "HEAD") == H and clean(wt) and not os.path.exists(os.path.join(wt, ".github")))
check("6c non-ASCII name: needs-attention, refused, the path named as it is", w == "needs-attention" and "refused" in n6
      and ".github/workflows/prüf.yml under .github/" in n6 and "full-ci" in gh.labels)
# a file name that is not UTF-8 (byte 0xff): the raw list cannot be decoded, so nothing can say .github/ is untouched
origin, wt, H, M = repos("p6d", main_files={"README.md": "registers v2\n", "src/x\udcff.txt": "x\n"})
fresh("p6d", wt, H)
gh = FakeGH(origin); w = sync("p6d", gh); n6 = bq.sget("p6d", "note") or ""
check("6d a file name that is not UTF-8: the listing fails, so the merge is aborted and nothing pushed",
      origin_tip(origin) == H and "push" not in gh.events and "cannot be listed" in n6 and "merge aborted" in n6)
check("6d not UTF-8: needs-attention and refused, with the worktree back at the head", w == "needs-attention" and "refused" in n6
      and g(wt, "rev-parse", "HEAD") == H and clean(wt) and not os.path.exists(os.path.join(wt, ".git", "MERGE_HEAD")))

# ---- (7) fail closed ----
origin, wt, H, M = repos("p7a")
fresh("p7a", wt, H)
open(os.path.join(wt, "scratch.txt"), "w").write("left over\n")
gh = FakeGH(origin); w = sync("p7a", gh)
check("7 dirty worktree: refused, nothing merged or pushed, the file kept", origin_tip(origin) == H and g(wt, "rev-parse", "HEAD") == H
      and os.path.exists(os.path.join(wt, "scratch.txt")) and "dirty" in (bq.sget("p7a", "note") or "") and w == "needs-attention")

origin, wt, H, M = repos("p7b")
fresh("p7b", wt, H)
gh = FakeGH(origin, log_rc=1)
bq.sh = gh
try: expect = bq.ci_full_gate("p7b", URL, H, "t247", "plan-a")
finally: bq.sh = _real_sh
w = sync("p7b", gh)
check("7 unknown verdict (gh error on the log): today's needs-attention exactly, nothing merged and nothing cached",
      w == "needs-attention" and bq.sget("p7b", "note") == expect[1] and origin_tip(origin) == H
      and bq.sget("p7b", "stale-merge-main-verdict") is None and bq.sget("p7b", "stale-merge-main") is None)

origin, wt, H, M = repos("p7c")
fresh("p7c", wt, H, reviewed="c" * 40)
w = gate("p7c", FakeGH(origin), H)
check("7 no clean review on the head: unchanged, nothing merged", origin_tip(origin) == H and "stale" not in w[1] and w[0] == "needs-attention")

origin, wt, H, M = repos("p7d")
fresh("p7d", wt, H, repo="r")
bq.sh = FakeGH(origin)
try: w = bq.stale_merge_gate("p7d", bq.item_row("p7d"), URL, H, "needs-attention", "n")
finally: bq.sh = _real_sh
check("7 not a BLOOM PR: unchanged", w == ("needs-attention", "n") and origin_tip(origin) == H)
bq.sh = FakeGH(origin)
try: w = bq.stale_merge_gate("p7d", bq.item_row("p7d"), URL, H, "in-progress", "pending")
finally: bq.sh = _real_sh
check("7 anything but needs-attention passes through", w == ("in-progress", "pending"))

origin, wt, H, M = repos("p7e")
g(wt, "fetch", "-q", "origin", "main"); g(wt, "merge", "-q", "--no-edit", "origin/main"); g(wt, "push", "-q", "origin", BR)
H = origin_tip(origin)
fresh("p7e", wt, H)
gh = FakeGH(origin); w = sync("p7e", gh)
check("7 main already in the branch: refused, nothing pushed", origin_tip(origin) == H and "already in the branch" in (bq.sget("p7e", "note") or ""))

origin, wt, H, M = repos("p7f")
fresh("p7f", wt, H)
gh = FakeGH(origin, runs=[run(555), run(554, status="in_progress", concl="", created="2026-12-16T13:30:00Z")],
            jobs={"555": RED_JOBS, "554": [dict(j, status="in_progress", conclusion="") for j in RED_JOBS]})
w = sync("p7f", gh)
check("7 another full run still going on the head: waits, and nothing is recorded", origin_tip(origin) == H and bq.sget("p7f", "stale-merge-main") is None
      and "still going" in (bq.sget("p7f", "note") or ""))

origin, wt, H, M = repos("p7g")
fresh("p7g", wt, H)
gh = FakeGH(origin); gh.push_rc = 1
w = sync("p7g", gh)
check("7 failed push: nothing on origin, worktree back at the reviewed head and clean, recorded as refused",
      origin_tip(origin) == H and g(wt, "rev-parse", "HEAD") == H and clean(wt) and "git push failed" in (bq.sget("p7g", "note") or "")
      and (bq.sget("p7g", "stale-merge-main") or "").startswith(H + " ") and w == "needs-attention")
# review round 0: full-ci was removed before the push, so the next loop must not fall to "the label is gone" (in-progress)
n7, n = bq.sget("p7g", "note"), runlog().count("p7g: queue-56")
gh_b = FakeGH(origin, labels=gh.labels); w = sync("p7g", gh_b)
check("7 failed push, next loop: still needs-attention (full-ci is gone), the same note, no merge, no comment",
      w == "needs-attention" and "full-ci" not in gh_b.labels and "needs-attention" in gh_b.labels and bq.sget("p7g", "note") == n7
      and not [e for e in gh_b.events if e.startswith("git ") or e == "push"] and not [c for c in gh_b.calls if c[1:3] == ["pr", "comment"]]
      and runlog().count("p7g: queue-56") == n and origin_tip(origin) == H)

origin, wt, H, M = repos("p7h")
fresh("p7h", wt, H)
bq.sset("p7h", "branch", "other-branch")
gh = FakeGH(origin); sync("p7h", gh)
check("7 the worktree has another branch checked out: refused", origin_tip(origin) == H and "not other-branch" in (bq.sget("p7h", "note") or ""))

# ---- (8) only the runner process merges (review round 0): `bqueue labels` in another process waits ----
origin, wt, H, M = repos("p8")
fresh("p8", wt, H)
bq._IS_RUNNER[0] = False
try: gh = FakeGH(origin); w = sync("p8", gh)
finally: bq._IS_RUNNER[0] = True
n8 = bq.sget("p8", "note") or ""
check("8 not the runner process: nothing merged or recorded, no git command, full-ci kept", origin_tip(origin) == H
      and not [e for e in gh.events if e.startswith("git ") or e == "push"] and bq.sget("p8", "stale-merge-main") is None and "full-ci" in gh.labels)
check("8 not the runner process: needs-attention, and the note says only the runner merges",
      w == "needs-attention" and "only the runner process merges" in n8 and "stale aggregate registers" in n8)
gh = FakeGH(origin); w = sync("p8", gh)
check("8 the runner's own next sync then merges and pushes once", origin_tip(origin) != H and w == "needs-attention"
      and g(origin, "rev-list", "--parents", "-n", "1", origin_tip(origin)).split()[1:] == [H, M])

shutil.rmtree(home, ignore_errors=True)
print("test_stale_pr_merge_main: " + ("FAIL: " + ", ".join(fails) if fails else "all probes pass")); sys.exit(1 if fails else 0)
