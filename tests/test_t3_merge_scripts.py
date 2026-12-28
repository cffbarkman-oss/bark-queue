"""cw-merge-loop-backoff: tools/t3 (merge pattern, prep, loop) against a fake gh and node, a scratch HOME and a scratch git remote.
Run: python3 -I tests/test_t3_merge_scripts.py. Needs jq (the fake gh applies -q with it). No network."""
import os, sys, json, time, shutil, tempfile, subprocess, atexit
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); T3 = os.path.join(ROOT, "tools", "t3")
BASE = os.path.realpath(tempfile.mkdtemp(prefix="bqt3-")); atexit.register(shutil.rmtree, BASE, True)
if not shutil.which("jq"): print("FAIL: jq is not installed"); sys.exit(1)
fails = []
def check(n, ok, more=""):
    print(("ok: " if ok else "FAIL: ") + n + ("" if ok else f" {more}"))
    if not ok: fails.append(n)
HOME = os.path.join(BASE, "home"); Q = os.path.join(HOME, "code", "bark-queue"); FB = os.path.join(BASE, "fakebin"); MC = os.path.join(BASE, "mc")
for d in ("state/it", "reviews", "reports/2026-12-16", "bqlib"): os.makedirs(os.path.join(Q, d))
os.makedirs(os.path.join(HOME, "bin")); os.makedirs(FB)
def put(p, t, x=False):
    with open(p, "w") as f: f.write(t)
    if x: os.chmod(p, 0o755)
put(os.path.join(Q, "bqlib", "__init__.py"), ""); put(os.path.join(Q, "bqlib", "models.py"), "def full_ci_item(*a): return False\n"); put(os.path.join(Q, "queue.tsv"), "")
WORLD, CALLS = os.path.join(BASE, "world.json"), os.path.join(BASE, "calls")
put(os.path.join(FB, "gh"), f"#!{sys.executable} -I\n" + '''import json, subprocess, sys
W, C = %r, %r
a = sys.argv[1:]; w = json.load(open(W)); open(C, "a").write("gh " + " ".join(a) + "\\n")
def opt(*n):
    for x in n:
        if x in a: return a[a.index(x) + 1]
def out(d):
    q = opt("-q", "--jq")
    if q: r = subprocess.run(["jq", "-r", q], input=json.dumps(d), text=True, capture_output=True); sys.stdout.write(r.stdout); sys.stderr.write(r.stderr); sys.exit(r.returncode)
    print(json.dumps(d)); sys.exit(0)
pr = w["pr"]
if a[:2] == ["pr", "view"]: out(pr)
if a[:2] == ["pr", "list"]:
    if "bark-queue" in opt("--repo"): out([])
    lab = opt("--label"); out([pr] if pr["state"] == "OPEN" and (not lab or lab in [l["name"] for l in pr["labels"]]) else [])
if a[:2] == ["run", "list"]: out(w["runs"])
if a[:2] == ["run", "view"]: out({"jobs": w["jobs"][a[2]]})
if a[:2] == ["pr", "checks"]: print("\\n".join(c + "\\tpass\\t1s" for c in w["checks"])); sys.exit(0)
if a[:2] == ["pr", "ready"]: pr["isDraft"] = False
if a[:2] == ["pr", "edit"]:
    L = {l["name"] for l in pr["labels"]}
    for i, x in enumerate(a):
        if x == "--add-label": L.add(a[i + 1])
        if x == "--remove-label": L.discard(a[i + 1])
    pr["labels"] = [{"name": x} for x in sorted(L)]
if a[:2] == ["pr", "merge"]: pr["state"] = "MERGED"; pr["mergeCommit"] = {"oid": "f" * 40}; pr["mergedAt"] = "now"
json.dump(w, open(W, "w"))
''' % (WORLD, CALLS), True)
put(os.path.join(FB, "node"), f'''#!/bin/bash
echo "node $*" >> {CALLS}
[ "$1" = --version ] && {{ cat {BASE}/nodev; exit 0; }}
[ -f {BASE}/node-fails ] && exit 1; exit 0
''', True)
put(os.path.join(BASE, "nodev"), "v22.1.0\n")
put(os.path.join(FB, "sleep"), f"#!/bin/bash\necho \"sleep $1\" >> {CALLS}\n[ \"$1\" -ge 30 ] && {{ n=$(cat {BASE}/passes); echo $((n-1)) > {BASE}/passes; [ $n -le 1 ] && touch {Q}/STOP; }}\nexit 0\n", True)
for f in ("t3-merge-pattern.py", "t3-prep.sh", "t3-merge-loop.sh"): shutil.copy(os.path.join(T3, f), os.path.join(HOME, "bin", f))
put(os.path.join(HOME, "bin", "t3-bind-review.sh"), f'#!/bin/bash\necho "bind $1" >> {CALLS}\necho "$2" > {Q}/state/$1/reviewed-sha; echo "$2" > {Q}/state/$1/ready-sha\n', True)
for f in ("t3-auto-review.sh", "bq-held-release.sh", "t3-registers-refresh.sh", "t3-mm-batch.sh", "t3-review.sh"): put(os.path.join(HOME, "bin", f), f'#!/bin/bash\necho "{f} $*" >> {CALLS}\n', True)
env = dict(os.environ, HOME=HOME, PATH=FB + ":" + os.environ["PATH"], T3_MERGECHECK=MC, T3_LOG=BASE + "/loop.log", GIT_CONFIG_GLOBAL="/dev/null", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@x", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@x")
def g(d, *a): return subprocess.run(["git", "-C", d] + list(a), env=env, capture_output=True, text=True, check=True).stdout.strip()
REMOTE, SEED = os.path.join(BASE, "r.git"), os.path.join(BASE, "seed")
subprocess.run(["git", "init", "-q", "--bare", "-b", "main", REMOTE], check=True); subprocess.run(["git", "clone", "-q", REMOTE, SEED], check=True, capture_output=True)
os.makedirs(os.path.join(SEED, "scripts")); put(os.path.join(SEED, "scripts", "check-protected.mjs"), "1\n"); put(os.path.join(SEED, "f"), "0\n")
g(SEED, "checkout", "-q", "-B", "main"); g(SEED, "add", "."); g(SEED, "commit", "-q", "-m", "c0"); g(SEED, "push", "-q", "origin", "main")
g(SEED, "checkout", "-q", "-b", "topic"); put(os.path.join(SEED, "g"), "1\n"); g(SEED, "add", "."); g(SEED, "commit", "-q", "-m", "p"); g(SEED, "push", "-q", "origin", "topic"); HEAD = g(SEED, "rev-parse", "HEAD")
g(SEED, "checkout", "-q", "main"); subprocess.run(["git", "clone", "-q", REMOTE, MC], check=True, capture_output=True)
URL = "https://github.com/cffbarkman-oss/BLOOM/pull/7"
REQ = ["Bark workflow contract and handoff", "Bark accepted runtime contracts", "Static artifact integrity"]
def jobs(ok): c = "success" if ok else "failure"; return [{"name": n, "conclusion": c, "steps": [{"name": "npm run check", "conclusion": c}]} for n in ("build (22)", "gates (22)", "CI result")]
def world(ci=True, **pr):
    p = {"number": 7, "url": URL, "isDraft": False, "labels": [{"name": "ready-to-merge"}], "headRefOid": HEAD, "headRefName": "topic", "mergeStateStatus": "CLEAN" if ci else "UNSTABLE",
         "state": "OPEN", "title": "t", "files": [{"path": "g"}], "createdAt": "2026-12-01T00:00:00Z"}
    p.update(pr); w = {"pr": p, "runs": [{"databaseId": 11, "status": "completed", "conclusion": "success" if ci else "failure", "createdAt": "x"}], "jobs": {"11": jobs(ci), "12": jobs(True)}, "checks": REQ}
    json.dump(w, open(WORLD, "w")); return w
def save(w): json.dump(w, open(WORLD, "w"))
def reset(cache=True):
    if cache: shutil.rmtree(os.path.join(HOME, ".cache"), ignore_errors=True)
    for f in ("MAIN-RED", "STOP"):
        if os.path.exists(os.path.join(Q, f)): os.remove(os.path.join(Q, f))
    put(os.path.join(Q, "state/it/pr"), URL + "\n"); put(os.path.join(Q, "state/it/status"), "done"); put(os.path.join(Q, "state/it/reviewed-sha"), HEAD); put(os.path.join(Q, "state/it/ready-sha"), HEAD)
    put(os.path.join(Q, "reviews/it.round1.md"), "REVIEW it blocking=0 residual-high=0 owner-decision=0 note=x\n")
    if os.path.exists(BASE + "/node-fails"): os.remove(BASE + "/node-fails")
def run(script, *a):
    put(CALLS, ""); r = subprocess.run([os.path.join(HOME, "bin", script)] + list(a), env=env, capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout + r.stderr, open(CALLS).read().splitlines()
def n(calls, s): return sum(c.startswith(s) for c in calls)
PAT = "t3-merge-pattern.py"; NODE = "node scripts/check-protected.mjs"
def state(): return json.load(open(WORLD))["pr"]

# the full pattern before a merge
reset(); world(); rc, out, c = run(PAT, "7", "--merge")
check("a good PR merges after both protected checks", rc == 0 and state()["state"] == "MERGED" and n(c, NODE) == 2 and any("--match-head-commit " + HEAD in x for x in c), out)
world(); rc, out, c = run(PAT, "7", "--merge")
check("same main: only the trial merge is checked again, and the PR's own checks all run", rc == 0 and n(c, NODE) == 1 and n(c, "gh run view") == 1 and n(c, "gh pr checks") == 1, c)
put(BASE + "/node-fails", ""); world(); rc, out, c = run(PAT, "7", "--merge")
check("the trial merge check still blocks", rc == 2 and "check-protected on trial merge failed" in out and state()["state"] == "OPEN", out)
rc, out, c = run(PAT, "7", "--merge"); check("... and is not a reason to back off", "backoff" not in out and n(c, NODE) == 1, out)
reset(); put(BASE + "/node-fails", ""); world(); run(PAT, "7", "--merge"); rc, out, c = run(PAT, "7", "--merge")
check("a failure on main is never remembered", rc == 2 and "check-protected on main failed" in out and n(c, NODE) == 1 and not os.path.exists(HOME + "/.cache/bark/t3-merge/main-protected.json"), out)
reset(); world(); run(PAT, "7"); put(BASE + "/nodev", "v24.0.0\n"); rc, out, c = run(PAT, "7"); check("another node version: main is checked again", rc == 0 and "PASS (dry)" in out and n(c, NODE) == 2, c)
put(SEED + "/f", "1\n"); g(SEED, "commit", "-qam", "m2"); g(SEED, "push", "-q", "origin", "main"); rc, out, c = run(PAT, "7"); check("a new main commit: main is checked again", rc == 0 and n(c, NODE) == 2, c)
put(MC + "/stray", "x"); rc, out, c = run(PAT, "7"); check("a checkout that is not clean: main is checked again", n(c, NODE) == 2, c); os.remove(MC + "/stray")

# failed conditions: no node or git work, then backoff
reset(); w = world(ci=False); rc, out, c = run(PAT, "7", "--merge")
check("failed CI: refused without node work", rc == 2 and "CI run 11 failed heavy/light check" in out and n(c, "node") == 0, out)
rc, out, c = run(PAT, "7", "--merge")
check("unchanged: backs off after two gh calls with the same reasons", rc == 2 and "backoff:" in out and "NOT MERGING: CI run 11 failed heavy/light check; mergeStateStatus UNSTABLE" in out and len(c) == 2, c)
check("--fresh and the dry run always do the full check", all("backoff" not in run(PAT, "7", x)[1] for x in ("--fresh", "--dry")) and "backoff" not in run(PAT, "7", "--merge", "--fresh")[1])
CF = HOME + "/.cache/bark/t3-merge/pr-7.json"
def primed(): reset(); w = world(ci=False); run(PAT, "7", "--merge"); assert "backoff" in run(PAT, "7", "--merge")[1]; return w
w = primed(); d = json.load(open(CF)); d["at"] -= 901; json.dump(d, open(CF, "w")); check("after 15 minutes: full check", "backoff" not in run(PAT, "7", "--merge")[1])
def changed(name, f):
    w = primed(); f(w); save(w); check(f"changed {name}: full check", "backoff" not in run(PAT, "7", "--merge")[1])
changed("CI (a rerun of the same run started)", lambda w: w["runs"][0].update(status="in_progress", conclusion=""))
changed("CI (a newer run)", lambda w: w["runs"].insert(0, {"databaseId": 12, "status": "completed", "conclusion": "success", "createdAt": "y"}))
changed("head", lambda w: w["pr"].update(headRefOid="a" * 40)); changed("labels", lambda w: w["pr"]["labels"].append({"name": "x"})); changed("draft", lambda w: w["pr"].update(isDraft=True))
changed("merge state", lambda w: w["pr"].update(mergeStateStatus="CLEAN")); changed("MAIN-RED", lambda w: put(Q + "/MAIN-RED", "CI 12345678"))
changed("review binding", lambda w: put(Q + "/state/it/reviewed-sha", "b" * 40)); changed("review text", lambda w: put(Q + "/reviews/it.round2.md", "REVIEW it blocking=1 residual-high=0 owner-decision=0\n"))
os.remove(Q + "/reviews/it.round2.md")
changed("T3 review report", lambda w: put(f"{Q}/reports/2026-12-16/t3rev-7-{HEAD[:8]}.md", "REVIEW it blocking=0 residual-high=0 owner-decision=0\n")); os.remove(f"{Q}/reports/2026-12-16/t3rev-7-{HEAD[:8]}.md")
w = primed(); w["runs"].insert(0, {"databaseId": 12, "status": "completed", "conclusion": "success", "createdAt": "y"}); w["pr"]["mergeStateStatus"] = "CLEAN"; save(w)
rc, out, c = run(PAT, "7", "--merge"); check("a PR that backed off merges on the next call once CI is green", rc == 0 and state()["state"] == "MERGED", out)
reset(); w = world(); w["checks"] = REQ[:2]; save(w); run(PAT, "7", "--merge"); rc, out, c = run(PAT, "7", "--merge")
check("a missing required check alone never backs off (it is not part of the key)", rc == 2 and "required check not pass" in out and "backoff" not in out, out)
g(SEED, "checkout", "-q", "main"); put(SEED + "/g", "other\n"); g(SEED, "add", "."); g(SEED, "commit", "-q", "-m", "clash"); g(SEED, "push", "-q", "origin", "main")
reset(); world(isDraft=True, mergeStateStatus="DIRTY"); rc, out, c = run(PAT, "7", "--merge"); check("a conflict is still named next to other reasons", rc == 2 and "merge-tree conflict" in out and "draft" in out and n(c, "node") == 0, out)
g(SEED, "reset", "-q", "--hard", "HEAD~1"); g(SEED, "push", "-qf", "origin", "main")

# prep
PREP = "t3-prep.sh"; REP = f"{Q}/reports/2026-12-16/t3rev-7-{HEAD[:8]}.md"
reset(); world(ci=False, isDraft=True, labels=[{"name": "in-progress"}]); rc, out, c = run(PREP, "7")
check("prep: a PR whose newest CI failed stays as it is", "skip: CI run 11" in out and n(c, "gh pr edit") + n(c, "gh pr ready") == 0 and state()["isDraft"], out)
w = world(ci=False, isDraft=True, labels=[]); w["jobs"]["11"][2]["conclusion"] = "success"; save(w); rc, out, c = run(PREP, "7"); check("prep: a red job that CI result accepts does not stop it", "#7 prepped" in out, out)
w = world(isDraft=True, labels=[{"name": "in-progress"}]); rc, out, c = run(PREP, "7")
check("prep: a green PR is made ready", "#7 prepped it" in out and not state()["isDraft"] and [l["name"] for l in state()["labels"]] == ["ready-to-merge"], out)
rc, out, c = run(PREP, "7"); check("prep: already prepped means no edit (the jq query works)", "already prepped" in out and n(c, "gh pr edit") + n(c, "gh pr ready") == 0, out)
put(REP, "REVIEW it blocking=0 residual-high=0 owner-decision=0 note=x\n"); rc, out, c = run(PREP, "7"); check("prep: a bound review is not bound again", "already prepped" in out and n(c, "bind") == 0, c)
put(Q + "/state/it/reviewed-sha", "b" * 40); rc, out, c = run(PREP, "7"); check("prep: an unbound review is bound", n(c, "bind it") == 1, c)
world(isDraft=True, labels=[]); rc, out, c = run(PREP, "7"); check("prep: a PR it changes gets the binding again first", n(c, "bind it") == 1 and "#7 prepped" in out, c)
put(REP, "REVIEW it blocking=1 residual-high=0 owner-decision=0 note=x\n"); world(isDraft=True, labels=[]); rc, out, c = run(PREP, "7"); check("prep: a review that is not clean is refused", "not a clean REVIEW line" in out and state()["isDraft"], out); os.remove(REP)

# the loop, a few passes
def loop(passes, *a):
    put(BASE + "/passes", str(passes)); return run("t3-merge-loop.sh", *a)
reset(); world(ci=False); rc, out, c = loop(3)
check("loop: three passes over an unchanged red PR do one full check and no edit", n(c, "gh pr checks") == 1 and n(c, "gh pr edit") == 0 and n(c, "gh pr merge") == 0 and n(c, "node") == 0 and n(c, "sleep 90") == 3, c)
reset(); world(isDraft=True, labels=[{"name": "in-progress"}]); put(REP, "REVIEW it blocking=0 residual-high=0 owner-decision=0 note=x\n"); rc, out, c = loop(2)
check("loop: a clean draft is prepped and merged on the next pass", state()["state"] == "MERGED" and n(c, "gh pr merge") == 1, c); os.remove(REP)
print("FAIL: " + ", ".join(fails) if fails else "all merge script probes passed"); sys.exit(1 if fails else 0)
