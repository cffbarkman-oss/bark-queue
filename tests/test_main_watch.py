"""hooks/main-watch.sh (T3 t248, rev-bq-pr17 M1). Run: python3 -I tests/test_main_watch.py
A fake gh on PATH prints a canned run list; MAIN_WATCH_Q points at a scratch folder. Probes: red writes MAIN-RED; green removes it;
a cancelled run with a newer run is skipped; unreadable, empty or incomplete output leaves MAIN-RED exactly as it was (fail closed)."""
import os, sys, json, subprocess, tempfile, shutil
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "hooks", "main-watch.sh")
tmp = tempfile.mkdtemp(prefix="bqmw-"); bindir = os.path.join(tmp, "bin"); os.makedirs(bindir); q = os.path.join(tmp, "q"); os.makedirs(q)
fails = []
def check(name, cond):
    if not cond: fails.append(name)
def run_watch(output, rc=0):
    open(os.path.join(tmp, "gh.out"), "w").write(output)
    open(os.path.join(bindir, "gh"), "w").write("#!/bin/bash\ncat " + os.path.join(tmp, "gh.out") + "\nexit " + str(rc) + "\n"); os.chmod(os.path.join(bindir, "gh"), 0o755)
    subprocess.run(["bash", SCRIPT], env=dict(os.environ, PATH=bindir + ":" + os.environ["PATH"], MAIN_WATCH_Q=q), capture_output=True, text=True, timeout=60)
flag = os.path.join(q, "MAIN-RED")
def runs(*specs):
    return json.dumps([{"databaseId": i, "name": n, "status": st, "conclusion": c, "headSha": "a" * 40, "createdAt": "2026-12-12T10:00:00Z", "url": f"https://x/{i}"} for i, (n, st, c) in enumerate(specs)])
W = ("CI", "Bark workflow verification", "Bloom static quality")
green = runs(*[(n, "completed", "success") for n in W])
run_watch(green); check("green: no MAIN-RED", not os.path.exists(flag))
run_watch(runs(("CI", "completed", "failure"), ("Bark workflow verification", "completed", "success"), ("Bloom static quality", "completed", "success")))
check("a failed CI push run writes MAIN-RED", os.path.exists(flag) and "CI" in open(flag).read())
before = open(flag).read()
for label, out in (("not JSON", "warning: something\n[]"), ("empty list", "[]"), ("one workflow missing", runs(("CI", "completed", "success"), ("Bloom static quality", "completed", "success"))), ("empty output", "")):
    run_watch(out); check("unknown (" + label + "): MAIN-RED kept", os.path.exists(flag) and open(flag).read() == before)
run_watch("boom", rc=1); check("gh failure: MAIN-RED kept", os.path.exists(flag) and open(flag).read() == before)
run_watch(green); check("green again removes MAIN-RED", not os.path.exists(flag))
run_watch("[]"); check("unknown with no flag writes none", not os.path.exists(flag))
run_watch(runs(("CI", "completed", "cancelled"), ("CI", "completed", "success"), ("Bark workflow verification", "completed", "success"), ("Bloom static quality", "completed", "success")))
check("newest run cancelled (older one green): no newer run, so red", os.path.exists(flag))
run_watch(green)
run_watch(runs(("CI", "completed", "success"), ("CI", "completed", "cancelled"), ("Bark workflow verification", "completed", "success"), ("Bloom static quality", "completed", "success")))
check("a cancelled run replaced by a newer success is skipped: green", not os.path.exists(flag))
run_watch(runs(("CI", "completed", "cancelled"), ("Bark workflow verification", "completed", "success"), ("Bloom static quality", "completed", "success")))
check("a cancelled run with no newer run is red", os.path.exists(flag))
shutil.rmtree(tmp, ignore_errors=True)
if fails: print("FAIL:", *fails, sep="\n  "); sys.exit(1)
print("test_main_watch: all probes pass")
