#!/usr/bin/env python3
"""ci-30 (Charlie, 25 Dec 2026): hooks/regstale.py on a BLOOM run whose gates ran in "shards (<node>, <shard>)" jobs.

A stale-registers-only run now also has red shard jobs. They may not hide anything: only the shard's own gate step may have
failed, and the gates job of the same Node version must have failed too, on aggregate staleness alone. No gh call, no git."""
import importlib.util, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("regstale_shards", os.path.join(ROOT, "hooks", "regstale.py"))
rs = importlib.util.module_from_spec(spec); spec.loader.exec_module(rs)
def no_gh(args, timeout=60): raise AssertionError("a real gh call: gh " + " ".join(args))
rs.gh = no_gh
fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok: fails.append(name)

S = lambda n, c="success": {"name": n, "status": "completed", "conclusion": c}
UP = "Run actions/upload-artifact@v4"
def shard_steps(shard, c="failure"):    # the steps of run 51826022148's shard jobs
    return [S("Set up job"), S("Run actions/checkout@v4"), S("Run npm ci"), S("Run npm run build"),
            S("Run node scripts/gate-shards.mjs run " + shard, c), S(UP), S(UP, "skipped"), S("Post Run actions/checkout@v4"), S("Complete job")]
GATES = [S("Set up job"), S("Run actions/checkout@v4"), S("Run actions/download-artifact@v4"), S("Run npm run check", "failure"),
         S(UP), S("Post Run actions/checkout@v4"), S("Complete job")]
def job(n, c="success", steps=None):
    return {"name": n, "status": "completed", "conclusion": c, "steps": steps if steps is not None else [S("Set up job"), S("Run"), S("Complete job")],
            "url": "https://github.com/o/BLOOM/actions/runs/555/job/1"}
def run(red=("pool", "selftest", "unit-1"), steps=shard_steps, gates=("failure", "failure"), extra=()):
    jobs = [job("changes"), job("light", "skipped", []), job("build (22)"), job("build (24)"), job("CI result", "failure")]
    for node, c in zip((22, 24), gates):
        jobs += [job("shards (%d, %s)" % (node, s), "failure" if s in red else "success", steps(s) if s in red else shard_steps(s, "success"))
                 for s in ("unit-1", "unit-2", "selftest", "audit", "cli", "pool", "perf")]
        jobs.append(job("gates (%d)" % node, c, GATES if c == "failure" else None))
    return jobs + list(extra)

HEAD = "package index failed (main mode):"
PROBLEM = "  - docs/package-index.md is stale; run node scripts/index.mjs (on main) or node scripts/registers-refresh.mjs"
def log(more=(), final="failed: index, unit tests", nodes=(22, 24)):
    text = ["##[group]Run node scripts/gate-shards.mjs merge dist/gate-shards", "##[endgroup]", "ok   lockfile integrity (3ms)",
            "FAIL index (900ms)", HEAD, PROBLEM, "FAIL unit tests (4000ms)", "> bark-recon@0.1.0 pretest", "> node scripts/index.mjs --check",
            HEAD, PROBLEM, *more, final, "##[error]Process completed with exit code 1."]
    out = ["shards (22, pool)\tUNKNOWN STEP\t2026-12-25T18:00:00.0000000Z failed: index"]   # a shard's own log is not a gates job's
    return "\n".join(out + ["gates (%d)\tRun npm run check\t2026-12-25T18:00:00.0000000Z %s" % (n, l) for n in nodes for l in text])

v = lambda jobs, text=None: rs.verdict(jobs, log() if text is None else text)
got = v(run())
check("stale registers with red shards are stale-only", got[0] == "stale-only")
check("the same run without red shards is still stale-only", v(run(red=()))[0] == "stale-only")
check("another red gate is not", v(run(), log(more=["FAIL cli (5ms)", "boom"], final="failed: index, unit tests, cli"))[0] == "not")
check("a shard without a result (its gates fail in the gates job) is not", v(run(), log(
    more=["FAIL map (0ms)", "gate shard pool (Node 22): no result: the job failed before or outside its gates"], final="failed: index, unit tests, map"))[0] == "not")
def broken(where, c="failure"):
    def steps(shard):
        out = shard_steps(shard)
        for s in out:
            if s["name"] == where: s["conclusion"] = c
        return out
    return steps
check("a shard whose build failed is not", v(run(steps=broken("Run npm run build")))[0] == "not")
check("a shard with a skipped build is not", v(run(steps=broken("Run npm run build", "skipped")))[0] == "not")
check("a shard whose upload failed is not", v(run(steps=broken(UP)))[0] == "not")
check("a shard that ran another shard's gates is not", v(run(red=("pool",), steps=lambda s: shard_steps("audit")))[0] == "not")
check("a red shard without steps is not", v(run(steps=lambda s: []))[0] == "not")
check("a red shard under a passing gates job is not", v(run(gates=("failure", "success")), log(nodes=(22,)))[0] == "not")
check("a cancelled shard is not", v(run(extra=[job("shards (22, unit-3)", "cancelled")]))[0] == "not")
for name in ("shards (20, pool)", "shards", "shards (22, pool) x", "build (22)"):
    check("a red job named " + name + " is not", v(run(extra=[job(name, "failure", shard_steps("pool"))]))[0] == "not")

if fails: print("FAIL:", *fails, sep="\n  "); sys.exit(1)
print("all probes pass")
