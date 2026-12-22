"""queue-51: hooks/main-watch.sh with stale registers. Run: python3 -I tests/test_main_watch_stale.py
A fake gh prints a canned run list (and a head sha for 'gh run view'); MAIN_WATCH_Q/registers-stale/<sha>.verdict holds a canned
verdict, and a fake hooks/registers-stale.sh records that it was started. Probes: stale-only writes REGISTERS-STALE and removes
MAIN-RED; no verdict yet is RED and starts the verification; not, unknown, a second red workflow, a cancelled run, a sha mismatch
or staleness older than REGSTALE_MAX_S stay RED; green removes REGISTERS-STALE."""
import os, sys, json, subprocess, tempfile, shutil
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "hooks", "main-watch.sh")
tmp = tempfile.mkdtemp(prefix="bqmws-"); bindir = os.path.join(tmp, "bin"); os.makedirs(bindir); q = os.path.join(tmp, "q")
os.makedirs(os.path.join(q, "hooks"))
fails = []
def check(name, cond):
    if not cond: fails.append(name)
SHA = "ab" * 20
def run_watch(output, verdict, head=SHA, env=None):
    open(os.path.join(tmp, "gh.out"), "w").write(output)
    open(os.path.join(bindir, "gh"), "w").write("#!/bin/bash\nif [ \"$1 $2\" = 'run view' ]; then echo " + head + "; exit 0; fi\ncat "
                                                 + os.path.join(tmp, "gh.out") + "\n")
    os.chmod(os.path.join(bindir, "gh"), 0o755)
    hook = os.path.join(q, "hooks", "registers-stale.sh")
    open(hook, "w").write("#!/bin/bash\necho \"$1 $2\" > " + os.path.join(tmp, "args") + "\n"); os.chmod(hook, 0o755)
    vd = os.path.join(q, "registers-stale"); os.makedirs(vd, exist_ok=True)
    for f in os.listdir(vd): os.remove(os.path.join(vd, f))
    if verdict is not None: open(os.path.join(vd, head + ".verdict"), "w").write(verdict + "\n")
    subprocess.run(["bash", SCRIPT], env=dict(os.environ, PATH=bindir + ":" + os.environ["PATH"], MAIN_WATCH_Q=q, **(env or {})), capture_output=True, text=True, timeout=60)
flag, stale = os.path.join(q, "MAIN-RED"), os.path.join(q, "REGISTERS-STALE")
def runs(*specs):
    return json.dumps([{"databaseId": 900 + i, "name": n, "status": st, "conclusion": c, "headSha": SHA, "createdAt": "2026-12-16T03:00:00Z",
                        "url": f"https://github.com/o/r/actions/runs/{900 + i}"} for i, (n, st, c) in enumerate(specs)])
W = ("CI", "Bark workflow verification", "Bloom static quality")
green = runs(*[(n, "completed", "success") for n in W])
ci_red = runs(("CI", "completed", "failure"), ("Bark workflow verification", "completed", "success"), ("Bloom static quality", "completed", "success"))
run_watch(ci_red, "not other failed gates: unit tests"); check("not: MAIN-RED", os.path.exists(flag) and not os.path.exists(stale))
run_watch(ci_red, None); check("no verdict yet: RED (fail closed)", os.path.exists(flag))
import time; time.sleep(0.5)
check("no verdict yet: verification started with run id and full sha", os.path.exists(os.path.join(tmp, "args")) and open(os.path.join(tmp, "args")).read().strip() == "900 " + SHA)
run_watch(ci_red, "stale-only " + SHA + " run 900: failed gates: counts, index")
check("stale-only: REGISTERS-STALE, no MAIN-RED", os.path.exists(stale) and not os.path.exists(flag))
run_watch(ci_red, "unknown gh failed"); check("unknown verdict: RED", os.path.exists(flag))
run_watch(ci_red, "stale-only " + SHA)
old = open(stale).read().replace("since=", "since=1")   # pretend it has been stale since 1970
open(stale, "w").write("\n".join("since=1000" if l.startswith("since=") else l for l in old.splitlines()) + "\n")
run_watch(ci_red, "stale-only " + SHA); check("Fix A (21 Dec): without REGSTALE_MAX_S a long staleness is never MAIN-RED", not os.path.exists(flag) and os.path.exists(stale))
MAXENV = {"REGSTALE_MAX_S": "21600"}   # Fix A (21 Dec 2026): the timeout escalates only when REGSTALE_MAX_S is set explicitly
run_watch(ci_red, "stale-only " + SHA, env=MAXENV); check("stale for longer than REGSTALE_MAX_S: RED", os.path.exists(flag))
run_watch(ci_red, "stale-only " + SHA, env=MAXENV); check("timed out stays RED on the next tick (since= kept)", os.path.exists(flag) and os.path.exists(stale))
run_watch(ci_red, None, head=SHA)   # a new sha with no verdict yet: RED, but the old since= survives
check("new sha pending keeps since=", os.path.exists(flag) and os.path.exists(stale) and "since=1000" in open(stale).read())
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
check("a verification that ignores TERM is killed (timeout -k), so it cannot hold the lock for good",
      'timeout -k 60 1800 "$Q/hooks/registers-stale.sh"' in open(SCRIPT).read())
shutil.rmtree(tmp, ignore_errors=True)
if fails: print("FAIL:", *fails, sep="\n  "); sys.exit(1)
print("test_main_watch_stale: all probes pass")
