#!/usr/bin/env python3
"""ci-30 (Charlie, 25 Dec 2026): hooks/regstale.py on a BLOOM run whose gates ran in "shards (<node>, <shard>)" jobs.

A stale-registers-only run now also has red shard jobs. They may not hide anything: only known stale-capable shards may fail,
only the shard's own gate step may have failed with the mandatory first artifact upload succeeding, and the gates job of the
same Node version must have failed on aggregate staleness alone with at least one failed gate owned by each red shard.
Tests both observed BLOOM ci-30 inventories (29-job full run 51829937850 and 17-job heavy run 51826022148) and both PR-mode
diagnostic formats (historical fragment wording and current nightly-refresh wording). No gh call, no git."""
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
def shard_steps(shard, c="failure", first_up="success"):
    return [S("Set up job"), S("Run actions/checkout@v4"), S("Run npm ci"), S("Run npm run build"),
            S("Run node scripts/gate-shards.mjs run " + shard, c),
            S(UP, first_up), S(UP, "skipped"), S(UP, "skipped"), S(UP, "skipped"), S(UP, "skipped"),
            S("Post Run actions/checkout@v4"), S("Complete job")]
GATES = [S("Set up job"), S("Run actions/checkout@v4"), S("Run actions/download-artifact@v4"), S("Run npm run check", "failure"),
         S(UP), S("Post Run actions/checkout@v4"), S("Complete job")]
def job(n, c="success", steps=None):
    return {"name": n, "status": "completed", "conclusion": c, "steps": steps if steps is not None else [S("Set up job"), S("Run"), S("Complete job")],
            "url": "https://github.com/o/BLOOM/actions/runs/555/job/1"}

def ci_steps(tier, shards="failure", **over):
    vals = {"tier": tier, "changes": "success", "light": "skipped", "build": "success",
            "unit": "success" if tier == "full" else "skipped", "system": "success" if tier == "full" else "skipped",
            "shards": shards, "gates": "failure"}
    vals.update(over)
    cmd = "Run node scripts/ci-tier.mjs --result " + " ".join(k + "=" + v for k, v in vals.items())
    return [S("Set up job"), S("Run actions/checkout@v4"), S("Run actions/setup-node@v4"), S(cmd, "failure"),
            S("Post Run actions/setup-node@v4"), S("Post Run actions/checkout@v4"), S("Complete job")]
FULL_SHARDS = ("unit-1", "unit-2", "unit-3", "unit-4", "selftest", "audit", "cli", "pool", "perf")
HEAVY_SHARDS = ("unit-1", "unit-2", "unit-3", "unit-4", "selftest", "audit", "cli", "pool")

def run_full(red=("pool", "unit-1"), steps=shard_steps, gates=("failure", "failure"), extra=()):
    """Observed 29-job BLOOM ci-30 full run layout (run 51829937850)."""
    jobs = [job("changes"), job("matrix.check", "skipped", []),
            job("build (22)"), job("build (24)"),
            job("unit (22)"), job("unit (24)"), job("system (22)"), job("system (24)"),
            job("CI result", "failure", ci_steps("full", "failure" if red else "success"))]
    for node, c in zip((22, 24), gates):
        jobs += [job("shards (%d, %s)" % (node, s), "failure" if s in red else "success", steps(s) if s in red else shard_steps(s, "success"))
                 for s in FULL_SHARDS]
        jobs.append(job("gates (%d)" % node, c, GATES if c == "failure" else None))
    return jobs + list(extra)

def run_heavy(red=("pool", "unit-1"), steps=shard_steps, gates=("failure", "success"), extra=()):
    """Observed 17-job BLOOM ci-30 heavy PR run layout (run 51826022148)."""
    jobs = [job("changes"), job("matrix.check", "skipped", []),
            job("build (22)"), job("build (24)"),
            job("unit", "skipped", []), job("system", "skipped", []),
            job("CI result", "failure", ci_steps("heavy", "failure" if red else "success"))]
    jobs += [job("shards (22, %s)" % s, "failure" if s in red else "success", steps(s) if s in red else shard_steps(s, "success"))
             for s in HEAVY_SHARDS]
    for node, c in zip((22, 24), gates):
        jobs.append(job("gates (%d)" % node, c, GATES if c == "failure" else None))
    return jobs + list(extra)

HEAD = "package index failed (main mode):"
PROBLEM = "  - docs/package-index.md is stale; run node scripts/index.mjs (on main) or node scripts/registers-refresh.mjs"
BASE = "a" * 40
PR_HEAD = "package index failed (pr mode):"
PR_NIGHTLY = (
    "  - docs/package-index.md is stale: this pull request changes a generated part, but on pull requests "
    "the aggregate registers stay as on " + BASE + " and are refreshed nightly on main "
    "(node scripts/registers-refresh.mjs). Restore docs/package-index.md's generated parts from " + BASE +
    " (no per-PR docs/registers.d/*.json commit is needed)"
)
PR_LEGACY = (
    "  - docs/package-index.md is stale: this pull request changes a generated part, but on pull requests "
    "the aggregate registers stay as on " + BASE + " and are refreshed on main after the merge "
    "(node scripts/registers-refresh.mjs). Restore docs/package-index.md's generated parts from " + BASE +
    " and update docs/registers.d/packages-cli.json instead (node scripts/index.mjs writes it)"
)

def log(more=(), final="failed: index, unit tests", nodes=(22, 24), head=HEAD, problem=PROBLEM, include_selftest=False):
    text = ["##[group]Run node scripts/gate-shards.mjs merge dist/gate-shards", "##[endgroup]", "ok   lockfile integrity (3ms)",
            "FAIL index (900ms)", head, problem]
    if include_selftest:
        text += ["FAIL selftest (500ms)", "  ok   check", "  FAIL the real tree does not pass: index=1", "selftest failed: 1 check(s)"]
    text += ["FAIL unit tests (4000ms)", "> bark-recon@0.1.0 pretest", "> node scripts/index.mjs --check",
             head, problem, *more, final, "##[error]Process completed with exit code 1."]
    out = ["shards (22, pool)\tUNKNOWN STEP\t2026-12-25T18:00:00.0000000Z failed: index"]
    return "\n".join(out + ["gates (%d)\tRun npm run check\t2026-12-25T18:00:00.0000000Z %s" % (n, l) for n in nodes for l in text])

v = lambda jobs, text=None, pr_paths=None: rs.verdict(jobs, log() if text is None else text, pr_paths=pr_paths)

# Observed inventories: 29-job full & 17-job heavy
check("29-job full inventory has 29 jobs", len(run_full()) == 29)
check("17-job heavy inventory has 17 jobs", len(run_heavy()) == 17)
check("full run with red pool + unit-1 shards is stale-only", v(run_full())[0] == "stale-only")
check("full run with red pool + selftest + unit-1 when selftest also failed is stale-only",
      v(run_full(red=("pool", "selftest", "unit-1")), log(final="failed: index, selftest, unit tests", include_selftest=True))[0] == "stale-only")
check("heavy run with red pool + unit-1 (current nightly PR-mode diagnostic) is stale-only",
      v(run_heavy(), log(nodes=(22,), head=PR_HEAD, problem=PR_NIGHTLY), pr_paths=[])[0] == "stale-only")
check("heavy run with historical legacy PR-mode diagnostic is still stale-only",
      v(run_heavy(), log(nodes=(22,), head=PR_HEAD, problem=PR_LEGACY), pr_paths=[])[0] == "stale-only")
check("heavy run where PR itself touched an aggregate is not",
      v(run_heavy(), log(nodes=(22,), head=PR_HEAD, problem=PR_NIGHTLY), pr_paths=["README.md"])[0] == "not")
check("the same run without red shards is still stale-only", v(run_full(red=()))[0] == "stale-only")

# Unexpectedly skipped jobs are rejected
check("full run with skipped unit (22) is not",
      v([job("unit (22)", "skipped", []) if j["name"] == "unit (22)" else j for j in run_full()])[0] == "not")
check("full run with extra skipped unparameterized unit is not",
      v(run_full(extra=[job("unit", "skipped", [])]))[0] == "not")
check("heavy run with skipped build (22) is not",
      v([job("build (22)", "skipped", []) if j["name"] == "build (22)" else j for j in run_heavy()], log(nodes=(22,)))[0] == "not")
check("non-sharded run with skipped unit is not",
      v([job("changes"), job("light", "skipped", []), job("unit", "skipped", []), job("gates (22)", "failure", GATES), job("CI result", "failure")], log(nodes=(22,)))[0] == "not")

# Unexplained / ineligible shard failures are rejected (Finding 3)
for bad_shard in ("audit", "cli", "perf", "unexpected"):
    check("failed " + bad_shard + " shard is rejected",
          v(run_full(red=("pool", bad_shard)) if bad_shard != "unexpected"
            else run_full(red=("pool",), extra=[job("shards (22, unexpected)", "failure", shard_steps("unexpected"))]))[0] == "not")
check("red selftest shard without selftest failure in gates log is rejected",
      v(run_full(red=("pool", "selftest", "unit-1")), log(final="failed: index, unit tests", include_selftest=False))[0] == "not")
check("red unit-1 shard without unit tests failure in gates log is rejected",
      v(run_full(red=("pool", "unit-1")), "\n".join(
          "gates (%d)\tRun npm run check\t2026-12-25T18:00:00.0000000Z %s" % (n, l)
          for n in (22, 24) for l in ["FAIL index (900ms)", HEAD, PROBLEM, "failed: index"]))[0] == "not")
check("shard with mandatory first upload skipped is rejected",
      v(run_full(steps=lambda s: shard_steps(s, first_up="skipped")))[0] == "not")

# Existing negative probes
check("another red gate is not", v(run_full(), log(more=["FAIL cli (5ms)", "boom"], final="failed: index, unit tests, cli"))[0] == "not")
check("a shard without a result (its gates fail in the gates job) is not", v(run_full(), log(
    more=["FAIL map (0ms)", "gate shard pool (Node 22): no result: the job failed before or outside its gates"], final="failed: index, unit tests, map"))[0] == "not")
def broken(where, c="failure"):
    def steps(shard):
        out = shard_steps(shard)
        for s in out:
            if s["name"] == where: s["conclusion"] = c
        return out
    return steps
check("a shard whose build failed is not", v(run_full(steps=broken("Run npm run build")))[0] == "not")
check("a shard with a skipped build is not", v(run_full(steps=broken("Run npm run build", "skipped")))[0] == "not")
check("a shard whose upload failed is not", v(run_full(steps=broken(UP)))[0] == "not")
check("a shard that ran another shard's gates is not", v(run_full(red=("pool",), steps=lambda s: shard_steps("audit")))[0] == "not")
check("a red shard without steps is not", v(run_full(steps=lambda s: []))[0] == "not")
check("a red shard under a passing gates job is not", v(run_full(gates=("failure", "success")), log(nodes=(22,)))[0] == "not")
check("a cancelled shard is not", v(run_full(extra=[job("shards (22, unit-3)", "cancelled")]))[0] == "not")
for name in ("shards (20, pool)", "shards", "shards (22, pool) x", "build (22)"):
    check("a red job named " + name + " is not", v(run_full(extra=[job(name, "failure", shard_steps("pool"))]))[0] == "not")

# Contradictory tier/job inventories are rejected
check("heavy inventory with failing gates (24) is rejected",
      v(run_heavy(gates=("failure", "failure")), log(nodes=(22, 24)))[0] == "not")
check("heavy inventory with CI result step declaring tier=full is rejected",
      v([job("CI result", "failure", [S("Set up job"), S("Run evaluateResult tier=full unit=skipped system=skipped", "failure"), S("Complete job")])
         if j["name"] == "CI result" else j for j in run_heavy()], log(nodes=(22,)))[0] == "not")
check("full inventory with CI result replaced by duplicate matrix.check is rejected",
      v([job("matrix.check", "skipped", []) if j["name"] == "CI result" else j for j in run_full()])[0] == "not")
check("incomplete heavy shard inventory (missing audit shard) is rejected",
      v([j for j in run_heavy() if j["name"] != "shards (22, audit)"], log(nodes=(22,)))[0] == "not")
check("legacy non-sharded run with skipped matrix.check alongside light is rejected",
      v([job("changes"), job("light", "skipped", []), job("matrix.check", "skipped", []), job("gates (22)", "failure", GATES), job("CI result", "failure")], log(nodes=(22,)))[0] == "not")

check("heavy inventory declaring tier=light is rejected",
      v([job("CI result", "failure", [S("Set up job"), S("Run evaluateResult tier=light", "failure"), S("Complete job")])
         if j["name"] == "CI result" else j for j in run_heavy()], log(nodes=(22,)))[0] == "not")
check("full inventory missing all Node 24 shards is rejected",
      v([j for j in run_full() if not j["name"].startswith("shards (24, ")], log(nodes=(22, 24)))[0] == "not")
check("full inventory missing system jobs is rejected",
      v([j for j in run_full() if not j["name"].startswith("system (")])[0] == "not")
check("full inventory missing any single shard (e.g. perf on 24) is rejected",
      v([j for j in run_full() if j["name"] != "shards (24, perf)"])[0] == "not")
check("full inventory with CI result log reporting system=skipped is rejected",
      v(run_full(), log() + "\nCI result\tEvaluate\t2026-12-25T18:00:00Z tier=full system=skipped")[0] == "not")

def with_ci(jobs, steps, c="failure"):
    return [job("CI result", c, steps) if j["name"] == "CI result" else j for j in jobs]
for tier, mk in (("full", run_full), ("heavy", run_heavy)):
    lg = log() if tier == "full" else log(nodes=(22,))
    check(tier + " run declaring build=skipped in CI result is rejected", v(with_ci(mk(), ci_steps(tier, build="skipped")), lg)[0] == "not")
    check(tier + " run declaring build=failure in CI result is rejected", v(with_ci(mk(), ci_steps(tier, build="failure")), lg)[0] == "not")
    check(tier + " run with empty tier declaration is rejected", v(with_ci(mk(), [S(s["name"].replace("tier=" + tier, "tier="), s["conclusion"]) for s in ci_steps(tier)]), lg)[0] == "not")
    setup_fail = ci_steps(tier); setup_fail[2] = S("Run actions/setup-node@v4", "failure"); setup_fail[3] = S(setup_fail[3]["name"], "skipped")
    check(tier + " run whose CI result failed in setup-node is rejected", v(with_ci(mk(), setup_fail), lg)[0] == "not")
    check(tier + " run declaring shards=success while a shard failed is rejected", v(with_ci(mk(), ci_steps(tier, shards="success")), lg)[0] == "not")
    check(tier + " run whose CI result passed is rejected", v(with_ci(mk(), ci_steps(tier), "success"), lg)[0] == "not")
check("heavy run declaring unit=success in CI result is rejected", v(with_ci(run_heavy(), ci_steps("heavy", unit="success")), log(nodes=(22,)))[0] == "not")
check("full run with no red shards and shards=success in CI result is stale-only", v(run_full(red=()))[0] == "stale-only")

if fails: print("FAIL:", *fails, sep="\n  "); sys.exit(1)
print("all probes pass")
