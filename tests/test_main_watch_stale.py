"""queue-51: hooks/main-watch.sh with stale registers. Run: python3 -I tests/test_main_watch_stale.py
A fake gh prints a canned run list (and a head sha for 'gh run view'); a fake hooks/registers-stale.sh in MAIN_WATCH_Q prints a
canned verdict. Probes: stale-only writes REGISTERS-STALE and removes MAIN-RED; pending leaves MAIN-RED as it was; not, a second
red workflow, a cancelled run or a sha mismatch stay RED; green removes REGISTERS-STALE."""
import os, sys, json, subprocess, tempfile, shutil
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "hooks", "main-watch.sh")
tmp = tempfile.mkdtemp(prefix="bqmws-"); bindir = os.path.join(tmp, "bin"); os.makedirs(bindir); q = os.path.join(tmp, "q")
os.makedirs(os.path.join(q, "hooks"))
fails = []
def check(name, cond):
    if not cond: fails.append(name)
SHA = "ab" * 20
def run_watch(output, verdict, head=SHA):
    open(os.path.join(tmp, "gh.out"), "w").write(output)
    open(os.path.join(bindir, "gh"), "w").write("#!/bin/bash\nif [ \"$1 $2\" = 'run view' ]; then echo " + head + "; exit 0; fi\ncat "
                                                 + os.path.join(tmp, "gh.out") + "\n")
    os.chmod(os.path.join(bindir, "gh"), 0o755)
    hook = os.path.join(q, "hooks", "registers-stale.sh")
    open(hook, "w").write("#!/bin/bash\necho \"$1 $2\" > " + os.path.join(tmp, "args") + "\necho '" + verdict + "'\n"); os.chmod(hook, 0o755)
    subprocess.run(["bash", SCRIPT], env=dict(os.environ, PATH=bindir + ":" + os.environ["PATH"], MAIN_WATCH_Q=q), capture_output=True, text=True, timeout=60)
flag, stale = os.path.join(q, "MAIN-RED"), os.path.join(q, "REGISTERS-STALE")
def runs(*specs):
    return json.dumps([{"databaseId": 900 + i, "name": n, "status": st, "conclusion": c, "headSha": SHA, "createdAt": "2026-12-16T03:00:00Z",
                        "url": f"https://github.com/o/r/actions/runs/{900 + i}"} for i, (n, st, c) in enumerate(specs)])
W = ("CI", "Bark workflow verification", "Bloom static quality")
green = runs(*[(n, "completed", "success") for n in W])
ci_red = runs(("CI", "completed", "failure"), ("Bark workflow verification", "completed", "success"), ("Bloom static quality", "completed", "success"))
run_watch(ci_red, "not other failed gates: unit tests"); check("not: MAIN-RED", os.path.exists(flag) and not os.path.exists(stale))
run_watch(ci_red, "pending verification running"); check("pending: MAIN-RED kept", os.path.exists(flag))
run_watch(ci_red, "stale-only " + SHA + " run 900: failed gates: counts, index")
check("stale-only: REGISTERS-STALE, no MAIN-RED", os.path.exists(stale) and not os.path.exists(flag))
check("stale-only: hook got run id and full sha", open(os.path.join(tmp, "args")).read().strip() == "900 " + SHA)
run_watch(ci_red, "pending verification running"); check("pending with no flag writes none", not os.path.exists(flag))
run_watch(ci_red, "stale-only x", head="cd" * 20); check("sha mismatch: RED", os.path.exists(flag) and not os.path.exists(stale))
run_watch(green, "stale-only x"); check("green: no flags", not os.path.exists(flag) and not os.path.exists(stale))
run_watch(runs(("CI", "completed", "failure"), ("Bark workflow verification", "completed", "failure"), ("Bloom static quality", "completed", "success")), "stale-only x")
check("two red workflows: RED", os.path.exists(flag) and not os.path.exists(stale))
run_watch(green, "x")
run_watch(runs(("CI", "completed", "cancelled"), ("Bark workflow verification", "completed", "success"), ("Bloom static quality", "completed", "success")), "stale-only x")
check("cancelled CI run: RED", os.path.exists(flag))
run_watch(runs(("CI", "completed", "failure"), ("Bark workflow verification", "completed", "success"), ("Bloom static quality", "completed", "success")), "stale-only y")
run_watch(runs(("CI", "completed", "failure"), ("Bark workflow verification", "completed", "success"), ("Bloom static quality", "completed", "success")), "not z")
check("stale then not: REGISTERS-STALE removed, MAIN-RED", os.path.exists(flag) and not os.path.exists(stale))
shutil.rmtree(tmp, ignore_errors=True)
if fails: print("FAIL:", *fails, sep="\n  "); sys.exit(1)
print("test_main_watch_stale: all probes pass")
